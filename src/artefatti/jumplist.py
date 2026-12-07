#!/usr/bin/env python3
'''
Asse C - Parser dei JumpList "automatici" di Windows 7+:
  `…/AppData/Roaming/Microsoft/Windows/Recent/AutomaticDestinations/<AppId>.automaticDestinations-ms`

Ogni file è un contenitore **OLE** che una singola applicazione aggiorna con i documenti aperti
di recente. Contiene:
  - flussi numerati  : ciascuno è un file **LNK** → destinazione del documento (path, volume);
  - flusso `DestList`: la lista MRU con, per voce, l'**ultimo accesso** (FILETIME), l'**hostname**
                       e il percorso. L'`AppId` (primi 16 hex del nome file) identifica l'app.

Librerie: olefile (MIT) + pylnk (LGPL). Output: output/jumplist.json + stampa. I LNK non si eseguono.
Uso:  poetry run python3 jumplist.py [--immagine <E01>]
'''
import os
import sys
import io
import json
import argparse
import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import comune
import tempi   # serializzazione timestamp centralizzata (precisione sub-secondo)
import olefile
import pylnk

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
TEST_DATA_DIR = os.path.normpath(os.path.join(CURRENT_DIR, "..", "..", "test_data"))
OUTPUT_DIR = os.path.join(CURRENT_DIR, "output")
IMMAGINE = os.path.join(TEST_DATA_DIR, "01_dischi", "nps-2008-jean.E01")

RECENT = "/AppData/Roaming/Microsoft/Windows/Recent/AutomaticDestinations"

# AppId noti (hash dell'applicazione); per gli altri si mostra l'hash grezzo
APPID_NOTI = {
    "5f7b5f1e01b83767": "Esplora file (Quick Access)",
    "1b4dd67f29cb1962": "Microsoft Word",
    "a7bd71699cd38d1c": "Microsoft Word",
    "adecfb853d77462a": "Microsoft Word 2016",
    "f01b4d95cf55d32a": "Esplora file (Win10)",
    "9b9cdc69c1c24e2b": "Blocco note",
    "7e4dca80246863e3": "Pannello di controllo",
    "9d1f905ce5044aee": "Microsoft Excel",
    "d00655d2aa12ff6d": "Microsoft Excel",
    "a52b0784bd667468": "Microsoft Excel 2016",
    "5d696d521de238c3": "Google Chrome",
}


def _filetime(ft):
    try:
        if not ft:
            return None
        return tempi.da_filetime(ft)
    except Exception:
        return None


def _destlist(data):
    """DestList (v3/v4) -> {entry_number: {ultimo_accesso, hostname, percorso}}.
    Layout per-voce (verificato su Win10 v4): hostname a 0x48, entry a 0x58, FILETIME
    ultimo accesso a 0x64, lunghezza path (caratteri) a 0x80, path UTF-16 a 0x82,
    poi 4 byte finali. Per versioni < 3 non si parsa (restano i LNK)."""
    out = {}
    if len(data) < 32:
        return out
    ver = int.from_bytes(data[0:4], "little")
    if ver < 3:
        return out
    off = 32
    while off + 0x82 <= len(data):
        try:
            host = data[off + 0x48:off + 0x58].split(b"\x00")[0].decode("ascii", "replace")
            entry = int.from_bytes(data[off + 0x58:off + 0x5C], "little")
            ft = int.from_bytes(data[off + 0x64:off + 0x6C], "little")
            plen = int.from_bytes(data[off + 0x80:off + 0x82], "little")
            if plen > 1024 or off + 0x82 + plen * 2 > len(data):
                break
            path = data[off + 0x82:off + 0x82 + plen * 2].decode("utf-16-le", "replace")
            out[entry] = {"ultimo_accesso": _filetime(ft), "hostname": host or None,
                          "percorso": path or None}
            off += 0x82 + plen * 2 + 4
        except Exception:
            break
    return out


