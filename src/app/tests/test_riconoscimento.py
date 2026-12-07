import os
import pytest

from app.motore.riconoscimento import scopri

TD = os.path.normpath(os.path.join(os.path.dirname(__file__), "..", "..", "..", "test_data"))


def _c(*parti):
    return os.path.join(TD, *parti)


def _serve(percorso):
    if not os.path.exists(percorso):
        pytest.skip(f"campione assente: {percorso}")


def test_scopri_file_e01():
    p = _c("01_dischi", "nps-2008-jean.E01"); _serve(p)
    evs = scopri(p)
    assert any(e.formato == "EWF" and e.gestito and e.adattatore == "ewf" for e in evs)


def test_scopri_cartella_evidenze_miste(tmp_path):
    e01 = _c("01_dischi", "nps-2008-jean.E01"); pst = _c("03_email", "nromanoff.pst")
    _serve(e01); _serve(pst)
    os.symlink(e01, tmp_path / "disco.E01")
    os.symlink(pst, tmp_path / "posta.pst")
    formati = {e.formato for e in scopri(str(tmp_path))}
    assert "EWF" in formati and "PST/OST" in formati


def test_scopri_ffs_zip():
    p = _c("05_mobile", "hickman_ios16", "EXTRACTION_FFS.zip"); _serve(p)
    assert any(e.adattatore == "ffs" for e in scopri(p))


def test_scopri_ufdr():
    p = _c("05_mobile", "ufdr_autopsy_udfr", "test.ufdr"); _serve(p)
    assert any(e.adattatore == "ufdr" for e in scopri(p))


def test_scopri_adb_backup_cifrato():
    p = _c("05_mobile", "android_backup", "backup2.ab"); _serve(p)
    ev = [e for e in scopri(p) if e.adattatore == "android_ab"]
    assert ev and ev[0].cifrato is True
