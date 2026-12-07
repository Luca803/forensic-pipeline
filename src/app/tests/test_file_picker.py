import os

from app.ui.file_picker import voci_cartella


def test_voci_cartella_ordine_e_risalita(tmp_path):
    (tmp_path / "b_dir").mkdir()
    (tmp_path / "a_file.txt").write_text("x")
    base, righe = voci_cartella(str(tmp_path))
    assert base == os.path.abspath(str(tmp_path))
    # prima riga = risalita alla cartella padre
    assert righe[0]["cartella"] and righe[0]["percorso"] == os.path.dirname(base)
    # cartelle prima dei file
    reali = [r for r in righe[1:]]
    assert reali[0]["nome"] == "b_dir" and reali[0]["cartella"]
    assert any(r["nome"] == "a_file.txt" and not r["cartella"] for r in reali)


def test_voci_cartella_da_file_usa_la_cartella(tmp_path):
    f = tmp_path / "x.txt"; f.write_text("y")
    base, _ = voci_cartella(str(f))
    assert base == os.path.abspath(str(tmp_path))
