#!/usr/bin/env python3
'''
Asse C - Parser di SRUM (System Resource Usage Monitor), Windows 8+:
  `\\Windows\\System32\\sru\\SRUDB.dat` (database **ESE**, letto con pyesedb/libesedb).

SRUM è una "scatola nera" che il sistema aggiorna ~ogni ora: dice **quale applicazione, di
quale utente, ha usato quanta rete e quando**. È prezioso per ricostruire l'attività anche di
app poi disinstallate e per casi di **esfiltrazione dati** (volumi di upload per app).

Struttura:
  - `SruDbIdMapTable`  : mappa IdIndex -> app (stringa UTF-16, IdType 0/1/2) o utente (SID, IdType 3);
  - `{973F5D5C-1D90-4944-BE8E-24B94231A174}` : Network Data Usage (AppId, UserId, BytesSent/Recvd);
  - `TimeStamp` è una data OLE automation (giorni dal 1899-12-30, come float).

Libreria: pyesedb (libesedb, LGPL). Output: output/srum.json + stampa. I binari NON si eseguono.
Uso:  poetry run python3 srum.py [--immagine <E01>]
'''
import os
import sys
import json
import struct
import argparse
import tempfile
import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import comune
import tempi   # serializzazione timestamp centralizzata (precisione sub-secondo)
import pyesedb

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
TEST_DATA_DIR = os.path.normpath(os.path.join(CURRENT_DIR, "..", "..", "test_data"))
OUTPUT_DIR = os.path.join(CURRENT_DIR, "output")
IMMAGINE = os.path.join(TEST_DATA_DIR, "01_dischi", "nps-2008-jean.E01")

PERCORSI = ["/Windows/System32/sru/SRUDB.dat", "/Windows/system32/sru/SRUDB.dat"]
GUID_RETE = "{973F5D5C-1D90-4944-BE8E-24B94231A174}"   # Network Data Usage


def _sid(blob):
    """SID binario -> stringa 'S-1-5-21-...'."""
    if not blob or len(blob) < 8:
        return None
    try:
        rev, n = blob[0], blob[1]
        authority = int.from_bytes(blob[2:8], "big")
        parti = [str(int.from_bytes(blob[8 + i * 4:12 + i * 4], "little")) for i in range(n)
                 if 8 + i * 4 + 4 <= len(blob)]
        return "-".join(["S", str(rev), str(authority)] + parti)
    except Exception:
        return None


def _ole_to_iso(d):
    """Data OLE automation (giorni dal 1899-12-30, float) -> ISO 8601 UTC."""
    if not d:
        return None
    try:
        base = datetime.datetime(1899, 12, 30, tzinfo=datetime.timezone.utc)
        return tempi.iso_utc(base + datetime.timedelta(days=d))
    except Exception:
        return None


def _intero(r, i):
    try:
        return r.get_value_data_as_integer(i)
    except Exception:
        return None


def _float(r, i):
    try:
        return r.get_value_data_as_floating_point(i)
    except Exception:
        raw = r.get_value_data(i)
        if raw and len(raw) == 8:
            return struct.unpack("<d", raw)[0]
        return None


def _mappa_id(tabella):
    """IdIndex -> app (stringa) o utente (SID), da SruDbIdMapTable."""
    m = {}
    for ri in range(tabella.number_of_records):
        r = tabella.get_record(ri)
        idx = _intero(r, 1)
        if idx is None:
            continue
        it = _intero(r, 0)
        blob = r.get_value_data(2)
        if blob is None:
            m[idx] = None
        elif it == 3:                                   # utente (SID)
            m[idx] = _sid(blob)
        else:                                            # applicazione (UTF-16)
            try:
                m[idx] = blob.decode("utf-16-le").rstrip("\x00")
            except Exception:
                m[idx] = None
    return m


def parse_srum(f):
    """Dal file ESE aperto: mappa gli ID e legge la Network Data Usage."""
    tabelle = {f.get_table(i).name: f.get_table(i) for i in range(f.number_of_tables)}
    idmap = _mappa_id(tabelle["SruDbIdMapTable"]) if "SruDbIdMapTable" in tabelle else {}
    rete = []
    net = tabelle.get(GUID_RETE)
    if net:
        col = {net.get_column(i).name: i for i in range(net.number_of_columns)}
        for ri in range(net.number_of_records):
            r = net.get_record(ri)
            app_id = _intero(r, col["AppId"])
            user_id = _intero(r, col["UserId"])
            rete.append({"artefatto": "uso_rete", "data": _ole_to_iso(_float(r, col["TimeStamp"])),
                         "app": idmap.get(app_id, app_id), "utente": idmap.get(user_id, user_id),
                         "bytes_inviati": _intero(r, col["BytesSent"]),
                         "bytes_ricevuti": _intero(r, col["BytesRecvd"])})
    return {"uso_rete": rete, "n_app_mappate": sum(1 for v in idmap.values() if isinstance(v, str))}


def analizza(fs):
    """Punto di aggancio per l'orchestratore: riceve il file system GIÀ aperto."""
    dati = None
    for p in PERCORSI:
        try:
            dati = comune.leggi(fs, p)
            print(f"SRUDB.dat in {p} ({len(dati)} byte)")
            break
        except OSError:
            continue
    if not dati:
        print("  SRUDB.dat non trovato.")
        return {}
    with comune.safe_tempdir("srum_") as d:
        tmp_path = os.path.join(d, "SRUDB.dat")
        with open(tmp_path, "wb") as fh:
            fh.write(dati)
        f = pyesedb.file()
        try:
            f.open(tmp_path)
            return parse_srum(f)
        finally:
            try:
                f.close()
            except Exception:
                pass


def main():
    ap = argparse.ArgumentParser(description="Estrae SRUM (uso rete per app/utente) da un'immagine.")
    ap.add_argument("--immagine", default=IMMAGINE)
    a = ap.parse_args()

    print(f"Immagine: {a.immagine}")
    img, fs, offset = comune.apri_immagine(a.immagine)
    print(f"SRUM — partizione offset {offset}")
    report = analizza(fs)
    img.close()

    os.makedirs(OUTPUT_DIR, exist_ok=True)
    with open(os.path.join(OUTPUT_DIR, "srum.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2, default=str)

    rete = report.get("uso_rete", [])
    print(f"\nRecord Network Data Usage: {len(rete)}  |  app mappate: {report.get('n_app_mappate')}")
    # top app per byte inviati (utile per esfiltrazione)
    per_app = {}
    for r in rete:
        a_ = r["app"] or "?"
        per_app[a_] = per_app.get(a_, 0) + (r["bytes_inviati"] or 0)
    top = sorted(per_app.items(), key=lambda x: -x[1])[:10]
    print("Top 10 app per byte INVIATI (esfiltrazione):")
    for app, inviati in top:
        print(f"  {inviati:>14,} B  {str(app)[:70]}")
    print(f"\nReport completo in {os.path.join(OUTPUT_DIR, 'srum.json')}")


if __name__ == "__main__":
    main()
