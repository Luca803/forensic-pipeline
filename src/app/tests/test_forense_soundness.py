'''Regression tests for forensic soundness: strict read-only SQLite, primary-key preservation,
iTunes path traversal blocking, bounded file reads, secure temp dirs, and NTFS metafiltering.'''
import hashlib
import os
import sqlite3
import stat
import sys

import pytest

from app.motore.caso import Caso
from app.motore.modello import Evidenza, Voce, normalizza_voce
from common.forense_io import (
    FileSizeLimitError,
    SecureTempDir,
    ev_dir_hash,
    get_max_file_bytes,
    open_sqlite_readonly,
    read_bounded,
    safe_tempdir,
)


def test_open_sqlite_readonly_mancante_non_crea_file(tmp_path):
    mancante = tmp_path / "non_esiste.db"
    with pytest.raises(FileNotFoundError):
        open_sqlite_readonly(str(mancante))
    assert not mancante.exists()


def test_open_sqlite_readonly_immutabile_non_modifica_evi(tmp_path):
    db = tmp_path / "test?special#name %.sqlite"
    con = sqlite3.connect(db)
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, val TEXT)")
    con.execute("INSERT INTO t VALUES (1, 'uno')")
    con.commit()
    con.close()

    before = db.read_bytes()
    ro = open_sqlite_readonly(str(db))
    try:
        assert ro.execute("SELECT val FROM t WHERE id=1").fetchone() == ("uno",)
        with pytest.raises(sqlite3.OperationalError):
            ro.execute("INSERT INTO t VALUES (2, 'due')")
    finally:
        ro.close()
    assert db.read_bytes() == before


def test_riconoscimento_itunes_mancante_non_tocca_disco(tmp_path):
    from app.motore import riconoscimento
    # Una cartella backup iOS senza Manifest.db non deve mai vedersi creare Manifest.db
    (tmp_path / "Manifest.plist").write_bytes(b"placeholder")
    assert riconoscimento._itunes_cifrato(str(tmp_path)) is False
    assert not (tmp_path / "Manifest.db").exists()


def test_read_bounded_enforces_limit():
    import io
    stream = io.BytesIO(b"a" * 100)
    assert read_bounded(stream, max_bytes=100) == b"a" * 100
    with pytest.raises(FileSizeLimitError):
        read_bounded(io.BytesIO(b"b" * 101), max_bytes=100)


def test_get_max_file_bytes_env(monkeypatch):
    monkeypatch.setenv("APP_MAX_FILE_BYTES", "12345")
    assert get_max_file_bytes() == 12345
    monkeypatch.delenv("APP_MAX_FILE_BYTES")
    assert get_max_file_bytes() > 0


def test_safe_tempdir_permissions_and_cleanup():
    percorso = None
    with safe_tempdir("f_test_") as d:
        percorso = d
        assert os.path.isdir(d)
        if os.name == "posix":
            assert stat.S_IMODE(os.stat(d).st_mode) == 0o700
    assert percorso and not os.path.exists(percorso)

    with pytest.raises(RuntimeError):
        with SecureTempDir("f_err_") as d2:
            percorso = d2
            raise RuntimeError("boom")
    assert not os.path.exists(percorso)


def test_ev_dir_hash_sanitizza_traversali():
    h1 = ev_dir_hash("../etc/passwd")
    h2 = ev_dir_hash("E1")
    assert len(h1) == 16 and all(c in "0123456789abcdef" for c in h1)
    assert "/" not in h1 and ".." not in h1
    assert h1 != h2 and h2 == hashlib.sha256(b"E1").hexdigest()[:16]


