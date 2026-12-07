'''
`_percorsi.aggiungi_src()` deve rendere importabili "per nome" TUTTI i lettori riusati dagli
estrattori. Se una cartella manca dall'elenco, l'estrattore relativo esplode a runtime con
ModuleNotFoundError (regressione reale: `media_readers`, da cui l'estrattore `media` importa
`interpreta_media`).
'''
import importlib.util

from app.motore import _percorsi


def test_aggiungi_src_rende_importabili_i_lettori():
    _percorsi.aggiungi_src()
    # un modulo rappresentativo per ogni cartella di lettori che gli estrattori importano per nome
    for modulo in ("albero", "sorgente_byte", "parsing_app", "pst_reader", "interpreta_media"):
        assert importlib.util.find_spec(modulo) is not None, \
            f"{modulo} non importabile: manca la sua cartella da _percorsi._SOTTO"
