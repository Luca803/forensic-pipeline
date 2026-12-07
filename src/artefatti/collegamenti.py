#!/usr/bin/env python3
'''
Asse C - Parser dei collegamenti LNK (artefatto: FILE APERTI DI RECENTE dall'utente).

Windows crea un `.lnk` nella cartella "Recent" di un utente ogni volta che apre un file
(anche da chiavetta USB o condivisione di rete). Da ogni LNK si ricava il **percorso del file
di destinazione**, la sua dimensione, le date MACB del target e il **numero di serie del volume**
su cui stava — utile anche quando il file originale non c'è più.

Libreria: pylnk (liblnk, LGPL). Output: output/collegamenti.jsonl + stampa.
Uso:  poetry run python3 collegamenti.py [--immagine <E01>]
'''
import os
import sys
import io
import json
import argparse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import comune
import tempi   # serializzazione timestamp centralizzata (precisione sub-secondo)
import pylnk

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
TEST_DATA_DIR = os.path.normpath(os.path.join(CURRENT_DIR, "..", "..", "test_data"))
OUTPUT_DIR = os.path.join(CURRENT_DIR, "output")
IMMAGINE = os.path.join(TEST_DATA_DIR, "01_dischi", "nps-2008-jean.E01")

# dove stanno i LNK "recenti": XP e Vista+
BASI_RECENT = [
    ("/Documents and Settings", "Recent"),                       # XP: <utente>/Recent
    ("/Users", "AppData/Roaming/Microsoft/Windows/Recent"),      # Vista+
]


def iso(dt):
    return tempi.iso_utc(dt) if dt else None


def cartelle_recent(fs):
    """[(utente, percorso_cartella_Recent)] per ogni utente che ne ha una."""
    out = []
    for base, sub in BASI_RECENT:
        try:
            utenti = [e.info.name.name.decode("utf-8", "replace") for e in fs.open_dir(base)]
        except OSError:
            continue
        for u in utenti:
            if u in (".", ".."):
                continue
            cartella = f"{base}/{u}/{sub}"
            try:
                fs.open_dir(cartella)
                out.append((u, cartella))
            except OSError:
                pass
    return out


def parse_lnk(dati, utente, nome):
    f = pylnk.file()
    f.open_file_object(io.BytesIO(dati))
    try:
        return {
            "utente": utente,
            "lnk": nome,
            "destinazione": f.local_path or f.network_path,
            "dimensione": f.file_size,
            "drive_serial": f.drive_serial_number,
            "argomenti": f.command_line_arguments,
            "creato": iso(f.get_file_creation_time()),
            "modificato": iso(f.get_file_modification_time()),
            "accesso": iso(f.get_file_access_time()),
            "derivato": True,
        }
    finally:
        f.close()


def analizza(fs):
    """Parsa tutti i LNK recenti di tutti gli utenti. Punto di aggancio per l'orchestratore."""
    out = []
    for utente, cartella in cartelle_recent(fs):
        for e in fs.open_dir(cartella):
            nome = e.info.name.name.decode("utf-8", "replace")
            if not nome.lower().endswith(".lnk"):
                continue
            try:
                out.append(parse_lnk(comune.leggi(fs, f"{cartella}/{nome}"), utente, nome))
            except Exception as errore:
                out.append({"utente": utente, "lnk": nome, "errore": f"{type(errore).__name__}: {errore}"})
    print(f"  {len(out)} collegamenti LNK")
    return out


def main():
    ap = argparse.ArgumentParser(description="Estrae i collegamenti LNK (file aperti di recente) da un'immagine E01.")
    ap.add_argument("--immagine", default=IMMAGINE)
    a = ap.parse_args()

    print(f"Immagine: {a.immagine}")
    img, fs, offset = comune.apri_immagine(a.immagine)
    print(f"Collegamenti LNK — partizione offset {offset}")
    record = analizza(fs)
    img.close()

    os.makedirs(OUTPUT_DIR, exist_ok=True)
    out = os.path.join(OUTPUT_DIR, "collegamenti.jsonl")
    with open(out, "w", encoding="utf-8") as fout:
        for r in record:
            fout.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"\nScritti {len(record)} LNK in {out}")
    for r in record:
        if "destinazione" in r:
            print(f"  [{r['utente']}] {r['lnk']}  ->  {r['destinazione']}  ({r['dimensione']} byte)")


if __name__ == "__main__":
    main()