def test_voce_id_non_collide_multipost_e_cancellato(tmp_path):
    v_part0 = normalizza_voce(
        {"percorso": "/Users/alice/segreto.txt", "tipo": "file",
         "offset_partizione": 1048576, "inode": 42, "cancellato": False},
        evidenza_id="E1",
    )
    v_part1 = normalizza_voce(
        {"percorso": "/Users/alice/segreto.txt", "tipo": "file",
         "offset_partizione": 1073741824, "inode": 42, "cancellato": False},
        evidenza_id="E1",
    )
    v_del = normalizza_voce(
        {"percorso": "/Users/alice/segreto.txt", "tipo": "file",
         "offset_partizione": 1048576, "inode": 99, "cancellato": True},
        evidenza_id="E1",
    )
    assert len({v_part0.id, v_part1.id, v_del.id}) == 3
    assert v_part0.extra["offset_partizione"] == 1048576
    assert v_part0.extra["inode"] == 42

    # Preserva l'id esplicito generato dal reader
    v_explicit = normalizza_voce(
        {"id": "E1:custom:inode:ads:0:/file.txt", "percorso": "/file.txt", "tipo": "file",
         "tipo_fs": "NTFS", "fuso_date_locali": "UTC", "stream": "Zone.Identifier"},
        evidenza_id="E1",
    )
    assert v_explicit.id == "E1:custom:inode:ads:0:/file.txt"
    assert v_explicit.extra["tipo_fs"] == "NTFS"
    assert v_explicit.extra["stream"] == "Zone.Identifier"

    # Nessuna sovrascrittura in Caso SQLite
    c = Caso.crea(tmp_path / "pk.caso", "pk")
    try:
        c.aggiungi_evidenza(Evidenza(id="E1", percorso="/disk.E01", formato="EWF", gestito=True))
        c.aggiungi_voci([v_part0, v_part1, v_del])
        voci = list(c.itera_voci())
        assert {v.id for v in voci} == {v_part0.id, v_part1.id, v_del.id}
    finally:
        c.chiudi()


def test_backup_itunes_blocca_path_traversal(tmp_path):
    from mobile_readers import backup_itunes

    segreto = tmp_path / "segreto.txt"
    segreto.write_bytes(b"segreto-esterno")

    bdir = tmp_path / "backup"
    bdir.mkdir()
    valid_fid = "a" * 40
    (bdir / "aa").mkdir()
    (bdir / "aa" / valid_fid).write_bytes(b"PDF\x00%PDF-1.4")

    db = bdir / "Manifest.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE Files (fileID TEXT, domain TEXT, relativePath TEXT, flags INT, file BLOB)")
    con.execute("INSERT INTO Files VALUES (?, ?, ?, 1, NULL)", ("../../segreto.txt", "AppDomain-x", "pwn.txt"))
    con.execute("INSERT INTO Files VALUES (?, ?, ?, 1, NULL)", ("zz" * 20, "AppDomain-x", "badhex.txt"))
    con.execute("INSERT INTO Files VALUES (?, ?, ?, 1, NULL)", (valid_fid, "HomeDomain", "Library/doc.txt"))
    con.commit()
    con.close()

    # Symlink verso l'esterno con fileID sintatticamente valido -> bloccato da commonpath
    sym_fid = "b" * 40
    (bdir / "bb").mkdir()
    os.symlink(str(segreto), bdir / "bb" / sym_fid)
    con = sqlite3.connect(db)
    con.execute("INSERT INTO Files VALUES (?, ?, ?, 1, NULL)", (sym_fid, "HomeDomain", "Library/sym.txt"))
    con.commit()
    con.close()

    voci = backup_itunes.voci_da_backup(str(bdir))
    by_path = {v["percorso"]: v for v in voci if v["tipo"] == "file"}
    assert "sorgente" not in by_path["AppDomain-x/pwn.txt"]
    assert "sorgente" not in by_path["AppDomain-x/badhex.txt"]
    assert "sorgente" not in by_path["HomeDomain/Library/sym.txt"]
    assert by_path["HomeDomain/Library/doc.txt"]["sorgente"]["tipo"] == "file"


def test_helpers_ntfs_metafile_e_timestamp_guard():
    pytest.importorskip("pytsk3")
    from e01_readers import helpers

    # $MFT è classificato come fonte eventi NTFS; metafile NTFS riservati (<24 o in radice) esclusi
    assert helpers.classifica_file("$MFT", 1024, percorso="/$MFT", inode=0) == ("eventi", "fonte di eventi NTFS (timeline)")
    assert helpers.classifica_file("$Bitmap", 1024, percorso="/$Bitmap", inode=6) == ("escluso", "metadato del file system NTFS")
    assert helpers.classifica_file("$Secure", 1024, percorso="/$Secure") == ("escluso", "metadato del file system NTFS")
    # File utente che inizia per '$' con inode >= 24 (o in sottocartella) NON viene scartato come metafile
    assert helpers.classifica_file("$invoice.txt", 128, percorso="/$invoice.txt", inode=150) == ("testo", None)
    assert helpers.classifica_file("$Bitmap", 128, percorso="/Users/alice/$Bitmap", inode=150) == ("testo", None)
    # Timestamps fuori range sicuro non sollevano
    assert helpers.unix_to_iso(-999999999999) is None
    assert helpers.unix_to_iso(9999999999999) is None
    assert helpers.unix_to_iso(1700000000) == "2023-11-14T22:13:20Z"
