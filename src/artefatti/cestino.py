#!/usr/bin/env python3
'''
Asse C - Parser del Cestino di Windows (artefatto: FILE CANCELLATI dall'utente).

Due formati, entrambi gestiti:
  - **XP/2003**: indice `INFO2` dentro `RECYCLER\\<SID>\\`; record con percorso originale, data,
    dimensione; il contenuto vero è nei `Dc<n>.<ext>` affiancati.
  - **Vista/7/8/10/11**: un file **`$I<id>.<ext>`** per ogni elemento, dentro `$Recycle.Bin\\<SID>\\`
    (versione, dimensione, data di cancellazione, percorso originale); il contenuto è nel `$R<id>...`.
In entrambi l'utente si ricava dal SID della cartella.

Librerie: solo standard. Output: output/cestino.jsonl + stampa.
Uso:  poetry run python3 cestino.py [--immagine <E01>]
'''
import os
import sys
import struct
import json
import argparse
import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import comune
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "common"))
import tempi   # serializzazione timestamp centralizzata (precisione sub-secondo)

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
TEST_DATA_DIR = os.path.normpath(os.path.join(CURRENT_DIR, "..", "..", "test_data"))
OUTPUT_DIR = os.path.join(CURRENT_DIR, "output")
IMMAGINE = os.path.join(TEST_DATA_DIR, "01_dischi", "nps-2008-jean.E01")

LETTERE = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
REC_SIZE_DEFAULT = 800          # dimensione di un record INFO2 su XP


def iso_filetime(ft):
    """FILETIME (100ns dal 1601) -> ISO 8601 UTC."""
    return tempi.da_filetime(ft) if ft else None


def parse_info2(dati, sid):
    """Record dell'indice INFO2 (XP): percorso originale, data di cancellazione, dimensione."""
    out = []
    if len(dati) < 20:
        return out
    raw_size = struct.unpack("<I", dati[12:16])[0]
    rec_size = REC_SIZE_DEFAULT if raw_size == 0 else raw_size
    if not (280 <= rec_size <= 65536):
        comune._log.warning("INFO2 SID %s: rec_size anomalo (%d), scarto", sid, rec_size)
        return out
    for off in range(20, len(dati) - rec_size + 1, rec_size):
        r = dati[off:off + rec_size]
        try:
            indice = struct.unpack("<I", r[260:264])[0]
            drive = struct.unpack("<I", r[264:268])[0]
            ft = struct.unpack("<Q", r[268:276])[0]
            dimensione = struct.unpack("<I", r[276:280])[0]
            unicode_path = r[280:rec_size].decode("utf-16-le", "replace").split("\x00")[0]
            ansi_path = r[0:260].split(b"\x00")[0].decode("latin-1", "replace")
            out.append({
                "sid": sid,
                "indice": indice,
                "unita": (LETTERE[drive] + ":" if drive < 26 else str(drive)),
                "cancellato": iso_filetime(ft),
                "dimensione": dimensione,
                "percorso_originale": unicode_path or ansi_path,
                "derivato": True,
            })
        except Exception as exc:
            comune._log.debug("record INFO2 corrotto a offset %d (SID %s): %s", off, sid, exc)
            continue
    return out


def parse_dollar_i(dati, sid):
    """File `$I` (Vista+): versione, dimensione, data di cancellazione, percorso originale."""
    if len(dati) < 24:
        return None
    ver = struct.unpack("<Q", dati[0:8])[0]
    dimensione = struct.unpack("<Q", dati[8:16])[0]
    ft = struct.unpack("<Q", dati[16:24])[0]
    if ver >= 2 and len(dati) >= 28:                 # Win10/11: lunghezza nome + path UTF-16
        nlen = struct.unpack("<I", dati[24:28])[0]
        if nlen > 32768:
            comune._log.warning("$I SID %s: lunghezza percorso anomala (%d)", sid, nlen)
            nlen = min(nlen, max(0, (len(dati) - 28) // 2))
        path = dati[28:28 + nlen * 2].decode("utf-16-le", "replace").split("\x00")[0]
    else:                                             # Vista/7/8: path fisso 260 caratteri
        path = dati[24:24 + 520].decode("utf-16-le", "replace").split("\x00")[0]
    return {"sid": sid, "cancellato": iso_filetime(ft), "dimensione": dimensione,
            "percorso_originale": path, "derivato": True}


def _cestino_xp(fs, out):
    base = comune.prima_cartella(fs, ["/RECYCLER", "/Recycler"])
    if not base:
        return
    try:
        sids = [e.info.name.name.decode("utf-8", "replace") for e in fs.open_dir(base)]
    except OSError:
        return
    for sid in sids:
        if sid.startswith("S-"):
            try:
                out.extend(parse_info2(comune.leggi(fs, f"{base}/{sid}/INFO2"), sid))
            except OSError:
                continue
            except Exception as exc:
                comune._log.warning("INFO2 %s/%s: %s", base, sid, exc)


def _cestino_moderno(fs, out):
    base = comune.prima_cartella(fs, ["/$Recycle.Bin", "/$RECYCLE.BIN"])
    if not base:
        return
    try:
        sids = [e.info.name.name.decode("utf-8", "replace") for e in fs.open_dir(base)]
    except OSError:
        return
    for sid in sids:
        if not sid.startswith("S-"):
            continue
        try:
            d = fs.open_dir(f"{base}/{sid}")
        except OSError:
            continue
        for e in d:
            nome = e.info.name.name.decode("utf-8", "replace")
            if not nome.startswith("$I"):            # $I = indice; $R = contenuto
                continue
            try:
                rec = parse_dollar_i(comune.leggi(fs, f"{base}/{sid}/{nome}"), sid)
                if rec:
                    rec["file_indice"] = nome
                    out.append(rec)
            except Exception as exc:
                comune._log.warning("file $I %s/%s/%s: %s", base, sid, nome, exc)


def analizza(fs):
    """Legge il Cestino per ogni utente, sia XP (INFO2) sia Vista+ ($Recycle.Bin/$I).
    Punto di aggancio per l'orchestratore."""
    out = []
    _cestino_xp(fs, out)
    _cestino_moderno(fs, out)
    if out:
        print(f"  {len(out)} file nel Cestino")
    else:
        print("  Cestino non trovato (né INFO2 XP né $Recycle.Bin).")
    return out


def main():
    ap = argparse.ArgumentParser(description="Estrae l'indice del Cestino (INFO2, XP) da un'immagine E01.")
    ap.add_argument("--immagine", default=IMMAGINE)
    a = ap.parse_args()

    print(f"Immagine: {a.immagine}")
    img, fs, offset = comune.apri_immagine(a.immagine)
    print(f"Cestino — partizione offset {offset}")
    record = analizza(fs)
    img.close()

    os.makedirs(OUTPUT_DIR, exist_ok=True)
    out = os.path.join(OUTPUT_DIR, "cestino.jsonl")
    with open(out, "w", encoding="utf-8") as fout:
        for r in record:
            fout.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"\nScritti {len(record)} file in {out}")
    for r in record:
        print(f"  {r['cancellato']}  {r['percorso_originale']}  ({r['dimensione']} byte)")


if __name__ == "__main__":
    main()
