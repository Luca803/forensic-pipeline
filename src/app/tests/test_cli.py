import os
import pytest

from app.motore.__main__ import main as cli_main
from app.motore.caso import Caso
from app.motore.modello import Voce

TD = os.path.normpath(os.path.join(os.path.dirname(__file__), "..", "..", "..", "test_data"))
SMS_ZIP = os.path.join(TD, "05_mobile", "android_ffs_aleapp",
                       "testdata.smsmms.get_sms_mms_combined.anne_a15.zip")


def _serve(p):
    if not os.path.exists(p):
        pytest.skip(f"campione assente: {p}")


def test_cli_estrai_e_cerca(tmp_path, capsys):
    _serve(SMS_ZIP)
    casodir = str(tmp_path / "caso1.caso")
    cli_main(["estrai", SMS_ZIP, "--caso", casodir, "--estrattori", "db_app"])
    d = Caso.apri(casodir)
    assert d.conta("record") > 0
    assert len(d.query({"tipo_record": "messaggio"}, testo=None)) == 25


def test_cli_scopri(capsys):
    _serve(SMS_ZIP)
    cli_main(["scopri", SMS_ZIP])
    out = capsys.readouterr().out
    assert "ffs" in out


def test_cli_esporta_produce_bundle(tmp_path):
    cdir = str(tmp_path / "c.caso")
    caso = Caso.crea(cdir, "c")
    caso.aggiungi_voci([Voce(id="e:a.txt", evidenza_id="e", percorso="a.txt", tipo="file", dimensione=3)])
    caso.chiudi()                                # flush su disco: la CLI riaprirà il caso con Caso.apri
    out = tmp_path / "bundle"
    cli_main(["esporta", cdir, "--out", str(out)])
    assert (out / "documenti.jsonl").exists() and (out / "manifest.json").exists()
