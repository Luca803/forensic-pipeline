"""
Test del parser KnowledgeC.db (iOS/macOS CoreDuet): la tabella `ZOBJECT` è una timeline di eventi
d'uso del dispositivo. `/app/usage` resta `sessione_app` (uso app, come prima); ogni ALTRO stream
(/notification/usage, /device/isLocked, /media/nowPlaying, /bluetooth/isConnected, /siri/...) diventa
`evento_knowledgec` generico. Builder sintetico con lo schema reale (sottoinsieme di ZOBJECT); validato
una-tantum sul campione reale (FFS iOS 16 Hickman). Timestamp CFAbsoluteTime (secondi dal 2001).
"""
import sqlite3
from app.motore import _percorsi
_percorsi.aggiungi_src()
import parsing_app  # noqa: E402


def _db(path, righe):
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE ZOBJECT (Z_PK INTEGER PRIMARY KEY, ZSTREAMNAME TEXT, ZVALUESTRING TEXT, "
                "ZVALUEINTEGER INTEGER, ZVALUEDOUBLE REAL, ZSTARTDATE REAL, ZENDDATE REAL)")
    con.executemany("INSERT INTO ZOBJECT(ZSTREAMNAME,ZVALUESTRING,ZVALUEINTEGER,ZVALUEDOUBLE,"
                    "ZSTARTDATE,ZENDDATE) VALUES(?,?,?,?,?,?)", righe)
    con.commit(); con.close()
    return str(path)


def test_app_usage_resta_sessione_app(tmp_path):
    """Non-regressione: /app/usage continua a dare `sessione_app` (categoria «Uso app»)."""
    p = _db(tmp_path / "knowledgeC.db", [("/app/usage", "com.mewe", None, None, 725000000.0, 725000302.0)])
    r = parsing_app.parse_knowledgec(sqlite3.connect(p))[0]
    assert r["artefatto"] == "sessione_app"
    assert r["app"] == "com.mewe"
    assert r["inizio"] == parsing_app.coredata_to_iso(725000000.0)
    assert r["durata_s"] == 302


def test_altri_stream_sono_eventi(tmp_path):
    p = _db(tmp_path / "knowledgeC.db", [
        ("/device/isLocked", None, 1, None, 725000000.0, 725000000.0),
        ("/media/nowPlaying", "com.spotify.client", None, None, 725000100.0, 725000400.0)])
    recs = {r.get("stream"): r for r in parsing_app.parse_knowledgec(sqlite3.connect(p))}
    lock = recs["/device/isLocked"]
    assert lock["artefatto"] == "evento_knowledgec" and lock["app"] is None and lock["valore"] == 1
    assert lock["durata_s"] == 0
    np = recs["/media/nowPlaying"]
    assert np["artefatto"] == "evento_knowledgec" and np["app"] == "com.spotify.client"
    assert np["data"] == parsing_app.coredata_to_iso(725000100.0) and np["durata_s"] == 300


def test_detection_e_routing(tmp_path):
    p = _db(tmp_path / "knowledgeC.db",
            [("/notification/usage", "com.whatsapp", None, None, 725000000.0, 725000000.0)])
    assert parsing_app._e_noto(p)                                  # riconosciuto per basename
    voce = {"percorso": p, "sorgente": {"tipo": "file", "path": p}}
    recs = parsing_app.analizza([voce], {})
    assert any(x["artefatto"] == "evento_knowledgec" and x["app"] == "com.whatsapp" for x in recs)


def test_db_senza_zobject_nessun_crash(tmp_path):
    p = tmp_path / "knowledgeC.db"
    con = sqlite3.connect(p); con.execute("CREATE TABLE X (a)"); con.commit(); con.close()
    assert parsing_app.parse_knowledgec(sqlite3.connect(str(p))) == []
