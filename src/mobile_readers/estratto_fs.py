'''
A5 - Lettore di un estratto del FILE SYSTEM completo (FFS) di un telefono: zip o tar prodotto
da Cellebrite/GrayKey (iOS) o da un dump /data (Android), oppure i ritagli di test iLEAPP/ALEAPP.
A differenza del backup, qui NON serve nessuna chiave: lo strumento di acquisizione ha già
decifrato tutto, quindi l'estrazione che riceviamo è in chiaro. Il nostro compito è solo aprire
l'archivio e leggere la STRUTTURA (albero). Dipendenze: zipfile e tarfile (standard).
'''
import datetime
import json
import os
import sys
import tarfile
import zipfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "common"))
from albero import stampa_albero   # visualizzatore condiviso (src/common/albero.py)
from classifica_utilita import applica_utilita, conteggio_utilita   # A11
from forense_io import log_forense
from tipo_file import mime_e_categoria   # A11 inc.2: tipo vero dai byte (firma), non dall'estensione
import tempi   # serializzazione timestamp centralizzata (precisione sub-secondo)

_log = log_forense("estratto_fs")

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
TEST_DATA_DIR = os.path.normpath(os.path.join(CURRENT_DIR, "..", "..", "test_data"))
OUTPUT_DIR = os.path.join(CURRENT_DIR, "output")

# Quale estratto leggere. Esempi disponibili:
#   iOS:     05_mobile/testdata.sms.sms.josh_ios15_ffs.zip
#            05_mobile/testdata.whatsApp.whatsAppMessages.josh_ios15_ffs.zip
#   Android: 05_mobile/android_ffs_aleapp/testdata.smsmms.get_sms_mms_combined.anne_a15.zip
ESTRATTO = os.path.join(TEST_DATA_DIR, "05_mobile", "testdata.sms.sms.josh_ios15_ffs.zip")

# Nomi di database tipici da far risaltare (per il parsing futuro, asse B).
INTERESSANTI = ("sms.db", "mmssms.db", "ChatStorage.sqlite", "msgstore.db",
                "contacts2.db", "AddressBook.sqlitedb", "knowledgeC.db", "CallHistory.storedata")


def _zip_dt_iso(dt_tuple):
    try:
        return datetime.datetime(*dt_tuple, tzinfo=datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except (TypeError, ValueError):
        return None


def _tar_mtime_iso(mtime):
    return tempi.da_unix(mtime) if mtime else None


def voci_da_zip(percorso):
    with zipfile.ZipFile(percorso) as z:
        voci = []
        for i in z.infolist():
            iso_m = _zip_dt_iso(getattr(i, "date_time", None))
            v = {"percorso": i.filename.rstrip("/"),
                 "tipo": "cartella" if i.is_dir() else "file",
                 "dimensione": None if i.is_dir() else i.file_size,
                 "date": {"modifica": iso_m} if iso_m else {}}
            if v["tipo"] == "file":
                v["sorgente"] = {"tipo": "zip", "membro": i.filename}   # A11 inc.3: come rileggere i byte
                if v["dimensione"]:                                     # tipo vero dai primi byte (firma)
                    try:
                        with z.open(i) as f:
                            v["mime"], v["categoria"] = mime_e_categoria(f.read(8192))
                    except Exception as e:
                        _log.debug("sniff MIME membro zip %r fallito: %s", i.filename, e)
            voci.append(v)
        return voci


def voci_da_tar(percorso):
    with tarfile.open(percorso) as t:                 # gestisce .tar, .tar.gz, .tar.xz ...
        voci = []
        for m in t.getmembers():
            tipo = "cartella" if m.isdir() else ("link" if m.issym() or m.islnk() else "file")
            iso_m = _tar_mtime_iso(getattr(m, "mtime", None))
            v = {"percorso": m.name, "tipo": tipo, "dimensione": m.size if m.isfile() else None,
                 "date": {"modifica": iso_m} if iso_m else {}}
            if tipo == "file":
                v["sorgente"] = {"tipo": "tar", "membro": m.name}      # A11 inc.3: come rileggere i byte
                if m.size:
                    f = None
                    try:
                        f = t.extractfile(m)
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
        return voci


def leggi_estratto(percorso):
    """Riconosce il tipo di archivio dal contenuto (non dall'estensione) e restituisce le voci."""
    if zipfile.is_zipfile(percorso):
        return "zip", voci_da_zip(percorso)
    if tarfile.is_tarfile(percorso):
        return "tar", voci_da_tar(percorso)
    raise ValueError("non è né uno zip né un tar")


def main():
    print(f"Estratto: {ESTRATTO}")
    tipo_archivio, voci = leggi_estratto(ESTRATTO)
    applica_utilita(voci)                                 # A11
    conteggi = {t: sum(1 for v in voci if v["tipo"] == t) for t in ("file", "cartella", "link")}
    print(f"  archivio: {tipo_archivio}   voci: {len(voci)}  {conteggi}")
    print(f"  per utilità: {conteggio_utilita(voci)}")

    print("\nStruttura:")
    stampa_albero(voci, max_figli=15)

    os.makedirs(OUTPUT_DIR, exist_ok=True)
    nome_out = "estratto_" + os.path.splitext(os.path.basename(ESTRATTO))[0] + ".jsonl"
    percorso_out = os.path.join(OUTPUT_DIR, nome_out)
    with open(percorso_out, "w", encoding="utf-8") as f:
        for v in voci:
            f.write(json.dumps(v, ensure_ascii=False) + "\n")
    print(f"\nScritte {len(voci)} voci in {percorso_out}")

    print("\nDatabase di interesse presenti (per il parsing futuro):")
    trovati = [v for v in voci if v["tipo"] == "file" and os.path.basename(v["percorso"]) in INTERESSANTI]
    for v in trovati:
        print(f"  {v['percorso']}  ({v['dimensione']} byte)")
    if not trovati:
        print("  (nessuno tra quelli noti in questo ritaglio)")


if __name__ == "__main__":
    main()
