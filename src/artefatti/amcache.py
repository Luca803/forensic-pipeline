#!/usr/bin/env python3
'''
Asse C - Parser di AmCache (Windows 8/10/11): `\\Windows\\AppCompat\\Programs\\Amcache.hve`.

AmCache è un hive di registro (quindi si legge con regipy, come il Registro) che il sistema
aggiorna automaticamente: tiene traccia dei **programmi presenti ed eseguiti** anche dopo che
sono stati cancellati. Per l'analisi forense è prezioso perché conserva, per ogni eseguibile:
percorso completo, **hash SHA-1** del file, editore, versione, tipo di binario e l'istante in
cui AmCache lo ha registrato (≈ prima esecuzione/installazione, dal timestamp della chiave).

Chiavi usate (schema Windows 10):
  - \\Root\\InventoryApplicationFile : i FILE eseguibili visti (path, SHA-1, editore, versione...);
  - \\Root\\InventoryApplication     : le APPLICAZIONI installate (nome, editore, data, cartella).

Libreria: regipy (MIT). Output: output/amcache.json + stampa a video.
Uso:  poetry run python3 amcache.py [--immagine <E01>]
'''
import os
import sys
import argparse
import datetime
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import comune
import tempi   # serializzazione timestamp centralizzata (precisione sub-secondo)

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
TEST_DATA_DIR = os.path.normpath(os.path.join(CURRENT_DIR, "..", "..", "test_data"))
OUTPUT_DIR = os.path.join(CURRENT_DIR, "output")
IMMAGINE = os.path.join(TEST_DATA_DIR, "01_dischi", "nps-2008-jean.E01")

PERCORSI_HVE = ["/Windows/AppCompat/Programs/Amcache.hve",
                "/Windows/appcompat/Programs/Amcache.hve"]





def _ts(sk):
    """Ultima scrittura della chiave (FILETIME, 100ns dal 1601) -> ISO UTC:
    ≈ quando AmCache ha registrato la voce (prima esecuzione/installazione)."""
    try:
        ft = sk.header.last_modified
        if not ft:
            return None
        return tempi.da_filetime(ft)
    except Exception:
        return None


def _valori(sk):
    try:
        return {v.name: v.value for v in sk.iter_values()}
    except Exception:
        return {}


def _sha1(fileid):
    """FileId AmCache = '0000' + 40 esadecimali di SHA-1; togliamo il prefisso."""
    if isinstance(fileid, str) and len(fileid) == 44 and fileid.startswith("0000"):
        return fileid[4:]
    return fileid or None


def _file_eseguiti(hive):
    out = []
    try:
        chiave = hive.get_key("\\Root\\InventoryApplicationFile")
    except Exception:
        return out
    for sk in chiave.iter_subkeys():
        v = _valori(sk)
        out.append({"artefatto": "file_amcache", "percorso": v.get("LowerCaseLongPath"),
                    "nome": v.get("Name"), "sha1": _sha1(v.get("FileId")),
                    "editore": v.get("Publisher"), "versione": v.get("Version"),
                    "prodotto": v.get("ProductName"), "tipo_binario": v.get("BinaryType"),
                    "dimensione": v.get("Size"), "registrato": _ts(sk)})
    return out


def _app_installate(hive):
    out = []
    try:
        chiave = hive.get_key("\\Root\\InventoryApplication")
    except Exception:
        return out
    for sk in chiave.iter_subkeys():
        v = _valori(sk)
        out.append({"artefatto": "app_amcache", "nome": v.get("Name"),
                    "editore": v.get("Publisher"), "versione": v.get("Version"),
                    "installato": v.get("InstallDate"), "cartella": v.get("RootDirPath"),
                    "tipo": v.get("Type"), "sorgente": v.get("Source"), "registrato": _ts(sk)})
    return out


def parse_amcache(hive):
    """Dato un RegistryHive di Amcache.hve, estrae file eseguiti e app installate."""
    return {"file_eseguiti": _file_eseguiti(hive), "app_installate": _app_installate(hive)}


def analizza(fs):
    """Punto di aggancio per l'orchestratore: riceve il file system GIÀ aperto."""
    for p in PERCORSI_HVE:
        try:
            with comune.apri_hive_con_log(fs, p) as hive:
                print(f"Amcache.hve in {p}")
                return parse_amcache(hive)
        except OSError:
            continue
        except Exception as exc:
            comune._log.warning("errore parsing Amcache %s: %s", p, exc)
            return {}
    print("  Amcache.hve non trovato.")
    return {}


def main():
    ap = argparse.ArgumentParser(description="Estrae AmCache (programmi presenti/eseguiti) da un'immagine.")
    ap.add_argument("--immagine", default=IMMAGINE)
    a = ap.parse_args()

    print(f"Immagine: {a.immagine}")
    img, fs, offset = comune.apri_immagine(a.immagine)
    print(f"AmCache — partizione offset {offset}")
    report = analizza(fs)
    img.close()

    os.makedirs(OUTPUT_DIR, exist_ok=True)
    with open(os.path.join(OUTPUT_DIR, "amcache.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2, default=str)

    fe = report.get("file_eseguiti", [])
    ap_ = report.get("app_installate", [])
    print(f"\nFile eseguibili in AmCache: {len(fe)}  |  app installate: {len(ap_)}")
    print("Esempi file (percorso | sha1 | registrato):")
    for r in fe[:10]:
        print(f"  - {r['percorso']}  [{r['sha1']}]  {r['registrato']}")
    print("Esempi app installate:")
    for r in ap_[:8]:
        print(f"  - {r['nome']!r} ({r['editore']}) {r['versione']}  installato={r['installato']}")
    print(f"\nReport completo in {os.path.join(OUTPUT_DIR, 'amcache.json')}")


if __name__ == "__main__":
    main()
