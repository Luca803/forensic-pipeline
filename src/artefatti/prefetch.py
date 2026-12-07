#!/usr/bin/env python3
'''
Asse C - Parser del Prefetch di Windows (artefatto: PROVA DI ESECUZIONE dei programmi).

Windows crea un file `.pf` in `C:\\WINDOWS\\Prefetch` la prima volta che un eseguibile parte
e lo aggiorna ad ogni avvio. Da ciascun `.pf` si ricava: nome dell'eseguibile, **numero di
esecuzioni**, **ultime date di esecuzione** (1 su XP/2003 formato v17; fino a 8 da Windows 8),
e i file/DLL caricati all'avvio (utile per capire da dove è partito e cosa ha toccato).

Libreria: pyscca (libscca, LGPL). Output: output/prefetch.jsonl + riepilogo a video.
Uso:  poetry run python3 prefetch.py [--immagine <E01>]
'''
import os
import sys
import io
import json
import argparse

_here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _here)
sys.path.insert(0, os.path.join(_here, "..", "e01_readers"))
from helpers import open_e01
import comune
import tempi   # serializzazione timestamp centralizzata (precisione sub-secondo)
import pyscca

CURRENT_DIR = _here
TEST_DATA_DIR = os.path.normpath(os.path.join(CURRENT_DIR, "..", "..", "test_data"))
OUTPUT_DIR = os.path.join(CURRENT_DIR, "output")
IMMAGINE = os.path.join(TEST_DATA_DIR, "01_dischi", "nps-2008-jean.E01")

DIR_PREFETCH = ["/WINDOWS/Prefetch", "/Windows/Prefetch"]

trova_ntfs = comune.trova_ntfs


def trova_prefetch(fs):
    for c in DIR_PREFETCH:
        try:
            fs.open_dir(c)
            return c
        except OSError:
            continue
    return None


def iso(dt):
    return tempi.iso_utc(dt) if dt else None


def ultime_esecuzioni(f):
    """Lista delle ultime date di esecuzione (1 su XP, fino a 8 su Win8+)."""
    tempi = []
    for i in range(8):
        try:
            t = f.get_last_run_time(i)
        except Exception:
            break
        if t:
            tempi.append(iso(t))
    return tempi


def analizza_pf(dati, nome_pf):
    """Estrae i dati forensi da un file .pf già letto in memoria."""
    f = pyscca.file()
    f.open_file_object(io.BytesIO(dati))
    try:
        return {
            "prefetch": nome_pf,
            "eseguibile": f.executable_filename,
            "formato": f.format_version,
            "esecuzioni": f.run_count,
            "ultime_esecuzioni": ultime_esecuzioni(f),
            "n_file_caricati": f.number_of_filenames,
            "hash": f"{f.prefetch_hash:08x}" if f.prefetch_hash is not None else None,
            "derivato": True,            # interpretazione di un artefatto: lead, non prova
        }
    finally:
        f.close()


def analizza(fs):
    """Trova i file Prefetch e restituisce un record per programma (prova di esecuzione).
    Punto di aggancio per l'orchestratore: riceve il file system GIÀ aperto."""
    cartella = trova_prefetch(fs)
    if not cartella:
        print("  Cartella Prefetch non trovata (prefetch disabilitato?).")
        return []
    print(f"Prefetch in {cartella}")
    nomi = sorted({e.info.name.name.decode("utf-8", "replace") for e in fs.open_dir(cartella)
                   if e.info.name.name.decode("utf-8", "replace").lower().endswith(".pf")})
    record = []
    for nome in nomi:
        try:
            record.append(analizza_pf(comune.leggi(fs, f"{cartella}/{nome}"), nome))
        except Exception as errore:
            comune._log.warning("errore prefetch %s/%s: %s", cartella, nome, errore)
            record.append({"prefetch": nome, "errore": f"{type(errore).__name__}: {errore}"})
    return record


def main():
    ap = argparse.ArgumentParser(description="Estrae il Prefetch (prova di esecuzione) da un'immagine E01.")
    ap.add_argument("--immagine", default=IMMAGINE)
    a = ap.parse_args()

    print(f"Immagine: {a.immagine}")
    img = open_e01(a.immagine)
    fs, offset = trova_ntfs(img)
    print(f"Prefetch — partizione offset {offset}")
    record = analizza(fs)
    img.close()

    os.makedirs(OUTPUT_DIR, exist_ok=True)
    percorso_out = os.path.join(OUTPUT_DIR, "prefetch.jsonl")
    with open(percorso_out, "w", encoding="utf-8") as fout:
        for r in record:
            fout.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"\nScritti {len(record)} programmi in {percorso_out}")

    validi = [r for r in record if "eseguibile" in r]
    # timeline: ordina per ultima esecuzione nota
    con_data = [r for r in validi if r["ultime_esecuzioni"]]
    con_data.sort(key=lambda r: r["ultime_esecuzioni"][0])
    per_esecuzioni = sorted(validi, key=lambda r: r["esecuzioni"], reverse=True)

    print(f"Programmi con prova di esecuzione: {len(validi)}  (errori: {len(record) - len(validi)})")
    if con_data:
        print(f"Intervallo esecuzioni: {con_data[0]['ultime_esecuzioni'][0]}  ->  {con_data[-1]['ultime_esecuzioni'][0]}")
        print("Ultimi programmi eseguiti:")
        for r in con_data[-10:]:
            print(f"  {r['ultime_esecuzioni'][0]}  {r['eseguibile']}  (x{r['esecuzioni']})")
    print("Più eseguiti:")
    for r in per_esecuzioni[:8]:
        print(f"  x{r['esecuzioni']:<4} {r['eseguibile']}")


if __name__ == "__main__":
    main()
