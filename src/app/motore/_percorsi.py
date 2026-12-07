'''
I lettori in src/ usano import "per nome modulo" (es. `from albero import ...`,
`from helpers import ...`) dopo aver inserito la loro cartella in sys.path. Il motore
li riusa come libreria, quindi normalizza qui sys.path una volta sola, aggiungendo le
cartelle dei moduli. Gli adattatori chiamano `aggiungi_src()` prima di importare un lettore.
'''
import os
import sys

_SRC = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
_SOTTO = ["common", "e01_readers", "mobile_readers", "media_readers", "email_readers",
          "disk_readers", "artefatti"]


def aggiungi_src():
    """Inserisce in sys.path le cartelle dei lettori (idempotente)."""
    for d in _SOTTO:
        p = os.path.join(_SRC, d)
        if p not in sys.path:
            sys.path.insert(0, p)
