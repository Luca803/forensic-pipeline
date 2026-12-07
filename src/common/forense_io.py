"""
Utility condivise di I/O forense, sicurezza e logging strutturato (solo stdlib, import-safe).

- ``open_sqlite_readonly``: apre SQLite in sola lettura stretta (``mode=ro&immutable=1``)
  dopo aver verificato l'esistenza del file, evitando replay di WAL o creazione di file-spia.
- ``read_bounded``: legge stream con limite massimo di byte (anti-OOM / zip bomb).
- ``SecureTempDir`` / ``safe_tempdir``: directory temporanee ``0700`` con pulizia ``atexit``.
- ``ev_dir_hash``: identificatore breve e sicuro (SHA-256[:16]) per sottocartelle del caso.
- ``log_forense`` / ``attacca_log_caso``: logging strutturato UTC per il caso (``case_audit.log``).
"""
import atexit
import contextlib
import hashlib
import logging
import os
import shutil
import sqlite3
import tempfile
import time
import urllib.parse

_DEFAULT_MAX_FILE_BYTES = 256 * 1024 * 1024
MAX_FILE_BYTES = int(os.environ.get("APP_MAX_FILE_BYTES", _DEFAULT_MAX_FILE_BYTES))


class FileSizeLimitError(ValueError):
    """Dimensione del file o dello stream superiore al limite configurato."""


def get_max_file_bytes() -> int:
    """Restituisce il limite massimo di byte per file (rispetta ``APP_MAX_FILE_BYTES`` a runtime)."""
    env = os.environ.get("APP_MAX_FILE_BYTES")
    if env is not None:
        return int(env)
    return int(MAX_FILE_BYTES)


def open_sqlite_readonly(path: str) -> sqlite3.Connection:
    """Apre un database SQLite in sola lettura e modalita' immutable.

    Verifica prima che ``path`` sia un file esistente (altrimenti ``sqlite3.connect`` potrebbe
    tentare operazioni su percorsi inesistenti) ed esegue percent-encoding dell'URI per tollerare
    caratteri speciali come ``?``, ``#`` o spazi senza alterare i supporti di evidenza.
    """
    if not path or not os.path.isfile(path):
        raise FileNotFoundError(f"database SQLite non trovato: {path!r}")
    abs_path = os.path.abspath(path)
    encoded = urllib.parse.quote(abs_path, safe="/")
    uri = f"file:{encoded}?mode=ro&immutable=1"
    return sqlite3.connect(uri, uri=True)


def read_bounded(stream, max_bytes=None, chunk_size: int = 65536) -> bytes:
    """Legge ``stream`` a blocchi fino a ``max_bytes`` byte.

    Se ``max_bytes`` e' ``None``, usa ``get_max_file_bytes()``. Se e' ``<= 0`` esplicito, legge
    senza limite. Solleva ``FileSizeLimitError`` non appena i byte letti superano la soglia.
    """
    limit = get_max_file_bytes() if max_bytes is None else int(max_bytes)
    chunks = []
    if limit <= 0:
        while True:
            blk = stream.read(chunk_size)
            if not blk:
                break
            chunks.append(blk)
        return b"".join(chunks)

    total = 0
    while True:
        want = min(chunk_size, (limit - total) + 1)
        blk = stream.read(want)
        if not blk:
            break
        total += len(blk)
        if total > limit:
            raise FileSizeLimitError(f"dimensione superiore al limite di {limit} byte")
        chunks.append(blk)
    return b"".join(chunks)


class SecureTempDir:
    """Directory temporanea isolata con permessi ``0700`` e cleanup deterministico + ``atexit``."""

    def __init__(self, prefix: str = "tir_tes_"):
        self.path = tempfile.mkdtemp(prefix=prefix)
        os.chmod(self.path, 0o700)
        self._closed = False
        atexit.register(self.cleanup)

    def cleanup(self) -> None:
        if not self._closed:
            self._closed = True
            try:
                atexit.unregister(self.cleanup)
            except Exception:
                pass
            shutil.rmtree(self.path, ignore_errors=True)

    def __enter__(self) -> str:
        return self.path

    def __exit__(self, exc_type, exc, tb) -> None:
        self.cleanup()


def safe_tempdir(prefix: str = "tir_tes_") -> SecureTempDir:
    """Factory per ``SecureTempDir`` utilizzabile con ``with`` o tramite ``.cleanup()``."""
    return SecureTempDir(prefix=prefix)


def ev_dir_hash(ev_id: str) -> str:
    """Prefisso breve e sicuro (16 hex SHA-256) per sottocartelle per-evidenza nel caso."""
    return hashlib.sha256(str(ev_id).encode("utf-8")).hexdigest()[:16]


class _UtcFormatter(logging.Formatter):
    converter = time.gmtime


_BASE_LOGGER_NAME = "tir_tes"


def _ensure_base_logger() -> logging.Logger:
    base = logging.getLogger(_BASE_LOGGER_NAME)
    if not base.handlers:
        base.addHandler(logging.NullHandler())
        base.setLevel(logging.INFO)
        base.propagate = False
    return base


def log_forense(name: str) -> logging.Logger:
    """Restituisce un logger strutturato sotto la gerarchia ``tir_tes.<name>``."""
    _ensure_base_logger()
    clean = str(name or "core").removeprefix(f"{_BASE_LOGGER_NAME}.")
    return logging.getLogger(f"{_BASE_LOGGER_NAME}.{clean}")


@contextlib.contextmanager
def attacca_log_caso(caso_dir: str):
    """Collega temporaneamente un ``FileHandler`` a ``<caso_dir>/case_audit.log``."""
    base = _ensure_base_logger()
    if not caso_dir:
        yield
        return
    os.makedirs(caso_dir, exist_ok=True)
    log_path = os.path.join(caso_dir, "case_audit.log")
    handler = logging.FileHandler(log_path, encoding="utf-8")
    handler.setLevel(logging.INFO)
    handler.setFormatter(
        _UtcFormatter("%(asctime)sZ | %(levelname)s | %(name)s | %(message)s", "%Y-%m-%dT%H:%M:%S")
    )
    base.addHandler(handler)
    try:
        yield log_path
    finally:
        base.removeHandler(handler)
        try:
            handler.close()
        except Exception:
            pass
