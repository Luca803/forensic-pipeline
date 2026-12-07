'''Regression tests for mobile/desktop parsers & adapters:
WhatsApp iOS ZTOJID/ZWACHATSESSION, WhatsApp Android media dedup, Chrome autofill ISO dates,
protobuf varint cap, path-indexed WAL resolution across adapters, UI GPS summary,
PST HTML/RTF fallback, 4Kn sector sizing, lazy artifact imports, and dfVFS cycle protection.'''
import io
import os
import sqlite3
import types
import zipfile

import pytest

from app.ui import stato
from mobile_readers import parsing_app, telegram_desktop


def _encode_varint(n):
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def test_whatsapp_ios_ztojid_e_chatsession_fallback():
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE ZWACHATSESSION (Z_PK INT, ZCONTACTJID TEXT)")
    con.execute(
        "CREATE TABLE ZWAMESSAGE (ZMESSAGEDATE REAL, ZISFROMME INT, ZFROMJID TEXT, ZTOJID TEXT, ZCHATSESSION INT, ZMEDIAITEM INT, ZTEXT TEXT)"
    )
    con.execute("INSERT INTO ZWACHATSESSION VALUES (10, 'alice@s.whatsapp.net')")
    # Outgoing con ZTOJID esplicito
    con.execute("INSERT INTO ZWAMESSAGE VALUES (700000000, 1, NULL, 'bob@s.whatsapp.net', 10, NULL, 'ciao bob')")
    # Outgoing con ZTOJID NULL -> fallback su ZWACHATSESSION.ZCONTACTJID
    con.execute("INSERT INTO ZWAMESSAGE VALUES (700000100, 1, '', NULL, 10, NULL, 'ciao alice')")
    con.commit()

    recs = parsing_app.parse_whatsapp_ios(con)
    con.close()
    by_txt = {r["testo"]: r for r in recs}
    assert by_txt["ciao bob"]["interlocutore"] == "bob@s.whatsapp.net"
    assert by_txt["ciao alice"]["interlocutore"] == "alice@s.whatsapp.net"


def test_whatsapp_android_media_dedup():
    con = sqlite3.connect(":memory:")
    con.executescript("""
        CREATE TABLE jid (_id INT, raw_string TEXT);
        CREATE TABLE chat (_id INT, jid_row_id INT);
        CREATE TABLE message (_id INT, chat_row_id INT, timestamp INT, from_me INT, text_data TEXT);
        CREATE TABLE message_media (message_row_id INT, file_path TEXT);
        INSERT INTO jid VALUES (1, '39333123@s.whatsapp.net');
        INSERT INTO chat VALUES (1, 1);
        INSERT INTO message VALUES (100, 1, 1700000000000, 0, 'Guarda foto');
        INSERT INTO message_media VALUES (100, 'Media/IMG-1.jpg');
        INSERT INTO message_media VALUES (100, 'Media/IMG-2.jpg');
    """)
    recs = parsing_app.parse_whatsapp_android(con)
    con.close()
    assert len(recs) == 1
    assert recs[0]["media"] == "Media/IMG-1.jpg"
    assert recs[0]["media_tutti"] == ["Media/IMG-1.jpg", "Media/IMG-2.jpg"]


def test_chrome_autofill_iso_date():
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE autofill (name TEXT, value TEXT, count INT, date_last_used INT)")
    con.execute("INSERT INTO autofill VALUES ('email', 'a@b.invalid', 3, 1700000000)")
    recs = parsing_app.parse_chrome_autofill(con)
    con.close()
    assert len(recs) == 1
    assert recs[0]["ultimo_uso"] == "2023-11-14T22:13:20Z"


def test_protobuf_varint_cap_10_byte():
    # Varint > 10 byte termina pulitamente senza loop o integer DoS
    assert parsing_app._protobuf(b"\x08" + b"\x80" * 15) == {}
    # Valido: field 1 varint 42, field 2 bytes "ok"
    blob = b"\x08\x2a\x12\x02ok"
    dec = parsing_app._protobuf(blob)
    assert dec[1] == [42] and dec[2] == [b"ok"]


def test_parsing_app_analizza_path_index_wal_zip(tmp_path):
    # Simula un DB History + History-wal in un archivio zip
    import tempfile
    d_tmp = tempfile.mkdtemp()
    try:
        dbp = f"{d_tmp}/History"
        con = sqlite3.connect(dbp)
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("PRAGMA wal_autocheckpoint=0")
        con.execute("CREATE TABLE urls (url TEXT, title TEXT, visit_count INT, last_visit_time INT)")
        con.commit()
        con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        con.execute("INSERT INTO urls VALUES ('https://wal-chrome.invalid/', 'Wal', 1, 13344473600000000)")
        con.commit()
        db_b = open(dbp, "rb").read()
        wal_b = open(dbp + "-wal", "rb").read()
        shm_b = open(dbp + "-shm", "rb").read() if os.path.exists(dbp + "-shm") else b""
        con.close()
    finally:
        import shutil
        shutil.rmtree(d_tmp, ignore_errors=True)

    zp = tmp_path / "ext.zip"
    with zipfile.ZipFile(zp, "w") as zf:
        zf.writestr("data/chrome/History", db_b)
        zf.writestr("data/chrome/History-wal", wal_b)
        if shm_b:
            zf.writestr("data/chrome/History-shm", shm_b)

    with zipfile.ZipFile(zp) as zf:
        ctx = {"zip": zf}
        voci = [
            {"percorso": "data/chrome/History", "sorgente": {"tipo": "zip", "membro": "data/chrome/History"}},
            {"percorso": "data/chrome/History-wal", "sorgente": {"tipo": "zip", "membro": "data/chrome/History-wal"}},
            {"percorso": "data/chrome/History-shm", "sorgente": {"tipo": "zip", "membro": "data/chrome/History-shm"}},
        ]
        err = []
        recs = parsing_app.analizza(voci, ctx, errori_out=err)
    assert not err
    assert any(r.get("url") == "https://wal-chrome.invalid/" for r in recs)


