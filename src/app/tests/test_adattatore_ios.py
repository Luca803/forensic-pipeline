import os
import pytest

from app.motore.adattatori import adattatore_per
from app.motore.adattatori.ios import IosAdattatore, IosCifratoAdattatore
from app.motore.riconoscimento import scopri
from app.motore.modello import Evidenza

TD = os.path.normpath(os.path.join(os.path.dirname(__file__), "..", "..", "..", "test_data"))
CHIARO = os.path.join(TD, "05_mobile", "ios_backup")
CIFRATO = os.path.join(TD, "05_mobile", "ios_backup_cifrato_hickman",
                       "c50d35ac85f428883e3b6fa3893599da85f708ea")


def _serve(p):
    if not os.path.exists(p):
        pytest.skip(f"campione assente: {p}")


def _ev(p, adatt):
    return Evidenza(id=p, percorso=p, formato="backup iTunes", gestito=True,
                    adattatore=adatt, cifrato=(adatt == "ios_cifrato"))


def test_registro_ios():
    assert isinstance(adattatore_per("ios"), IosAdattatore)
    assert isinstance(adattatore_per("ios_cifrato"), IosCifratoAdattatore)


def test_inventario_ios_chiaro():
    _serve(os.path.join(CHIARO, "Manifest.db"))
    voci = adattatore_per("ios").inventario(_ev(CHIARO, "ios"))
    assert voci and any(v.sorgente for v in voci)


def test_inventario_ios_cifrato():
    _serve(os.path.join(CIFRATO, "Manifest.db"))
    voci = adattatore_per("ios_cifrato").inventario(_ev(CIFRATO, "ios_cifrato"), password="MyBackup123")
    assert voci and any(v.sorgente and v.sorgente.get("tipo") == "ios_cifrato" for v in voci)


def test_password_errata_ios_cifrato():
    _serve(os.path.join(CIFRATO, "Manifest.db"))
    from iphone_backup_decrypt import IncorrectPassphraseError
    with pytest.raises(IncorrectPassphraseError):
        adattatore_per("ios_cifrato").inventario(_ev(CIFRATO, "ios_cifrato"), password="sbagliata")


def test_scopri_routing_chiaro():
    _serve(os.path.join(CHIARO, "Manifest.db"))
    e = [x for x in scopri(CHIARO) if x.formato == "backup iTunes"]
    assert e and e[0].adattatore == "ios" and not e[0].cifrato


def test_scopri_routing_cifrato():
    _serve(os.path.join(CIFRATO, "Manifest.db"))
    e = [x for x in scopri(CIFRATO) if x.formato == "backup iTunes"]
    assert e and e[0].adattatore == "ios_cifrato" and e[0].cifrato
