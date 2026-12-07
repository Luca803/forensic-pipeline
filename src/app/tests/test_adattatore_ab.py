import os
import pytest

from app.motore.adattatori import adattatore_per
from app.motore.adattatori.android_ab import AndroidAbAdattatore
from app.motore.modello import Evidenza
from app.motore import _percorsi

_percorsi.aggiungi_src()
from android_ab import PasswordErrata  # noqa: E402

TD = os.path.normpath(os.path.join(os.path.dirname(__file__), "..", "..", "..", "test_data"))
CIFRATO = os.path.join(TD, "05_mobile", "android_backup", "backup2.ab")
CHIARO = os.path.join(TD, "05_mobile", "android_backup", "backup.ab")


def _serve(p):
    if not os.path.exists(p):
        pytest.skip(f"campione assente: {p}")


def _ev(p):
    return Evidenza(id=p, percorso=p, formato="adb backup", gestito=True, adattatore="android_ab")


def test_registro_ab():
    assert isinstance(adattatore_per("android_ab"), AndroidAbAdattatore)


def test_inventario_cifrato():
    _serve(CIFRATO)
    voci = adattatore_per("android_ab").inventario(_ev(CIFRATO), password="123456")
    assert voci and any(v.sorgente and v.sorgente.get("tipo") == "tar" for v in voci)


def test_inventario_chiaro():
    _serve(CHIARO)
    assert adattatore_per("android_ab").inventario(_ev(CHIARO))


def test_password_errata_ab():
    _serve(CIFRATO)
    with pytest.raises(PasswordErrata):
        adattatore_per("android_ab").inventario(_ev(CIFRATO), password="password-sbagliata")
