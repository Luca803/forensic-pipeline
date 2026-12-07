import os
import pytest

from app.motore.adattatori import adattatore_per
from app.motore.estrattori import estrattore
from app.motore.modello import Evidenza

TD = os.path.normpath(os.path.join(os.path.dirname(__file__), "..", "..", "..", "test_data"))
IMG = os.path.join(TD, "01_dischi", "nps-2008-jean.E01")   # M57 Jean, Windows XP reale


def _serve():
    if not os.path.exists(IMG):
        pytest.skip(f"campione assente: {IMG}")


def _ev():
    return Evidenza(id=IMG, percorso=IMG, formato="EWF", gestito=True, adattatore="ewf")


def test_registro_artefatti_win():
    assert estrattore("artefatti_win") is not None


def test_artefatti_win_prefetch():
    _serve()
    recs = list(estrattore("artefatti_win").estrai(_ev(), adattatore_per("ewf"), scelti=["prefetch"]))
    assert recs
    assert all(r.evidenza_id == IMG for r in recs)
    assert all(r.tipo_record.startswith("win_") for r in recs)
