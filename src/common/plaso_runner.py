'''
Esecuzione di Plaso (log2timeline + psort) come PROCESSO ESTERNO e lettura della super-timeline.

Plaso NON sta nella nostra .venv (eviterebbe conflitti di versione con dfVFS/pytsk3 ed è coerente
con le regole di licenza del progetto): lo si raggiunge dai binari locali oppure dall'immagine
Docker `log2timeline/plaso`. Questo modulo è usato dall'app (estrattore "plaso") e usa solo stdlib.

Flusso: `genera_timeline` lancia log2timeline (immagine -> .plaso) e psort (-> JSONL json_line);
`eventi` legge quel JSONL in streaming e normalizza ogni evento.
'''
import datetime
import json
import os
import re
import shutil
import subprocess
import sys

_COMMON_DIR = os.path.dirname(os.path.abspath(__file__))
if _COMMON_DIR not in sys.path:
    sys.path.insert(0, _COMMON_DIR)
from forense_io import log_forense
import tempi   # serializzazione timestamp centralizzata (precisione sub-secondo)
from process_control import active_process_registry, run_tracked_subprocess

_log = log_forense("plaso_runner")
_PARSERS_RE = re.compile(r"^[A-Za-z0-9_,!/-]+$")


def _docker_ha_immagine(docker, image):
    """Vero se l'immagine Docker indicata è già scaricata in locale."""
    try:
        return subprocess.run([docker, "image", "inspect", image],
                              capture_output=True, timeout=15).returncode == 0
    except Exception as e:
        _log.debug("controllo immagine docker Plaso fallito: %s", e)
        return False


def disponibilita():
    """Come è raggiungibile Plaso, senza eseguirlo:
      - ("locale", (log2timeline, psort))  se i binari sono nel PATH (o in PLASO_LOG2TIMELINE/PLASO_PSORT);
      - ("docker", immagine)               se c'è Docker con l'immagine (PLASO_DOCKER_IMAGE per cambiarla);
      - None                               se Plaso non è disponibile."""
    l2t = os.environ.get("PLASO_LOG2TIMELINE") or shutil.which("log2timeline.py") or shutil.which("log2timeline")
    psort = os.environ.get("PLASO_PSORT") or shutil.which("psort.py") or shutil.which("psort")
    if l2t and psort:
        return ("locale", (l2t, psort))
    docker = shutil.which("docker")
    image = os.environ.get("PLASO_DOCKER_IMAGE", "log2timeline/plaso")
    if docker and _docker_ha_immagine(docker, image):
        return ("docker", image)
    return None


def genera_timeline(immagine, out_dir, parsers=None, timeout=14400):
    """Esegue log2timeline + psort su `immagine`, scrivendo in `out_dir`. Ritorna il percorso del
    JSONL (json_line di psort) o None se Plaso non è raggiungibile o il run non produce output.
    `parsers` (opz.) limita i parser di log2timeline (es. 'winevtx,winreg,prefetch,lnk')."""
    if parsers is not None and not _PARSERS_RE.fullmatch(str(parsers)):
        raise ValueError(f"lista parser Plaso non valida: {parsers!r}")
    disp = disponibilita()
    if disp is None:
        return None

    immagine = os.path.realpath(immagine)
    os.makedirs(out_dir, exist_ok=True)
    storage = os.path.join(out_dir, "timeline.plaso")
    timeline = os.path.join(out_dir, "timeline.jsonl")
    for p in (storage, timeline):
        if os.path.exists(p):
            os.unlink(p)            # log2timeline/psort si rifiutano di sovrascrivere
    filtro = (["--parsers", parsers] if parsers else [])
    modo, info = disp
    if modo == "locale":
        l2t, psort = info
        cmd_l2t = [l2t, "--status_view", "none"] + filtro + ["--storage_file", storage, "--", immagine]
        cmd_psort = [psort, "-o", "json_line", "-w", timeline, "--", storage]
    else:                           # docker: monta la cartella dell'immagine su /input (ro), out su /output
        image = info
        img_dir = os.path.dirname(immagine)
        out_real = os.path.realpath(out_dir)
        base = os.path.basename(immagine)
        user_flag = (["--user", f"{os.getuid()}:{os.getgid()}"] if hasattr(os, "getuid") else [])
        pre = ["docker", "run", "--rm"] + user_flag + [
            "-v", f"{img_dir}:/input:ro", "-v", f"{out_real}:/output", image
        ]
        cmd_l2t = pre + ["log2timeline.py", "--status_view", "none"] + filtro + \
            ["--storage_file", "/output/timeline.plaso", "--", f"/input/{base}"]
        cmd_psort = pre + ["psort.py", "-o", "json_line", "-w", "/output/timeline.jsonl",
                           "--", "/output/timeline.plaso"]

    reg = active_process_registry.get()
    run_fn = run_tracked_subprocess if reg is not None else subprocess.run

    res_l2t = run_fn(cmd_l2t, check=False, capture_output=True, text=True, timeout=timeout)
    if res_l2t.returncode != 0:
        _log.warning("log2timeline fallito (code=%s): %s", res_l2t.returncode, (res_l2t.stderr or "").strip())
        return None
    res_psort = run_fn(cmd_psort, check=False, capture_output=True, text=True, timeout=timeout)
    if res_psort.returncode != 0:
        _log.warning("psort fallito (code=%s): %s", res_psort.returncode, (res_psort.stderr or "").strip())
        return None
    return timeline if os.path.exists(timeline) else None


def _iso_da_micros(ts):
    """Timestamp Plaso (microsecondi da epoch) -> ISO-8601 UTC; None se mancante/0/fuori scala."""
    try:
        ts = int(ts)
    except (TypeError, ValueError):
        return None
    if ts <= 0:
        return None
    try:
        return tempi.da_unix(ts / 1_000_000)
    except (OverflowError, OSError, ValueError):
        return None


def eventi(percorso_jsonl):
    """Itera gli eventi della super-timeline dal JSONL di psort (json_line), normalizzati:
    {artefatto, data (ISO), descrizione, tipo_tempo, parser, origine, data_type}. Streaming:
    non carica tutto il file (le timeline possono essere enormi). Righe non-JSON saltate."""
    scartate = 0
    with open(percorso_jsonl, encoding="utf-8") as f:
        for riga in f:
            riga = riga.strip()
            if not riga:
                continue
            try:
                e = json.loads(riga)
            except ValueError:
                scartate += 1
                continue
            if e.get("__container_type__") not in (None, "event"):
                continue
            data = e.get("datetime") if isinstance(e.get("datetime"), str) else None
            if not data:
                data = _iso_da_micros(e.get("timestamp"))
            yield {"artefatto": "evento_plaso", "data": data,
                   "descrizione": e.get("message"), "tipo_tempo": e.get("timestamp_desc"),
                   "parser": e.get("parser") or e.get("data_type"),
                   "origine": e.get("display_name"), "data_type": e.get("data_type")}
    if scartate:
        _log.warning("plaso_runner: %d righe JSONL non valide saltate in %s", scartate, percorso_jsonl)
