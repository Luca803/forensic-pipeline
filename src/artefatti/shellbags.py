#!/usr/bin/env python3
'''
Asse C - Parser degli ShellBags di Windows: le **cartelle esplorate** con Esplora file
(anche su dischi esterni ora scollegati o cartelle poi cancellate).

Stanno nel registro per-utente, come albero di chiavi `BagMRU`:
  - UsrClass.dat : `\\Local Settings\\Software\\Microsoft\\Windows\\Shell\\BagMRU`
  - NTUSER.DAT   : `\\Software\\Microsoft\\Windows\\Shell\\BagMRU`
Ogni nodo-figlio ha, nel valore numerico del genitore, uno **shell item** binario (ITEMIDLIST)
che contiene il nome della cartella (volume, cartella, known-folder). Il percorso completo è la
catena dei nomi dalla radice; il timestamp della chiave ≈ ultima visita a quella cartella.

Librerie: regipy (hive) + pyfwsi (shell item). Output: output/shellbags.json + stampa.
Uso:  poetry run python3 shellbags.py [--immagine <E01>]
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
import pyfwsi

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
TEST_DATA_DIR = os.path.normpath(os.path.join(CURRENT_DIR, "..", "..", "test_data"))
OUTPUT_DIR = os.path.join(CURRENT_DIR, "output")
IMMAGINE = os.path.join(TEST_DATA_DIR, "01_dischi", "nps-2008-jean.E01")

# known-folder GUID -> etichetta (le più comuni; per le altre si mostra la GUID)
KNOWN = {
    "20d04fe0-3aea-1069-a2d8-08002b30309d": "Questo PC",
    "59031a47-3f72-44a7-89c5-5595fe6b30ee": "Cartella utente",
    "f02c1a0d-be21-4350-88b0-7367fc96ef3c": "Rete",
    "031e4825-7b94-4dc3-b131-e946b44c8dd5": "Librerie",
    "b4bfcc3a-db2c-424c-b029-7fe99a87c641": "Desktop",
    "d3162b92-9365-467a-956b-92703aca08af": "Documenti",
}

POSIZIONI = [  # (hive, percorso del BagMRU dentro l'hive)
    ("UsrClass.dat", "\\Local Settings\\Software\\Microsoft\\Windows\\Shell\\BagMRU"),
    ("NTUSER.DAT", "\\Software\\Microsoft\\Windows\\Shell\\BagMRU"),
]


def _ts(sk):
    try:
        ft = sk.header.last_modified
        if not ft:
            return None
        return tempi.da_filetime(ft)
    except Exception:
        return None


def _nome_item(it):
    """Nome leggibile di uno shell item (cartella, volume o known-folder)."""
    tipo = type(it).__name__
    try:
        if tipo == "volume":
            return it.name
        if tipo == "file_entry":
            try:
                for j in range(it.number_of_extension_blocks):
                    ln = getattr(it.get_extension_block(j), "long_name", None)
                    if ln:
                        return ln
            except Exception:
                pass
            return it.name
        if tipo == "root_folder":
            g = (getattr(it, "shell_folder_identifier", None) or "").lower()
            return KNOWN.get(g, "{" + g + "}" if g else "?")
        if tipo == "network_location":
            return getattr(it, "name", None) or getattr(it, "location", None)
    except Exception:
        pass
    return getattr(it, "name", None)


def _nome_valore(data):
    """Dal blob di un valore BagMRU, il nome dell'ultimo shell item."""
    try:
        il = pyfwsi.item_list()
        il.copy_from_byte_stream(bytes(data))
        if il.number_of_items:
            return _nome_item(il.get_item(il.number_of_items - 1))
    except Exception:
        pass
    return None


def _walk(hive, key_path, percorso_padre, out, prof=0):
    """Ricorre il BagMRU: i nomi dei figli stanno nei valori numerici del nodo corrente."""
    if prof > 40:
        return
    try:
        key = hive.get_key(key_path)
    except Exception:
        return
    nomi = {}
    for v in key.get_values():
        if v.name.isdigit() and isinstance(v.value, (bytes, bytearray)):
            nomi[v.name] = _nome_valore(v.value)
    for sk in key.iter_subkeys():
        if not sk.name.isdigit():
            continue
        nome = nomi.get(sk.name) or "?"
        if not percorso_padre:
            full = nome
        elif percorso_padre.endswith("\\"):     # es. volume "D:\" -> niente barra doppia
            full = percorso_padre + nome
        else:
            full = percorso_padre + "\\" + nome
        out.append({"artefatto": "shellbag", "percorso": full, "ultimo_accesso": _ts(sk)})
        _walk(hive, f"{key_path}\\{sk.name}", full, out, prof + 1)


def _parse_hive(fs, percorso, bag_path):
    out = []
    try:
        with comune.apri_hive_con_log(fs, percorso) as hive:
            hive.get_key(bag_path)                 # esiste?
            _walk(hive, bag_path, "", out)
    except Exception as exc:
        comune._log.debug("shellbags non leggibili su %s: %s", percorso, exc)
        return []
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
        for hive_nome, bag in POSIZIONI:
            percorso = (f"/Users/{u}/AppData/Local/Microsoft/Windows/{hive_nome}"
                        if hive_nome == "UsrClass.dat" else f"/Users/{u}/{hive_nome}")
            voci = _parse_hive(fs, percorso, bag)
            for r in voci:
                r["utente"] = u
                r["hive"] = hive_nome
            if voci:
                print(f"  {u}/{hive_nome}: {len(voci)} shellbag")
            out.extend(voci)
    return out


def main():
    ap = argparse.ArgumentParser(description="Estrae gli ShellBags (cartelle esplorate) da un'immagine.")
    ap.add_argument("--immagine", default=IMMAGINE)
    a = ap.parse_args()

    print(f"Immagine: {a.immagine}")
    img, fs, offset = comune.apri_immagine(a.immagine)
    print(f"ShellBags — partizione offset {offset}")
    voci = analizza(fs)
    img.close()

    os.makedirs(OUTPUT_DIR, exist_ok=True)
    with open(os.path.join(OUTPUT_DIR, "shellbags.json"), "w", encoding="utf-8") as f:
        json.dump(voci, f, ensure_ascii=False, indent=2, default=str)

    print(f"\nShellBags: {len(voci)}")
    print("Esempi (ultimo accesso | percorso):")
    for r in voci[:20]:
        print(f"  {r['ultimo_accesso']}  {r['percorso']}")
    print(f"\nReport completo in {os.path.join(OUTPUT_DIR, 'shellbags.json')}")


if __name__ == "__main__":
    main()
