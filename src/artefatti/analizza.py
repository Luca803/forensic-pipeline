#!/usr/bin/env python3
'''
Asse C - Orchestratore dell'analisi di un'immagine: SCEGLI il motore.

Due modi (sarà la "leva" dell'interfaccia grafica):
  - granulare  : esegue solo gli artefatti SCELTI, aprendo l'immagine UNA volta sola e
                 componendo i parser (ognuno espone `analizza(fs)`). Output mirato e
                 aggregato in output/analisi.json. È il default.
  - plaso      : una sola SUPER-TIMELINE di tutto, con Plaso/log2timeline (tappa C5).

Esempi:
    poetry run python3 analizza.py                                  # granulare, tutti gli artefatti
    poetry run python3 analizza.py --artefatti registro prefetch    # solo quelli scelti
    poetry run python3 analizza.py --motore plaso                   # super-timeline completa
'''
import argparse
import importlib
import json
import os
import re
import sys

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
TEST_DATA_DIR = os.path.normpath(os.path.join(CURRENT_DIR, "..", "..", "test_data"))
OUTPUT_DIR = os.path.join(CURRENT_DIR, "output")
IMMAGINE = os.path.join(TEST_DATA_DIR, "01_dischi", "nps-2008-jean.E01")

sys.path.insert(0, CURRENT_DIR)
import comune

_MODULI_PARSER = (
    "eventi_log",    # Event Log di Windows
    "registro",      # Registro (OS, utenti, USB, programmi)
    "prefetch",      # Prefetch (prova di esecuzione)
    "collegamenti",  # LNK (file aperti di recente)
    "browser",       # Firefox / Chromium (cronologia, download)
    "cestino",       # Cestino (INFO2 / $Recycle.Bin)
    "amcache",       # AmCache (programmi presenti/eseguiti, Win8+)
    "srum",          # SRUM (uso rete per app/utente, Win8+)
    "jumplist",      # JumpList (documenti recenti per app, Win7+)
    "shellbags",     # ShellBags (cartelle esplorate, anche esterne/cancellate)
)
_CACHE_PARSER = {}
_PARSERS_RE = re.compile(r"^[A-Za-z0-9_.,!-]+$")


def ottieni_analizzatore(nome):
    """Caricamento lazy e fault-tolerant dei parser degli artefatti."""
    if nome not in _MODULI_PARSER:
        raise KeyError(f"Analizzatore sconosciuto: {nome}")
    if nome not in _CACHE_PARSER:
        mod = importlib.import_module(nome)
        _CACHE_PARSER[nome] = mod.analizza
    return _CACHE_PARSER[nome]


def _crea_wrapper_lazy(nome):
    def _analizza(fs):
        return ottieni_analizzatore(nome)(fs)
    _analizza.__name__ = f"analizza_{nome}"
    return _analizza


# nome -> funzione lazy analizza(fs). Aggiungere un modulo a _MODULI_PARSER lo rende selezionabile.
ANALIZZATORI = {nome: _crea_wrapper_lazy(nome) for nome in _MODULI_PARSER}


def _panoramica_parte(artefatti):
    """Stampa, per una partizione, quante voci ha prodotto ogni parser."""
    for nome, dati in artefatti.items():
        if isinstance(dati, list):
            print(f"  {nome}: {len(dati)} voci")
        elif isinstance(dati, dict) and "errore" not in dati:
            print(f"  {nome}: {', '.join(k for k in dati)}")
        else:
            print(f"  {nome}: {dati}")


