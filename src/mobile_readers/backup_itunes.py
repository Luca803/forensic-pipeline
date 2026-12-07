'''
A2 - Lettore del backup iTunes/Finder (iOS) IN CHIARO. Un backup NON è un disco: è una
cartella con Manifest.db (indice SQLite, una riga per file), Info.plist/Manifest.plist
(metadati) e i file veri rinominati con il loro SHA-1 in sottocartelle xx/.
Qui leggiamo la STRUTTURA (percorso reale, tipo, dimensione, date). La logica del Manifest
sta in ios_manifest.py (condivisa con A4). Un backup cifrato (Manifest.db illeggibile) -> A4.
'''
import json
import os
import plistlib
import re
import sqlite3
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "common"))
from albero import stampa_albero   # visualizzatore condiviso (src/common/albero.py)
from classifica_utilita import applica_utilita, conteggio_utilita   # A11
from forense_io import log_forense, open_sqlite_readonly
from ios_manifest import conteggi_per_tipo, voci_da_cursor
from tipo_file import mime_e_categoria   # A11 inc.2: tipo vero dai byte (firma)

_log = log_forense("backup_itunes")
_RE_FILEID = re.compile(r"^[0-9a-fA-F]{40}$")

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
TEST_DATA_DIR = os.path.normpath(os.path.join(CURRENT_DIR, "..", "..", "test_data"))
OUTPUT_DIR = os.path.join(CURRENT_DIR, "output")

# In chiaro: "ios_backup" (MVT) o "ios_backup_fcsc/backup". Il backup di Hickman è cifrato -> usa backup_itunes_cifrato.py (A4).
BACKUP = os.path.join(TEST_DATA_DIR, "05_mobile", "ios_backup")


def carica_plist(cartella, nome):
    percorso = os.path.join(cartella, nome)
    if not os.path.isfile(percorso):
        return {}
    with open(percorso, "rb") as f:
        return plistlib.load(f)


def _risolvi_file_backup(cartella_real, fid):
    """Valida `fileID` (40 hex SHA-1) e verifica che il path risolto resti dentro `cartella_real`."""
    if not isinstance(fid, str) or not _RE_FILEID.fullmatch(fid):
        return None
    candidato = os.path.join(cartella_real, fid[:2], fid)
    target_real = os.path.realpath(candidato)
    try:
        if os.path.commonpath([cartella_real, target_real]) != cartella_real:
            return None
    except ValueError:
        return None
    return target_real


def voci_da_backup(cartella):
    """Legge il Manifest.db IN CHIARO in sola lettura stretta (immutable) e restituisce le voci
    (albero) con sorgente/mime/utilità. Solleva sqlite3.DatabaseError se Manifest.db è cifrato."""
    cartella_real = os.path.realpath(cartella)
    manifest_path = os.path.join(cartella_real, "Manifest.db")
    con = open_sqlite_readonly(manifest_path)
    try:
        con.execute("SELECT count(*) FROM Files")     # se cifrato: DatabaseError
        voci = voci_da_cursor(con.cursor())
    finally:
        con.close()

    for v in voci:                                    # A11 inc.2: tipo vero dai primi byte (file su disco, in chiaro)
        if v["tipo"] == "file" and v.get("fileID"):
            target_real = _risolvi_file_backup(cartella_real, v["fileID"])
            if target_real is None:
                _log.warning("fileID sospetto o fuori radice ignorato: %r (%s)",
                             v["fileID"], v.get("percorso"))
                continue
            v["sorgente"] = {"tipo": "file", "path": target_real}   # A11 inc.3: come rileggere i byte
            try:
                with open(target_real, "rb") as f:
                    v["mime"], v["categoria"] = mime_e_categoria(f.read(8192))
            except OSError as e:
                _log.debug("sniff MIME iOS fallito su %s: %s", target_real, e)
    applica_utilita(voci)                             # A11: marca ogni voce utile/scartabile/da_approfondire
    return voci


def main():
    info = carica_plist(BACKUP, "Info.plist")
    man = carica_plist(BACKUP, "Manifest.plist")
    print(f"Backup: {BACKUP}")
    print(f"  dispositivo: {info.get('Product Type')}  iOS {info.get('Product Version')}")
    print(f"  IsEncrypted (dichiarato): {bool(man.get('IsEncrypted'))}")

    # Non ci si fida del flag IsEncrypted: si prova ad aprire davvero il Manifest.db.
    try:
        voci = voci_da_backup(BACKUP)
    except sqlite3.DatabaseError:
        print("  Manifest.db NON leggibile: backup cifrato -> usa backup_itunes_cifrato.py (A4). Esco.")
        raise SystemExit

    print(f"\nVoci: {len(voci)}  {conteggi_per_tipo(voci)}")
    print(f"Per utilità: {conteggio_utilita(voci)}")

    print("\nStruttura (prime voci per ramo):")
    stampa_albero(voci, max_figli=12)

    os.makedirs(OUTPUT_DIR, exist_ok=True)
    percorso_out = os.path.join(OUTPUT_DIR, "backup_itunes_inventario.jsonl")
    with open(percorso_out, "w", encoding="utf-8") as f:
        for v in voci:
            f.write(json.dumps(v, ensure_ascii=False) + "\n")
    print(f"\nScritte {len(voci)} voci in {percorso_out}")


if __name__ == "__main__":
    main()
