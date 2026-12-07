import os
import pytest

from app.motore.adattatori import adattatore_per
from app.motore.adattatori.dfvfs import DfvfsAdattatore
from app.motore.modello import Evidenza

TD = os.path.normpath(os.path.join(os.path.dirname(__file__), "..", "..", "..", "test_data"))
IMG = os.path.join(TD, "01_dischi", "vss.raw")


def _serve():
    if not os.path.exists(IMG):
        pytest.skip(f"campione assente: {IMG}")


def _ev():
    return Evidenza(id=IMG, percorso=IMG, formato="file system (raw)", gestito=True, adattatore="dfvfs")


def test_registro_dfvfs():
    assert isinstance(adattatore_per("dfvfs"), DfvfsAdattatore)


def test_inventario_dfvfs():
    _serve()
    voci = adattatore_per("dfvfs").inventario(_ev())
    assert voci and any(v.sorgente and v.sorgente.get("tipo") == "dfvfs" for v in voci)


def test_fs_tsk_dfvfs():
    _serve()
    img, partizioni = adattatore_per("dfvfs").fs_tsk(_ev())
    assert len(partizioni) >= 1
