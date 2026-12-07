'''
A3 - Lettore del backup Android "adb backup" (.ab). Formato semplice, utile per vedere
dal vivo la catena di decifratura. Struttura del file:
  - intestazione di testo (righe terminate da \\n):
      riga 0: "ANDROID BACKUP"
      riga 1: versione         (es. 1 o 5)
      riga 2: compresso        (1 = sì, flusso zlib; 0 = no)
      riga 3: cifratura        ("none" oppure "AES-256")
    se cifrato, altre 5 righe: salt password, salt checksum, n. iterazioni, IV utente, blob master key;
  - payload: (AES-CBC se cifrato) -> (zlib se compresso) -> un archivio TAR con i file.

Catena di decifratura (ipotesi: password fornita):
  password --PBKDF2--> chiave utente --AES--> [IV + master key + checksum]
  master key --AES--> payload --zlib--> TAR
Qui leggiamo solo la STRUTTURA (albero dei file del TAR). Dipendenze: pycryptodome (AES, PBKDF2),
zlib e tarfile (standard).
'''
import datetime
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "common"))
from albero import stampa_albero   # visualizzatore condiviso (src/common/albero.py)
from android_ab import PasswordErrata, apri_ab
from classifica_utilita import applica_utilita, conteggio_utilita   # A11
from forense_io import log_forense
from tipo_file import mime_e_categoria   # A11 inc.2: tipo vero dai byte (firma)
import tempi   # serializzazione timestamp centralizzata (precisione sub-secondo)

_log = log_forense("backup_android")

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
TEST_DATA_DIR = os.path.normpath(os.path.join(CURRENT_DIR, "..", "..", "test_data"))
OUTPUT_DIR = os.path.join(CURRENT_DIR, "output")

# Quale backup leggere e con quale password (None se non cifrato).
# backup.ab / backup3.ab: non cifrati. backup2.ab: cifrato, password "123456".
BACKUP = os.path.join(TEST_DATA_DIR, "05_mobile", "android_backup", "backup2.ab")
PASSWORD = "123456"


def _tar_mtime_iso(mtime):
    return tempi.da_unix(mtime) if mtime else None


def voci_da_ab(percorso, password=None):
    """Decodifica il .ab (intestazione, eventuale AES-CBC, zlib, tar) e restituisce le voci (albero)
    con sorgente 'tar', chiudendo il tarfile e il temp dir. Solleva PasswordErrata se pw errata."""
    _meta, tar = apri_ab(percorso, password)
    voci = []
    try:
        for m in tar.getmembers():
            tipo = "cartella" if m.isdir() else ("link" if m.issym() else "file")
            iso_m = _tar_mtime_iso(getattr(m, "mtime", None))
            v = {
                "percorso": m.name,                       # percorso dentro il backup (es. apps/<pkg>/...)
                "tipo": tipo,
                "dimensione": m.size if m.isfile() else None,
                "date": {"modifica": iso_m} if iso_m else {},
            }
            if tipo == "file":
                v["sorgente"] = {"tipo": "tar", "membro": m.name}   # A11 inc.3 (serve un contesto che ri-decodifichi il .ab)
                if m.size:                                # A11 inc.2: tipo vero dai primi byte del membro tar
                    f = None
                    try:
                        f = tar.extractfile(m)
                        if f:
                            v["mime"], v["categoria"] = mime_e_categoria(f.read(8192))
                    except Exception as e:
                        _log.debug("sniff MIME membro tar %r fallito: %s", m.name, e)
                    finally:
                        if f is not None:
                            try:
                                f.close()
                            except Exception:
                                pass
            voci.append(v)
    finally:
        tar.close()
    applica_utilita(voci)                             # A11
    return voci


def main():
    print(f"Backup: {BACKUP}")
    try:
        voci = voci_da_ab(BACKUP, PASSWORD)
    except Exception as errore:
        print(f"  Impossibile aprire: {type(errore).__name__}: {errore}")
        raise SystemExit

    conteggi = {t: sum(1 for v in voci if v["tipo"] == t) for t in ("file", "cartella", "link")}
    print(f"\nVoci: {len(voci)}  {conteggi}")
    print(f"Per utilità: {conteggio_utilita(voci)}")

    print("\nStruttura:")
    stampa_albero(voci, max_figli=20)

    os.makedirs(OUTPUT_DIR, exist_ok=True)
    percorso_out = os.path.join(OUTPUT_DIR, "backup_android_inventario.jsonl")
    with open(percorso_out, "w", encoding="utf-8") as f:
        for v in voci:
            f.write(json.dumps(v, ensure_ascii=False) + "\n")
    print(f"\nScritte {len(voci)} voci in {percorso_out}")


if __name__ == "__main__":
    main()
