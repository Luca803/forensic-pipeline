import sqlite3
import pytest

from app.motore.facciata import Facciata
from app.motore.caso import Caso
from app.motore.modello import Evidenza, Record
from app.motore import _percorsi, riconoscimento

_percorsi.aggiungi_src()
import backup_itunes  # noqa: E402


class _FakeConCifrata:
    """Connessione finta che simula un Manifest.db cifrato: execute solleva, e traccia close()."""
    def __init__(self, chiuse):
        self._chiuse = chiuse

    def execute(self, *a, **k):
        raise sqlite3.DatabaseError("file is not a database (cifrato)")

    def close(self):
        self._chiuse.append(True)


# --- (b) connessioni chiuse sui percorsi d'errore ---
def test_itunes_cifrato_chiude_connessione(monkeypatch, tmp_path):
    (tmp_path / "Manifest.db").write_bytes(b"encrypted")
    chiuse = []
    monkeypatch.setattr(sqlite3, "connect", lambda *a, **k: _FakeConCifrata(chiuse))
    assert riconoscimento._itunes_cifrato(str(tmp_path)) is True
    assert chiuse == [True]


def test_voci_da_backup_chiude_connessione_su_errore(monkeypatch, tmp_path):
    (tmp_path / "Manifest.db").write_bytes(b"encrypted")
    chiuse = []
    monkeypatch.setattr(sqlite3, "connect", lambda *a, **k: _FakeConCifrata(chiuse))
    with pytest.raises(sqlite3.DatabaseError):
        backup_itunes.voci_da_backup(str(tmp_path))
    assert chiuse == [True]


# --- (a) flush del buffer + (c) record d'errore con evidenza e id univoco ---
def test_conta_fallback_evidenza_e_flush(tmp_path):
    f = Facciata()
    caso = Caso.crea(tmp_path / "c.caso", "c")
    ev = Evidenza(id="EV1", percorso="p", formato="?", adattatore="?")

    def gen():
        yield Record(id="r1", evidenza_id="EV1", tipo_record="messaggio", estrattore="x", dati={"t": "ciao"})
        raise RuntimeError("boom")

    f._conta({}, "test", gen(), caso, ev)
    caso.chiudi()
    d = Caso.apri(tmp_path / "c.caso")
    err = d.query({"tipo_record": "errore"}, testo=None)
    assert len(err) == 1 and err[0]["evidenza_id"] == "EV1"        # (c) evidenza valorizzata
    assert len(d.query({"tipo_record": "messaggio"}, testo=None)) == 1   # (a) il record bufferizzato è stato scritto
