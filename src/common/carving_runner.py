'''
Carving L3 come PROCESSO ESTERNO: estrae lo spazio non allocato con TSK `blkls` e lo carva per
firma con `foremost`. NESSUN codice GPL integrato — foremost/blkls si invocano solo via subprocess;
questo modulo usa solo stdlib. È il "runner" (come `plaso_runner`) usato dall'estrattore `carving`.

Flusso: `estrai_non_allocato` (blkls -> flusso del solo non-allocato) -> `carva` (foremost -> file
recuperati), con un `tetto` al numero di file per non far crollare la UI. `disponibilita()` dice se
gli strumenti ci sono, senza eseguirli.
'''
import os
import re
import shutil
import subprocess
import sys
import time

_COMMON_DIR = os.path.dirname(os.path.abspath(__file__))
if _COMMON_DIR not in sys.path:
    sys.path.insert(0, _COMMON_DIR)
from forense_io import log_forense
from process_control import ProcessCancelledError, active_process_registry, run_tracked_subprocess

_log = log_forense("carving_runner")

# Tipi "con contenuto" da carvare: SOLO tipi che foremost 1.5.x conosce (un tipo ignoto fa rifiutare
# l'intero comando). Immagini (jpg/png/gif/bmp), pdf, Office legacy (doc/ole), archivi+Office moderno
# (zip → anche docx/xlsx/pptx), html. Il tetto di default limita il numero di file recuperati.
TIPI = "jpg,png,gif,bmp,pdf,doc,ole,zip,htm"
TETTO = 2000
MAX_UNALLOC_BYTES = int(os.environ.get("CARVING_MAX_UNALLOC_BYTES", 4 * 1024**3))

# Mappa estensione (come la nomina foremost) -> famiglia (per categoria/icona nella UI).
_FAMIGLIE = {
    "jpg": "immagine", "jpeg": "immagine", "png": "immagine", "gif": "immagine", "bmp": "immagine",
    "pdf": "documento", "doc": "documento", "ole": "documento",
    "zip": "archivio",
    "htm": "testo", "html": "testo",
}


def _famiglia(ext):
    return _FAMIGLIE.get((ext or "").lower(), "altro")


def _blkls():
    return os.environ.get("CARVING_BLKLS") or shutil.which("blkls")


def _foremost():
    return os.environ.get("CARVING_FOREMOST") or shutil.which("foremost")


def disponibilita():
    """Come è raggiungibile il carving, senza eseguirlo. Richiede SEMPRE `blkls` (TSK) per estrarre
    il non-allocato E foremost per carvare, entrambi come BINARI (nel PATH o in CARVING_BLKLS/
    CARVING_FOREMOST):
      - ("locale", foremost_path)  se blkls e foremost sono raggiungibili;
      - None                       se blkls o foremost mancano.
    Nota: il modello Docker del progetto è "app DENTRO il container" (dove foremost è un binario
    locale), quindi non esiste una modalità `docker run` lato host: per usare Docker si mette
    foremost nell'immagine del progetto e si lancia l'app lì."""
    if not _blkls():
        return None
    fm = _foremost()
    if fm:
        return ("locale", fm)
    return None


def estrai_non_allocato(immagine, offset_byte, dest, block_size=512, max_bytes=None, timeout=3600):
    """Scrive in `dest` il SOLO spazio non allocato della partizione a `offset_byte` dell'immagine,
    via `blkls -b <block_size> -o <settori> -- <immagine>`. Enforce quota disco `max_bytes` e
    `timeout`. Ritorna `dest` se prodotto e non vuoto, altrimenti None."""
    blkls = _blkls()
    if not blkls:
        return None
    bs = int(block_size or 512)
    if bs <= 0:
        raise ValueError(f"block_size non valido: {block_size!r}")
    settori = int(offset_byte) // bs
    quota = MAX_UNALLOC_BYTES if max_bytes is None else int(max_bytes)
    cmd = [blkls, "-b", str(bs), "-o", str(settori), "--", immagine]

    reg = active_process_registry.get()
    if reg is not None and reg.is_stopped:
        raise ProcessCancelledError("carving interrotto dallo stop prima di avviare blkls")

    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if reg is not None:
        reg.register(proc)
    scritto = 0
    troncato = False
    deadline = time.monotonic() + timeout if timeout else None
    try:
        with open(dest, "wb") as f:
            while True:
                if reg is not None and reg.is_stopped:
                    troncato = True
                    proc.terminate()
                    break
                if deadline is not None and time.monotonic() > deadline:
                    proc.terminate()
                    raise subprocess.TimeoutExpired(cmd, timeout)
                chunk = proc.stdout.read(65536)
                if not chunk:
                    break
                if quota > 0 and scritto + len(chunk) > quota:
                    f.write(chunk[:quota - scritto])
                    scritto = quota
                    troncato = True
                    _log.warning("spazio non allocato troncato alla quota di %d byte (%s)", quota, immagine)
                    proc.terminate()
                    break
                f.write(chunk)
                scritto += len(chunk)
        try:
            _, stderr_b = proc.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            _, stderr_b = proc.communicate()
    except Exception:
        try:
            proc.kill()
            proc.communicate()
        except Exception:
            pass
        raise
    finally:
        if reg is not None:
            reg.unregister(proc)

    if reg is not None and reg.is_stopped:
        raise ProcessCancelledError("blkls terminato dallo stop del job")

    if not troncato and proc.returncode != 0:
        err_txt = (stderr_b or b"").decode("utf-8", "replace").strip()
        _log.warning("blkls terminato con codice %s su %s: %s", proc.returncode, immagine, err_txt)
        return None
    return dest if os.path.exists(dest) and os.path.getsize(dest) > 0 else None


def _carva_iter(unalloc, out_dir, tipi, tetto, timeout):
    fm = _foremost()
    if not fm:
        return
    reg = active_process_registry.get()
    cmd = [fm, "-t", tipi, "-i", unalloc, "-o", out_dir]
    if reg is not None:
        res = run_tracked_subprocess(cmd, text=True, timeout=timeout)
    else:
        res = subprocess.run(cmd, check=False, capture_output=True, text=True, timeout=timeout)
    if res.returncode != 0:
        _log.warning("foremost terminato con codice %s: %s", res.returncode,
                     (getattr(res, "stderr", "") or "").strip())
    if not os.path.isdir(out_dir):
        return
    n = 0
    for radice, _dirs, files in os.walk(out_dir):
        for nome in sorted(files):
            if nome == "audit.txt":
                continue
            if n >= tetto:
                return
            p = os.path.join(radice, nome)
            ext = nome.rsplit(".", 1)[-1].lower() if "." in nome else ""
            n += 1
            yield {"tipo": _famiglia(ext), "estensione": ext,
                   "percorso": p, "dimensione": os.path.getsize(p)}


def carva(unalloc, out_dir, tipi, tetto=TETTO, timeout=3600):
    """Carva per firma `unalloc` con foremost (`-t tipi -i unalloc -o out_dir`, out_dir NUOVA) e poi
    GENERA un descrittore per ogni file recuperato camminando `out_dir`:
    {tipo (famiglia), estensione, percorso, dimensione}. Esclude `audit.txt`; si ferma a `tetto`.
    Streaming (non carica tutto in RAM)."""
    if not isinstance(tipi, str) or not re.fullmatch(r"[a-z0-9,]+", tipi):
        raise ValueError(f"lista tipi foremost non valida: {tipi!r}")
    return _carva_iter(unalloc, out_dir, tipi, tetto, timeout)