def esegui_granulare(immagine, scelti):
    """Apre l'immagine UNA volta e compone i parser scelti su OGNI partizione leggibile
    (non solo quella di sistema: un disco multi-volume può avere artefatti su D:, su un
    secondo Windows, su un disco esterno acquisito insieme). Output: una sezione per partizione."""
    img, parti = comune.apri_tutte(immagine)
    try:
        if not parti:
            print("Nessuna partizione con file system leggibile.")
            return

        print(f"{len(parti)} partizione/i con file system:")
        for p in parti:
            marca = "SISTEMA" if p["sistema"] else "dati"
            gb = f"{p['dimensione'] / 1e9:.1f} GB" if p["dimensione"] else "?"
            print(f"  offset {p['offset']:>12}  [{marca:7}] {gb:>9}  {p['descr']}")

        partizioni_out = []
        for p in parti:
            marca = "SISTEMA" if p["sistema"] else "dati"
            print(f"\n######## Partizione offset {p['offset']} [{marca}] {p['descr']} ########")
            artefatti = {}
            for nome in scelti:
                print(f"\n--- {nome} ---")
                try:
                    artefatti[nome] = ottieni_analizzatore(nome)(p["fs"])
                except Exception as e:
                    comune._log.warning("errore parser %s su partizione %s: %s", nome, p["offset"], e)
                    print(f"  ERRORE {type(e).__name__}: {e}")
                    artefatti[nome] = {"errore": str(e)}
            partizioni_out.append({"offset": p["offset"], "dimensione": p["dimensione"],
                                   "sistema": p["sistema"], "descr": p["descr"],
                                   "artefatti": artefatti})
    finally:
        img.close()

    os.makedirs(OUTPUT_DIR, exist_ok=True)
    out = os.path.join(OUTPUT_DIR, "analisi.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump({"immagine": os.path.basename(immagine), "partizioni": partizioni_out},
                  f, ensure_ascii=False, indent=2, default=str)

    print("\n==================== PANORAMICA ====================")
    for p in partizioni_out:
        marca = "SISTEMA" if p["sistema"] else "dati"
        print(f"\n[offset {p['offset']} · {marca} · {p['descr']}]")
        _panoramica_parte(p["artefatti"])
    print(f"\nAnalisi completa in {out}")


def _docker_ha_immagine(docker, image):
    """Vero se l'immagine Docker indicata è già scaricata in locale."""
    import subprocess
    try:
        return subprocess.run([docker, "image", "inspect", image], capture_output=True).returncode == 0
    except Exception:
        return False