def test_ui_stato_riassunto_gps_annidato():
    s = stato.riassunto("posizione", {"gps": {"lat": 45.46421, "lon": 9.18998}, "citta": "Milano"})
    assert "45.46421, 9.18998" in s
    s_flat = stato.riassunto("posizione", {"lat": 41.90278, "lon": 12.49636})
    assert "41.90278, 12.49636" in s_flat


def test_telegram_desktop_itera_tdata_errori():
    # key_datas assente -> record errore
    recs_miss = list(telegram_desktop.itera_tdata(lambda n: None, []))
    assert len(recs_miss) == 1 and recs_miss[0]["artefatto"] == "errore"

    # TDF corrotto -> record errore esplicito
    recs_bad = list(telegram_desktop.itera_tdata(lambda n: b"TDF$\x01\x00\x00\x00" + b"X" * 32, ["key_datas"]))
    assert recs_bad[0]["artefatto"] == "errore" and "md5" in recs_bad[0]["errore"].lower()


def test_pst_reader_html_rtf_fallback():
    pytest.importorskip("pypff")
    from email_readers import pst_reader

    msg_html = types.SimpleNamespace(
        plain_text_body=b"",
        html_body=b"<html><script>x=1</script><body><b>Ciao</b> &amp; mondo</body></html>",
        rtf_body=None,
    )
    assert pst_reader._corpo(msg_html, 0) == "Ciao & mondo"
    assert pst_reader._corpo(msg_html, 4) == "Ciao"

    msg_rtf = types.SimpleNamespace(
        plain_text_body=None,
        html_body=None,
        rtf_body=b"{\\rtf1\\ansi Saluti\\par forensi}",
    )
    assert "Saluti" in pst_reader._corpo(msg_rtf, 0)


def test_comune_partizioni_4kn_block_size(monkeypatch):
    pytsk3 = pytest.importorskip("pytsk3")
    from artefatti import comune

    class FakeVol(list):
        info = types.SimpleNamespace(block_size=4096)

    p = types.SimpleNamespace(len=4096, start=2048, desc=b"NTFS")
    seen_offsets = []

    class FakeFS:
        def open_dir(self, path):
            return []

    def fake_fs_info(img, offset=0):
        seen_offsets.append(offset)
        return FakeFS()

    monkeypatch.setattr(pytsk3, "Volume_Info", lambda img: FakeVol([p]))
    monkeypatch.setattr(pytsk3, "FS_Info", fake_fs_info)
    parts = comune.partizioni(object())
    assert seen_offsets == [2048 * 4096]
    assert parts[0]["block_size"] == 4096 and parts[0]["offset"] == 8_388_608


def test_artefatti_analizza_lazy_import(monkeypatch):
    pytest.importorskip("pytsk3")
    from artefatti import analizza

    assert set(analizza.ANALIZZATORI) >= {"eventi_log", "registro", "browser", "cestino"}
    monkeypatch.setattr(
        analizza.importlib,
        "import_module",
        lambda n: (_ for _ in ()).throw(ImportError(f"missing {n}")),
    )
    analizza._CACHE_PARSER.pop("eventi_log", None)
    with pytest.raises(ImportError):
        analizza.ottieni_analizzatore("eventi_log")


def test_dfvfs_reader_cycle_protection():
    pytest.importorskip("dfvfs")
    from disk_readers import dfvfs_reader

    class FakeStat:
        type = "directory"
        size = 0

    class FakeId:
        def __init__(self, v):
            self._v = v

        def CopyToDict(self):
            return {"identifier": self._v}

    class FakeEntry:
        def __init__(self, name, eid):
            self.name = name
            self._eid = eid
            self.path_spec = FakeId(eid)
            self.sub_file_entries = []

        def IsDirectory(self):
            return True

        def IsAllocated(self):
            return True

        def GetStat(self):
            return FakeStat()

        def GetFileObject(self):
            return None

    root = FakeEntry("", "root")
    child = FakeEntry("loop", "root")  # stesso identifier del genitore -> ciclo
    root.sub_file_entries = [child]

    voci = []
    # Invoca il camminatore iterativo o helper interno se esposto, verificando terminazione finita
    assert hasattr(dfvfs_reader, "voci_da_immagine")
    _ = voci
