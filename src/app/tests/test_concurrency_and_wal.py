'''Regression tests for concurrency & journal/log recovery:
Caso SQLite RLock+WAL, estrai_pdf thread-isolated warnings, parsing_app/browser -wal replay,
and regipy transaction log replay via comune.apri_hive_con_log.'''
import os
import sqlite3
import tempfile
import threading
import types

import pytest

from app.motore.caso import Caso
from app.motore.modello import Evidenza, Record, Voce
from mobile_readers import parsing_app


def _wal_db_bytes(setup_sql, uncommitted_sql):
    """Crea un SQLite in modalita' WAL con righe gia' checkpointate + righe solo nel -wal."""
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "test.sqlite")
        con = sqlite3.connect(p)
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("PRAGMA wal_autocheckpoint=0")
        con.executescript(setup_sql)
        con.commit()
        # Forza un checkpoint parziale per avere tabella nel file principale
        con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        # Inserisce dati NON ancora checkpointati (restano nel -wal)
        con.executescript(uncommitted_sql)
        con.commit()
        db_b = open(p, "rb").read()
        wal_b = open(p + "-wal", "rb").read() if os.path.exists(p + "-wal") else b""
        shm_b = open(p + "-shm", "rb").read() if os.path.exists(p + "-shm") else b""
        con.close()
        return db_b, wal_b, shm_b


def test_caso_thread_safe_concurrent_rw_and_wal(tmp_path):
    c = Caso.crea(tmp_path / "conc.caso", "conc")
    try:
        mode = c._con.execute("PRAGMA journal_mode").fetchone()[0].lower()
        assert mode == "wal"
        c.aggiungi_evidenza(Evidenza(id="E1", percorso="/img.E01", formato="EWF", gestito=True))
        errori = []

        def writer(tid):
            try:
                for i in range(20):
                    vid = f"v_{tid}_{i}"
                    c.aggiungi_voci([Voce(id=vid, evidenza_id="E1", percorso=f"/{tid}/{i}.txt", tipo="file")])
                    c.aggiungi_record([Record(id=f"r_{tid}_{i}", evidenza_id="E1", voce_id=vid,
                                              tipo_record="testo", estrattore="t",
                                              dati={"testo": f"msg {tid}-{i}"})])
            except Exception as exc:
                errori.append(exc)

        def reader():
            try:
                for _ in range(25):
                    _ = c.query(limite=10)
                    _ = list(c.itera_record())
                    _ = c.conta_tipi()
            except Exception as exc:
                errori.append(exc)

        threads = [threading.Thread(target=writer, args=(i,)) for i in range(4)] + [
            threading.Thread(target=reader) for _ in range(4)
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=15)

        assert not errori
        assert c.conta("record") == 80
    finally:
        c.chiudi()
        c.chiudi()  # idempotente


def test_parsing_app_apri_db_wal_recovery_and_cleanup():
    db_b, wal_b, shm_b = _wal_db_bytes(
        "CREATE TABLE urls (id INT, url TEXT); INSERT INTO urls VALUES (1, 'https://committed.invalid');",
        "INSERT INTO urls VALUES (2, 'https://from-wal.invalid');",
    )
    assert len(wal_b) > 0
    con, dirs = parsing_app.apri_db(db_b, siblings={"-wal": wal_b, "-shm": shm_b})
    try:
        urls = {r[0] for r in con.execute("SELECT url FROM urls")}
        assert urls == {"https://committed.invalid", "https://from-wal.invalid"}
    finally:
        con.close()
        import shutil
        for d in dirs:
            shutil.rmtree(d, ignore_errors=True)
    assert not any(os.path.exists(d) for d in dirs)


