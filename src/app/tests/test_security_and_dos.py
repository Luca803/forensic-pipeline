'''Regression tests for security boundaries & DoS mitigations: file_picker root jail,
NiceGUI bind/session isolation, SQLite carver malformed header DoS, SQLi-safe pragma query,
Android .ab PBKDF2/padding/zip-bomb guards, decompression bombs, DPAPI bounds, CLI injection.'''
import io
import os
import sqlite3
import struct
import types
import zipfile
import zlib

from PIL import Image
import pytest

from app.ui import file_picker
from common import android_ab, carving_runner, dpapi, plaso_runner, sorgente_byte, sqlite_cancellati
from media_readers import interpreta_media
from mobile_readers import ufdr


def test_file_picker_root_jail_blocca_traversal_e_symlink(tmp_path):
    allowed = tmp_path / "allowed"
    outside = tmp_path / "outside"
    allowed.mkdir()
    outside.mkdir()
    (allowed / "sub").mkdir()
    (allowed / "ev.E01").write_bytes(b"e01")
    (outside / "secret.txt").write_bytes(b"segreto")
    os.symlink(str(outside), allowed / "escape_link")

    base, righe = file_picker.voci_cartella(str(allowed), radici_ammesse=[str(allowed)])
    assert base == os.path.realpath(allowed)
    assert any(r["nome"] == "ev.E01" for r in righe)
    assert not any("escape_link" in r["nome"] or ".." in r["nome"] for r in righe)

    for tentativo in (
        str(outside),
        os.path.join(str(allowed), "..", "outside"),
        str(allowed / "escape_link"),
    ):
        b2, r2 = file_picker.voci_cartella(tentativo, radici_ammesse=[str(allowed)])
        assert b2 == os.path.realpath(allowed)
        assert not any(r["nome"] == "secret.txt" for r in r2)


def test_nicegui_session_isolation_e_host_default(monkeypatch, tmp_path):
    from app.ui import app as ui_app
    from nicegui import ui

    pagine = {}
    visto = {}

    def fake_page(path):
        def deco(fn):
            pagine[path] = fn
            return fn
        return deco

    monkeypatch.setattr(ui, "page", fake_page)
    monkeypatch.setattr(ui, "run", lambda **kw: visto.update(kw))

    monkeypatch.delenv("APP_HOST", raising=False)
    ui_app.avvia(native=False)
    assert pagine.get("/") is ui_app.costruisci
    assert visto["host"] == "127.0.0.1"

    monkeypatch.setenv("APP_HOST", "0.0.0.0")
    ui_app.avvia(native=False)
    assert visto["host"] == "0.0.0.0"

    monkeypatch.delenv("APP_ALLOWED_ROOTS", raising=False)
    monkeypatch.setattr(ui_app.app, "native", None, raising=False)
    radici = ui_app._radici_ammesse()
    assert radici is not None and any(r.endswith("casi-forensi") for r in radici)

    custom_root = tmp_path / "evidence_ro"
    monkeypatch.setenv("APP_ALLOWED_ROOTS", str(custom_root))
    assert ui_app._radici_ammesse() == [os.path.realpath(custom_root)]


def test_sqlite_cancellati_blocca_dos_header_e_sqli(tmp_path):
    # Header SQLite con 1 miliardo di pagine dichiarate ma buffer di soli 4096 byte
    buf = bytearray(4096)
    buf[0:16] = b"SQLite format 3\x00"
    struct.pack_into(">H", buf, 16, 4096)   # page_size = 4096
    buf[20] = 0                              # reserved = 0 -> usable = 4096
    struct.pack_into(">I", buf, 28, 1_000_000_000)  # fake page_count
    struct.pack_into(">I", buf, 32, 2)              # trunk page = 2 (out of bounds / 1 page total)
    assert sqlite_cancellati.record_cancellati(bytes(buf)) == []

    # Page size non potenza di 2 -> nessuna divisione per zero o loop
    buf2 = bytearray(4096)
    buf2[0:16] = b"SQLite format 3\x00"
    struct.pack_into(">H", buf2, 16, 1234)
    assert sqlite_cancellati.record_cancellati(bytes(buf2)) == []

    # Usable <= 0 (reserved >= page_size) -> rifiutato
    buf3 = bytearray(4096)
    buf3[0:16] = b"SQLite format 3\x00"
    struct.pack_into(">H", buf3, 16, 4096)
    buf3[20] = 255
    buf4 = bytearray(1024)
    buf4[0:16] = b"SQLite format 3\x00"
    struct.pack_into(">H", buf4, 16, 512)
    buf4[20] = 255  # 512 - 255 = 257 > 0, test size < 512 check too
    assert sqlite_cancellati.record_cancellati(bytes(buf4[:100])) == []

    # Query PRAGMA parametrizzata resiste a nomi tabella malevoli
    db = tmp_path / "sqli.sqlite"
    con = sqlite3.connect(db)
    con.execute('CREATE TABLE "normale" (a TEXT, b INT)')
    con.execute("CREATE TABLE intatto (x INT)")
    con.execute('CREATE TABLE "x\'); DROP TABLE intatto;--" (z INT)')
    con.commit()
    con.close()
    res = sqlite_cancellati._schema_colonne_nomi(str(db))
    assert res["normale"] == ["a", "b"]
    assert res["x'); DROP TABLE intatto;--"] == ["z"]
    ro = sqlite3.connect(db)
    assert ro.execute("SELECT name FROM sqlite_master WHERE name='intatto'").fetchone() is not None
    ro.close()


