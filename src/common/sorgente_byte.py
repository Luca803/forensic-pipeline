'''
A11 inc.3 - "Sorgente dei byte": un unico modo per leggere i byte di una voce,
qualunque sia l'evidenza. Ogni voce-file porta un localizzatore SERIALIZZABILE:

    voce["sorgente"] = {"tipo": "<kind>", ...indirizzo...}

e un "contesto" (ctx) tiene gli handle aperti di quell'evidenza (zip/tar/fs/backup).
Il consumatore (estrazione testo/media) fa solo:  dati = leggi_byte(voce, ctx)
senza sapere se dietro c'è un E01, uno zip o un backup cifrato.

Distinzione chiave:
  - l'INDIRIZZO dei byte (inode, nome-membro, fileID...) è durevole -> va nel JSONL;
  - la CONNESSIONE aperta (fs, zip, backup) è il ctx, ricostruito a runtime.

Gli apritori "leggeri" (zip, tar, file) sono registrati qui (solo stdlib). Quelli che
richiedono librerie pesanti (E01 via pyewf/pytsk3, dfVFS) li registra il modulo che le
possiede, con registra_lettore(...), così questo file non dipende da quelle librerie.
'''
import inspect
import os
import sys

_COMMON_DIR = os.path.dirname(os.path.abspath(__file__))
if _COMMON_DIR not in sys.path:
    sys.path.insert(0, _COMMON_DIR)
from forense_io import FileSizeLimitError, get_max_file_bytes, read_bounded

_LETTORI = {}          # tipo -> funzione(sorgente, ctx, n, [max_bytes]) -> bytes


def registra_lettore(tipo, funzione):
    """Registra l'apritore per un tipo di sorgente (lo chiamano i moduli con librerie pesanti)."""
    _LETTORI[tipo] = funzione


def tipi_registrati():
    return sorted(_LETTORI)


def _accetta_max_bytes(fn):
    try:
        params = inspect.signature(fn).parameters
        return "max_bytes" in params or any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
    except (TypeError, ValueError):
        return False


def leggi_byte(voce, ctx, n=None, max_bytes=None):
    """Byte del file descritto da voce['sorgente'] (tutti entro `max_bytes`, o i primi `n`)."""
    s = voce.get("sorgente")
    if not s or "tipo" not in s:
        raise ValueError(f"voce senza 'sorgente' valida: {voce.get('percorso')!r}")
    lettore = _LETTORI.get(s["tipo"])
    if lettore is None:
        raise ValueError(f"nessun apritore registrato per sorgente '{s['tipo']}' "
                         f"(registrati: {tipi_registrati()})")
    limit = get_max_file_bytes() if (n is None and max_bytes is None) else max_bytes
    if _accetta_max_bytes(lettore):
        return lettore(s, ctx, n, max_bytes=limit)
    dati = lettore(s, ctx, n)
    if n is None and limit and limit > 0 and dati is not None and len(dati) > limit:
        raise FileSizeLimitError(f"dimensione superiore al limite di {limit} byte")
    return dati


# ---------- apritori leggeri (stdlib): registrati subito ----------
def _leggi_zip(s, ctx, n, max_bytes=None):
    limit = get_max_file_bytes() if (n is None and max_bytes is None) else max_bytes
    if n is None and limit and limit > 0:
        try:
            info = ctx["zip"].getinfo(s["membro"])
            if info.file_size > limit:
                raise FileSizeLimitError(
                    f"membro zip {s['membro']!r} dichiara {info.file_size} byte (> {limit})"
                )
        except KeyError:
            pass
    with ctx["zip"].open(s["membro"]) as f:
        return f.read(n) if n is not None else read_bounded(f, limit)


def _leggi_tar(s, ctx, n, max_bytes=None):
    limit = get_max_file_bytes() if (n is None and max_bytes is None) else max_bytes
    f = ctx["tar"].extractfile(s["membro"])
    if not f:
        return b""
    try:
        return f.read(n) if n is not None else read_bounded(f, limit)
    finally:
        f.close()


def _leggi_file(s, ctx, n, max_bytes=None):
    limit = get_max_file_bytes() if (n is None and max_bytes is None) else max_bytes
    with open(s["path"], "rb") as f:
        return f.read(n) if n is not None else read_bounded(f, limit)


registra_lettore("zip", _leggi_zip)
registra_lettore("tar", _leggi_tar)
registra_lettore("file", _leggi_file)