def esegui_plaso(immagine, parsers=None):
    """Super-timeline con Plaso, come PROCESSO ESTERNO (non in questa .venv: eviterebbe conflitti
    di versione con dfVFS/pytsk3 ed è coerente con le regole di licenza).
    Flusso: log2timeline (scansiona l'immagine -> .plaso) -> psort (esporta la timeline JSON).

    Trova Plaso in due modi, in quest'ordine:
      1. binari locali log2timeline.py / psort.py (PLASO_LOG2TIMELINE / PLASO_PSORT, o nel PATH);
      2. immagine Docker `log2timeline/plaso` (PLASO_DOCKER_IMAGE per cambiarla): la cartella
         dell'immagine è montata su /input (sola lettura), output/ su /output. Si risolve il
         symlink dell'immagine (i campioni grandi stanno sull'SSD), così Docker vede il percorso reale.
    `parsers` (opz.) limita i parser di log2timeline (es. "winevtx,winreg,prefetch,lnk,chrome,recycle_bin"):
    utile per i test e per tarare il run finale."""
    import shutil
    import subprocess

    os.makedirs(OUTPUT_DIR, exist_ok=True)
    storage = os.path.join(OUTPUT_DIR, "timeline.plaso")
    timeline = os.path.join(OUTPUT_DIR, "timeline.jsonl")
    if os.path.exists(storage):
        os.unlink(storage)                 # log2timeline non sovrascrive uno storage esistente
    if os.path.exists(timeline):
        os.unlink(timeline)                # psort si rifiuta di sovrascrivere il file di output

    if parsers and not _PARSERS_RE.match(parsers):
        raise ValueError(f"filtro parsers Plaso non valido: {parsers!r}")

    l2t = os.environ.get("PLASO_LOG2TIMELINE") or shutil.which("log2timeline.py") or shutil.which("log2timeline")
    psort = os.environ.get("PLASO_PSORT") or shutil.which("psort.py") or shutil.which("psort")
    docker = shutil.which("docker")
    image = os.environ.get("PLASO_DOCKER_IMAGE", "log2timeline/plaso")
    filtro = (["--parsers", parsers] if parsers else [])
    img_real = os.path.realpath(immagine)

    if l2t and psort:                                       # 1) binari locali
        cmd_l2t = [l2t, "--status_view", "none"] + filtro + ["--storage_file", storage, "--", img_real]
        cmd_psort = [psort, "-o", "json_line", "-w", timeline, "--", storage]
        dove = "binari locali"
    elif docker and _docker_ha_immagine(docker, image):     # 2) Docker
        img_dir = os.path.dirname(img_real)
        out_dir = os.path.realpath(OUTPUT_DIR)
        base = os.path.basename(img_real)
        user_flag = ["--user", f"{os.getuid()}:{os.getgid()}"] if hasattr(os, "getuid") else []
        pre = [docker, "run", "--rm"] + user_flag + [
            "-v", f"{img_dir}:/input:ro", "-v", f"{out_dir}:/output", image
        ]
        cmd_l2t = pre + ["log2timeline.py", "--status_view", "none"] + filtro + \
            ["--storage_file", f"/output/{os.path.basename(storage)}", "--", f"/input/{base}"]
        cmd_psort = pre + ["psort.py", "-o", "json_line", "-w",
                           f"/output/{os.path.basename(timeline)}", "--", f"/output/{os.path.basename(storage)}"]
        dove = f"Docker ({image})"
    else:
        print("Plaso non trovato. Installalo SEPARATAMENTE (per non toccare la nostra .venv):")
        print("  - Docker (consigliato):  docker pull log2timeline/plaso   (poi questo motore lo usa da solo)")
        print("  - oppure isolato:        pipx install plaso   +   PLASO_LOG2TIMELINE / PLASO_PSORT")
        return

    print(f"Plaso via {dove}" + (f"  |  parser: {parsers}" if parsers else "  |  tutti i parser"))
    print(f"1) log2timeline: scansiono {img_real} -> {storage}  (può richiedere minuti/ore)")
    r1 = subprocess.run(cmd_l2t, capture_output=True, text=True, timeout=14400)
    if r1.returncode != 0:
        comune._log.warning("log2timeline exit %d: %s", r1.returncode, (r1.stderr or "")[-400:])
    print(f"2) psort: esporto la super-timeline -> {timeline}")
    r2 = subprocess.run(cmd_psort, capture_output=True, text=True, timeout=7200)
    if r2.returncode != 0:
        comune._log.warning("psort exit %d: %s", r2.returncode, (r2.stderr or "")[-400:])
    print(f"Fatto. Super-timeline in {timeline} (filtrabile per data, parser, parola chiave).")


def main():
    ap = argparse.ArgumentParser(description="Analizza un'immagine: artefatti granulari scelti, oppure tutto con Plaso.")
    ap.add_argument("--immagine", default=IMMAGINE)
    ap.add_argument("--motore", choices=["granulare", "plaso"], default="granulare",
                    help="granulare = artefatti scelti (default); plaso = super-timeline completa")
    ap.add_argument("--artefatti", nargs="*", default=None,
                    help=f"quali artefatti in granulare (default: tutti). Disponibili: {', '.join(ANALIZZATORI)}")
    ap.add_argument("--parsers", default=None,
                    help="(motore plaso) limita i parser di log2timeline, es. 'winevtx,winreg,prefetch,lnk,chrome,recycle_bin'")
    a = ap.parse_args()

    print(f"Immagine: {a.immagine}  |  motore: {a.motore}")

    if a.motore == "plaso":
        esegui_plaso(a.immagine, a.parsers)
        return

    scelti = a.artefatti if a.artefatti else list(ANALIZZATORI)
    ignoti = [n for n in scelti if n not in ANALIZZATORI]
    if ignoti:
        sys.exit(f"Artefatti sconosciuti: {ignoti}. Disponibili: {', '.join(ANALIZZATORI)}")
    esegui_granulare(a.immagine, scelti)


if __name__ == "__main__":
    main()
