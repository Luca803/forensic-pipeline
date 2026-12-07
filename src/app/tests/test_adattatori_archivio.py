import os
import pytest

from app.motore.adattatori import adattatore_per
from app.motore.adattatori.ffs import FfsAdattatore
from app.motore.adattatori.ufdr import UfdrAdattatore
from app.motore.modello import Evidenza

TD = os.path.normpath(os.path.join(os.path.dirname(__file__), "..", "..", "..", "test_data"))


def _c(*p):
    return os.path.join(TD, *p)


def _serve(p):
    if not os.path.exists(p):
        pytest.skip(f"campione assente: {p}")


def _ev(percorso, adatt, formato):
    return Evidenza(id=percorso, percorso=percorso, formato=formato, gestito=True, adattatore=adatt)


def test_registro_restituisce_istanze():
    assert isinstance(adattatore_per("ffs"), FfsAdattatore)
    assert isinstance(adattatore_per("ufdr"), UfdrAdattatore)
    assert adattatore_per("non-esiste") is None


def test_inventario_ffs_voci_con_sorgente_e_utilita():
    p = _c("05_mobile", "testdata.sms.sms.josh_ios15_ffs.zip"); _serve(p)
    voci = adattatore_per("ffs").inventario(_ev(p, "ffs", "FFS (zip)"))
    assert voci and any(v.sorgente and v.utilita for v in voci)


def test_inventario_ufdr_voci_con_sorgente():
    p = _c("05_mobile", "ufdr_autopsy_udfr", "test.ufdr"); _serve(p)
    voci = adattatore_per("ufdr").inventario(_ev(p, "ufdr", "UFDR"))
    assert voci and any(v.sorgente for v in voci)