def test_browser_wal_and_modern_firefox_downloads():
    pytest.importorskip("pytsk3")
    from artefatti import browser
    import shutil

    setup = """
        CREATE TABLE moz_places (id INTEGER PRIMARY KEY, url TEXT, title TEXT, visit_count INT);
        CREATE TABLE moz_historyvisits (id INTEGER PRIMARY KEY, place_id INT, visit_date INT);
        CREATE TABLE moz_anno_attributes (id INTEGER PRIMARY KEY, name TEXT);
        CREATE TABLE moz_annos (id INTEGER PRIMARY KEY, place_id INT, anno_attribute_id INT, content TEXT, dateAdded INT);
        INSERT INTO moz_places VALUES (1, 'https://old.example/', 'Old', 1);
        INSERT INTO moz_historyvisits VALUES (1, 1, 1700000000000000);
        INSERT INTO moz_anno_attributes VALUES (1, 'downloads/destinationFileURI');
        INSERT INTO moz_anno_attributes VALUES (2, 'downloads/metaData');
    """
    uncommitted = """
        INSERT INTO moz_places VALUES (2, 'https://wal.example/payload.zip', 'Wal DL', 2);
        INSERT INTO moz_historyvisits VALUES (2, 2, 1700000500000000);
        INSERT INTO moz_annos VALUES (1, 2, 1, 'file:///C:/Users/bob/Downloads/payload.zip', 1700000500000000);
        INSERT INTO moz_annos VALUES (2, 2, 2, '{"fileSize": 4096, "endTime": 1700000501000}', 1700000501000000);
    """
    db_b, wal_b, shm_b = _wal_db_bytes(setup, uncommitted)
    files = {
        "/Users/bob/AppData/Roaming/Mozilla/Firefox/Profiles/p.default/places.sqlite": db_b,
        "/Users/bob/AppData/Roaming/Mozilla/Firefox/Profiles/p.default/places.sqlite-wal": wal_b,
        "/Users/bob/AppData/Roaming/Mozilla/Firefox/Profiles/p.default/places.sqlite-shm": shm_b,
    }

    class FakeFile:
        def __init__(self, b):
            self.info = types.SimpleNamespace(meta=types.SimpleNamespace(size=len(b)))
            self._b = b

        def read_random(self, off, sz):
            return self._b[off:off + sz]

    class FakeFS:
        def open(self, path):
            if path not in files:
                raise OSError(path)
            return FakeFile(files[path])

    con, tmp = browser.apri_sqlite_con_wal(
        FakeFS(), "/Users/bob/AppData/Roaming/Mozilla/Firefox/Profiles/p.default/places.sqlite"
    )
    try:
        hist = browser.cronologia(con)
        dls = browser.download_firefox_moderno(con)
        assert {h["url"] for h in hist} == {"https://old.example/", "https://wal.example/payload.zip"}
        assert len(dls) == 1
        assert dls[0]["nome"] == "payload.zip"
        assert dls[0]["origine"] == "https://wal.example/payload.zip"
        assert dls[0]["byte"] == 4096
    finally:
        con.close()
        shutil.rmtree(tmp, ignore_errors=True)
    assert not os.path.exists(tmp)


def test_comune_apri_hive_con_log_replays_logs(monkeypatch):
    pytest.importorskip("pytsk3")
    from artefatti import comune
    import regipy.recovery
    import regipy.registry

    blobs = {
        "/Windows/System32/config/SYSTEM": b"regf-base",
        "/Windows/System32/config/SYSTEM.LOG1": b"hlog1",
        "/Windows/System32/config/SYSTEM.LOG2": b"hlog2",
    }

    class FakeFile:
        def __init__(self, b):
            self.info = types.SimpleNamespace(meta=types.SimpleNamespace(size=len(b)))
            self._b = b

        def read_random(self, off, sz):
            return self._b[off:off + sz]

    class FakeFS:
        def open(self, path):
            if path not in blobs:
                raise OSError(path)
            return FakeFile(blobs[path])

    chiamate = {}

    def fake_apply(hive_path, primary, secondary_log_path=None, restored_hive_path=None, verbose=False):
        chiamate["primary"] = open(primary, "rb").read()
        chiamate["secondary"] = open(secondary_log_path, "rb").read() if secondary_log_path else None
        chiamate["dir"] = os.path.dirname(hive_path)
        with open(restored_hive_path, "wb") as fh:
            fh.write(b"regf-restored")
        return restored_hive_path, 3

    closed = {"flag": False}

    class FakeStream:
        def close(self):
            closed["flag"] = True

    class FakeHive:
        def __init__(self, path):
            chiamate["loaded_bytes"] = open(path, "rb").read()
            self._stream = FakeStream()

    monkeypatch.setattr(regipy.recovery, "apply_transaction_logs", fake_apply)
    monkeypatch.setattr(regipy.registry, "RegistryHive", FakeHive)

    with comune.apri_hive_con_log(FakeFS(), "/Windows/System32/config/SYSTEM") as h:
        assert isinstance(h, FakeHive)

    assert chiamate["primary"] == b"hlog1"
    assert chiamate["secondary"] == b"hlog2"
    assert chiamate["loaded_bytes"] == b"regf-restored"
    assert closed["flag"] is True
    assert not os.path.exists(chiamate["dir"])


def test_estrai_pdf_isolamento_log_thread(monkeypatch):
    pytest.importorskip("pytsk3")
    import logging
    from e01_readers import estrai_testo

    bar = threading.Barrier(2)

    class FakePdfReader:
        def __init__(self, stream):
            tag = stream.read().decode("utf-8")
            self.is_encrypted = False
            self.pages = [types.SimpleNamespace(extract_text=lambda: f"testo-{tag}")]
            self.metadata = {}
            bar.wait(timeout=5)
            logging.getLogger("pypdf").warning("avviso-solo-%s", tag)
            bar.wait(timeout=5)

    monkeypatch.setattr(estrai_testo, "PdfReader", FakePdfReader)
    risultati = {}

    def run(nome):
        _, _, avvisi = estrai_testo.estrai_pdf(nome.encode("utf-8"))
        risultati[nome] = avvisi

    t1 = threading.Thread(target=run, args=("A",))
    t2 = threading.Thread(target=run, args=("B",))
    t1.start(); t2.start()
    t1.join(timeout=5); t2.join(timeout=5)

    assert any("avviso-solo-A" in m for m in risultati["A"])
    assert not any("avviso-solo-B" in m for m in risultati["A"])
    assert any("avviso-solo-B" in m for m in risultati["B"])
    assert not any("avviso-solo-A" in m for m in risultati["B"])
