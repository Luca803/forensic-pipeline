'''
A4 - Lettore del backup iTunes/Finder (iOS) CIFRATO. Stesso obiettivo di A2 (leggere la
struttura dal Manifest.db), ma il Manifest.db e i file sono cifrati: serve la password del
backup (ipotesi: fornita). La decifratura la fa la libreria iphone_backup_decrypt (MIT).

Catena (vedi guida 3.C):
  password --PBKDF2(migliaia di iterazioni)--> chiavi di classe (dal keybag in Manifest.plist)
  --> chiave di Manifest.db --> Manifest.db in chiaro --> (per ogni file) la sua chiave --> file in chiaro
Qui ci fermiamo al Manifest.db: leggiamo l'albero. L'estrazione del contenuto dei singoli file
(es. sms.db, ChatStorage.sqlite) è un passo successivo (parsing, asse B).
'''
import json
import mimetypes
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "common"))
from albero import stampa_albero   # visualizzatore condiviso (src/common/albero.py)
from classifica_utilita import CATEGORIA_PER_ESTENSIONE, applica_utilita, conteggio_utilita   # A11
from ios_manifest import voci_da_cursor, conteggi_per_tipo
from tipo_file import categoria_da_mime
from iphone_backup_decrypt import EncryptedBackup, IncorrectPassphraseError

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
TEST_DATA_DIR = os.path.normpath(os.path.join(CURRENT_DIR, "..", "..", "test_data"))
OUTPUT_DIR = os.path.join(CURRENT_DIR, "output")

# Backup cifrato di Hickman (iPhone 8, iOS 15.3.1) e password del backup (dal PDF di creazione).
BACKUP = os.path.join(TEST_DATA_DIR, "05_mobile", "ios_backup_cifrato_hickman",
                      "c50d35ac85f428883e3b6fa3893599da85f708ea")
PASSWORD = "MyBackup123"


def voci_da_backup_cifrato(cartella, password):
    """Decifra keybag + Manifest.db con la password e restituisce le voci (albero), con sorgente
    'ios_cifrato' (dominio+percorso relativo). Solleva IncorrectPassphraseError se la password è errata."""
    backup = EncryptedBackup(backup_directory=cartella, passphrase=password)
    backup.test_decryption()                          # IncorrectPassphraseError se sbagliata
    with backup.manifest_db_cursor() as cur:          # cursore sul Manifest.db DECIFRATO
        voci = voci_da_cursor(cur)
    for v in voci:                                    # A11 inc.3: come rileggere i byte (decifra per dominio+percorso)
        if v["tipo"] == "file" and "/" in v.get("percorso", ""):
            dominio, rel = v["percorso"].split("/", 1)
            v["sorgente"] = {"tipo": "ios_cifrato", "relative_path": rel, "domain_like": dominio}
            mime, _ = mimetypes.guess_type(rel)
            est = os.path.splitext(rel.lower())[1]
            if mime:
                v["mime"] = mime
                v["categoria"] = categoria_da_mime(mime)
            elif est in CATEGORIA_PER_ESTENSIONE:
                v["categoria"] = CATEGORIA_PER_ESTENSIONE[est]
                if est in (".heic", ".webp"):
                    v["mime"] = f"image/{est.lstrip('.')}"
                elif est in (".txt", ".csv", ".html", ".xml", ".rtf"):
                    v["mime"] = "text/plain"
                elif est == ".pdf":
                    v["mime"] = "application/pdf"
                elif est in (".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".pages", ".numbers", ".key"):
                    v["mime"] = "application/octet-stream"
    applica_utilita(voci)                             # A11
    return voci


def main():
    print(f"Backup cifrato: {BACKUP}")
    try:
        voci = voci_da_backup_cifrato(BACKUP, PASSWORD)
    except IncorrectPassphraseError:
        print("  Password errata: impossibile decifrare il keybag. Esco.")
        raise SystemExit
    print(f"  Password corretta: keybag e Manifest.db decifrati.")

    print(f"\nVoci: {len(voci)}  {conteggi_per_tipo(voci)}")
    print(f"Per utilità: {conteggio_utilita(voci)}")

    print("\nStruttura (prime voci per ramo):")
    stampa_albero(voci, max_figli=12)

    os.makedirs(OUTPUT_DIR, exist_ok=True)
    percorso_out = os.path.join(OUTPUT_DIR, "backup_itunes_cifrato_inventario.jsonl")
    with open(percorso_out, "w", encoding="utf-8") as f:
        for v in voci:
            f.write(json.dumps(v, ensure_ascii=False) + "\n")
    print(f"\nScritte {len(voci)} voci in {percorso_out}")

    # Esempio: dove si troverebbero i dati "interessanti" (li estrarremo nella fase di parsing).
    INTERESSANTI = ["Library/SMS/sms.db", "ChatStorage.sqlite", "AddressBook.sqlitedb"]
    print("\nFile di interesse presenti nel backup (per il parsing futuro):")
    for v in voci:
        if any(v["percorso"].endswith(x) for x in INTERESSANTI):
            print(f"  {v['percorso']}  ({v['dimensione']} byte)  fileID={v['fileID']}")


if __name__ == "__main__":
    main()
