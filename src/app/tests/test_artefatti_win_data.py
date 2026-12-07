"""Item 5: gli artefatti Windows (estrattore `artefatti_win`) devono avere un
`Record.data` (timestamp rappresentativo) per comparire in timeline / filtri per data.
Ogni parser usa chiavi-data diverse: `_data_record()` le mappa a una data ISO, con
priorita' sulle chiavi note + fallback al primo valore che sembra un timestamp ISO.
"""
from app.motore import _percorsi
_percorsi.aggiungi_src()
from app.motore.estrattori.artefatti_win import _data_record  # noqa: E402


def test_usa_chiave_data_nota():
    rec = {"artefatto": "prefetch", "ultima_esecuzione": "2023-11-14T22:13:20Z"}
    assert _data_record(rec) == "2023-11-14T22:13:20Z"


def test_preserva_frazione():
    assert _data_record({"cancellato": "2023-11-14T22:13:20.500000Z"}) == "2023-11-14T22:13:20.500000Z"


def test_priorita_tra_piu_date():
    rec = {"modificato": "2020-01-01T00:00:00Z", "iniziato": "2023-11-14T22:13:20Z"}
    assert _data_record(rec) == "2023-11-14T22:13:20Z"   # "iniziato" ha priorita' su "modificato"


def test_fallback_a_qualsiasi_iso():
    assert _data_record({"quando_mai": "2023-11-14T22:13:20Z"}) == "2023-11-14T22:13:20Z"


def test_nessuna_data():
    assert _data_record({"nome": "foo", "dimensione": 123}) is None


def test_ignora_valori_non_iso():
    assert _data_record({"sid": "S-1-5-21", "titolo": "non una data"}) is None


def test_non_dict_o_vuoto():
    assert _data_record(None) is None
    assert _data_record("x") is None
    assert _data_record({}) is None
