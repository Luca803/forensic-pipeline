import os
import pytest

from app.motore.adattatori import adattatore_per
from app.motore.adattatori.pst import PstAdattatore
from app.motore.modello import Evidenza
from app.motore import _percorsi

_percorsi.aggiungi_src()
import pst_reader  # noqa: E402

TD = os.path.normpath(os.path.join(os.path.dirname(__file__), "..", "..", "..", "test_data"))
PST = os.path.join(TD, "03_email", "nromanoff.pst")


def _serve():
    if not os.path.exists(PST):
        pytest.skip(f"campione assente: {PST}")


def _ev():
    return Evidenza(id=PST, percorso=PST, formato="PST/OST", gestito=True, adattatore="pst")


def test_registro_pst():
    assert isinstance(adattatore_per("pst"), PstAdattatore)


def test_leggi_pst_conteggio_messaggi():
    _serve()
    voci, messaggi = pst_reader.leggi_pst(PST)
    assert len(messaggi) == 544            # non-regressione A9 (verificato)


def test_adattatore_pst_albero():
    _serve()
    voci = adattatore_per("pst").inventario(_ev())
    assert voci and any(v.tipo == "cartella" for v in voci)
