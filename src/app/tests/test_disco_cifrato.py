import os
import pytest

from app.motore.adattatori import adattatore_per
from app.motore.estrattori import estrattore
from app.motore.modello import Evidenza

TD = os.path.normpath(os.path.join(os.path.dirname(__file__), "..", "..", "..", "test_data"))
BDE = os.path.join(TD, "02_cifrati", "bdetogo.raw")   # BitLocker To Go, password bde-TEST


def _serve():
    if not os.path.exists(BDE):
        pytest.skip(f"campione assente: {BDE}")


def _ev():
    return Evidenza(id=BDE, percorso=BDE, formato="BitLocker", gestito=True,
                    adattatore="dfvfs", cifrato=True)


def test_fs_tsk_disco_cifrato_decifra_e_tsk_legge():
    """Ponte dfVFS->TSK: con la password, fs_tsk espone a TSK il volume BitLocker decifrato."""
    _serve()
    img, partizioni = adattatore_per("dfvfs").fs_tsk(_ev(), password="bde-TEST")
    assert partizioni
    nomi = [e.info.name.name.decode("utf-8", "replace") for e in partizioni[0]["fs"].open_dir("/")]
    assert "passwords.txt" in nomi


def test_artefatti_win_accetta_password():
    """L'estrattore artefatti Windows accetta e propaga la password (per i dischi cifrati)."""
    _serve()
    recs = list(estrattore("artefatti_win").estrai(_ev(), adattatore_per("dfvfs"), password="bde-TEST"))
    assert isinstance(recs, list)   # FAT-ToGo: nessun artefatto Windows, ma nessun crash