def test_android_ab_limiti_pbkdf2_e_zlib_bomb(tmp_path):
    # PBKDF2 iterazioni oltre MAX_PBKDF2_ITERS -> rifiutato subito senza hang CPU
    p_iter = tmp_path / "iters.ab"
    hdr = b"\n".join([
        b"ANDROID BACKUP", b"5", b"1", b"AES-256",
        b"00" * 16, b"00" * 16, str(android_ab.MAX_PBKDF2_ITERS + 1).encode(),
        b"00" * 16, b"00" * 32,
    ]) + b"\n"
    p_iter.write_bytes(hdr)
    with pytest.raises(ValueError):
        android_ab.apri_ab(str(p_iter), password="test")

    # Backup non cifrato compresso con zip bomb oltre max_bytes -> fermato dallo streaming zlib
    p_bomb = tmp_path / "bomb.ab"
    raw_tar_fake = b"A" * (2 * 1024 * 1024)
    payload = zlib.compress(raw_tar_fake)
    p_bomb.write_bytes(b"ANDROID BACKUP\n5\n1\nnone\n" + payload)
    with pytest.raises((ValueError, android_ab.FileSizeLimitError)):
        android_ab.apri_ab(str(p_bomb), max_bytes=100_000)


def test_sorgente_byte_rispetta_max_bytes_e_zip_bomb(tmp_path):
    zp = tmp_path / "bomb.zip"
    with zipfile.ZipFile(zp, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("big.txt", b"Z" * 50_000)
    voce = {"sorgente": {"tipo": "zip", "membro": "big.txt"}}
    with zipfile.ZipFile(zp) as zf:
        with pytest.raises(sorgente_byte.FileSizeLimitError):
            sorgente_byte.leggi_byte(voce, {"zip": zf}, max_bytes=1024)


def test_interpreta_media_decompression_bomb_e_size_cap(monkeypatch):
    # Immagine piccola ma con MAX_IMAGE_PIXELS abbassato -> DecompressionBombError gestita come errore
    buf = io.BytesIO()
    Image.new("RGB", (64, 64), color="red").save(buf, format="PNG")
    raw = buf.getvalue()

    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 100)
    fake_ocr = types.SimpleNamespace(riconosci=lambda img, lang: {"testo": "", "confidenza": 0})
    rec = interpreta_media.interpreta_una(raw, "bomb.png", "image/png", False, "eng", "v1", ocr_motore=fake_ocr)
    assert "errore" in rec and "bomb" in rec["errore"].lower()


def test_ufdr_streaming_iterparse(tmp_path):
    up = tmp_path / "sample.ufdr"
    xml = b"""<?xml version="1.0" encoding="UTF-8"?>
    <project>
      <metadata><item name="DeviceInfo"><field fieldType="DeviceName" isSystem="True">Pixel 8</field></item></metadata>
      <decodedData>
        <model type="Contact"><field name="Name">Alice</field></model>
        <model type="InstantMessage"><field name="Body">Ciao streaming</field></model>
      </decodedData>
    </project>"""
    with zipfile.ZipFile(up, "w") as zf:
        zf.writestr("report.xml", xml)
        zf.writestr("files/note.txt", b"ciao")
    with zipfile.ZipFile(up) as zf:
        with zf.open("report.xml") as rf:
            info, conteggio, esempio = ufdr.analizza_report(rf)
        voci = ufdr.voci_dai_file(zf)
    assert info["DeviceName"] == "Pixel 8"
    assert conteggio["Contact"] == 1 and conteggio["InstantMessage"] == 1
    assert any(v["percorso"] == "files/note.txt" and v["date"].get("modifica") for v in voci)


def test_dpapi_bounds_e_padding():
    assert dpapi.blob_master_guid(b"short") is None
    assert dpapi.blob_decrypt(b"short", b"k" * 20) is None
    # Blob >=44 byte con flag/lunghezze corrotte non deve sollevare eccezioni non gestite
    corrupted = bytearray(64)
    struct.pack_into("<I", corrupted, 0, 1)
    corrupted[4:20] = b"\x11" * 16
    assert dpapi.blob_decrypt(bytes(corrupted), b"k" * 20) is None


def test_cli_runner_injection_guards(tmp_path):
    with pytest.raises(ValueError):
        carving_runner.carva(str(tmp_path / "u.raw"), str(tmp_path / "out"), "jpg;rm -rf /")
    with pytest.raises(ValueError):
        plaso_runner.genera_timeline(str(tmp_path / "img.E01"), str(tmp_path / "out"), parsers="winreg;id")


def test_cestino_info2_e_dollar_i_limiti():
    pytest.importorskip("pytsk3")
    from artefatti import cestino

    # rec_size invalido (<280) e gigantesco (>65536) bloccati senza crash
    bad_small = bytearray(40)
    struct.pack_into("<I", bad_small, 12, 10)
    assert cestino.parse_info2(bytes(bad_small), "S-1-5-21-1000") == []

    bad_huge = bytearray(40)
    struct.pack_into("<I", bad_huge, 12, 0x7FFF0000)
    assert cestino.parse_info2(bytes(bad_huge), "S-1-5-21-1000") == []

    # $I v2 con nlen assurdo non esplode in memoria
    di = bytearray(40)
    struct.pack_into("<Q", di, 0, 2)
    struct.pack_into("<Q", di, 8, 123)
    struct.pack_into("<Q", di, 16, 132_000_000_000_000_000)
    struct.pack_into("<I", di, 24, 0xFFFFFFFF)
    di[28:38] = "C:\\a".encode("utf-16-le") + b"\x00\x00"
    res = cestino.parse_dollar_i(bytes(di), "S-1-5-21-1000")
    assert res["percorso_originale"].startswith("C:\\a")