def _lnk_target(dati):
    """Destinazione di un LNK (dai byte): percorso locale o di rete."""
    try:
        lnk = pylnk.file()
        lnk.open_file_object(io.BytesIO(dati))
        try:
            return lnk.local_path or lnk.network_path
        finally:
            lnk.close()
    except Exception:
        return None


def _parse_file(nome_file, dati):
    """Un .automaticDestinations-ms (OLE) -> record MRU uniti (DestList + LNK)."""
    appid = nome_file.split(".")[0]
    app = APPID_NOTI.get(appid, appid)
    out = []
    try:
        ole = olefile.OleFileIO(io.BytesIO(dati))
    except Exception as exc:
        comune._log.debug("OLE jumplist non valido (%s): %s", nome_file, exc)
        return out
    destlist = {}
    lnk_target = {}
    try:
        for s in ole.listdir():
            nome = s[0]
            try:
                with ole.openstream(nome) as st:
                    b = st.read()
            except Exception as exc:
                comune._log.debug("stream %s/%s non leggibile: %s", nome_file, nome, exc)
                continue
            if nome.lower() == "destlist":
                destlist = _destlist(b)
            else:
                try:
                    entry = int(nome, 16)        # i flussi numerati sono l'entry number in esadecimale
                except ValueError:
                    continue
                lnk_target[entry] = _lnk_target(b)
    finally:
        ole.close()
    for entry in sorted(set(destlist) | set(lnk_target)):
        d = destlist.get(entry, {})
        out.append({"artefatto": "jumplist", "app": app, "app_id": appid, "entry": entry,
                    "percorso": lnk_target.get(entry) or d.get("percorso"),
                    "ultimo_accesso": d.get("ultimo_accesso"), "hostname": d.get("hostname")})
    return out


def analizza(fs):
    """Punto di aggancio per l'orchestratore: riceve il file system GIÀ aperto."""
    out = []
    try:
        utenti = [e.info.name.name.decode("utf-8", "replace") for e in fs.open_dir("/Users")]
    except OSError:
        return out
    for u in utenti:
        if u in (".", "..", "Public", "Default", "Default User", "All Users", "desktop.ini"):
            continue
        cartella = f"/Users/{u}{RECENT}"
        try:
            d = fs.open_dir(cartella)
        except OSError:
            continue
        n_file = 0
        for e in d:
            nome = e.info.name.name.decode("utf-8", "replace")
            if not nome.lower().endswith(".automaticdestinations-ms"):
                continue
            try:
                dati = comune.leggi(fs, f"{cartella}/{nome}")
            except OSError:
                continue
            for r in _parse_file(nome, dati):
                r["utente"] = u
                out.append(r)
            n_file += 1
        if n_file:
            print(f"  {u}: {n_file} JumpList")
    return out


def main():
    ap = argparse.ArgumentParser(description="Estrae i JumpList automatici (documenti recenti per app) da un'immagine.")
    ap.add_argument("--immagine", default=IMMAGINE)
    a = ap.parse_args()

    print(f"Immagine: {a.immagine}")
    img, fs, offset = comune.apri_immagine(a.immagine)
    print(f"JumpList — partizione offset {offset}")
    voci = analizza(fs)
    img.close()

    os.makedirs(OUTPUT_DIR, exist_ok=True)
    with open(os.path.join(OUTPUT_DIR, "jumplist.json"), "w", encoding="utf-8") as f:
        json.dump(voci, f, ensure_ascii=False, indent=2, default=str)

    print(f"\nVoci JumpList: {len(voci)}")
    print("Esempi (app | ultimo accesso | percorso):")
    for r in voci[:15]:
        print(f"  {str(r['app'])[:28]:28s} {r['ultimo_accesso']}  {str(r['percorso'])[:60]}")
    print(f"\nReport completo in {os.path.join(OUTPUT_DIR, 'jumplist.json')}")


if __name__ == "__main__":
    main()
