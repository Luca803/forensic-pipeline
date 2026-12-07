"""
F8 - Geolocalizzazione Android: nessun estrattore di posizioni Android (tutti i parser geo erano iOS).
Google Maps salva i luoghi noti/visitati in gmm_myplaces.db, tabella `sync_item`, con `latitude`/
`longitude` come interi in formato E7 (gradi x 1e7) e `timestamp` in epoch-ms. Questo parser emette lo
STESSO schema geo degli estrattori iOS ({"artefatto":"posizione","gps":{lat,lon},"data":...}), cosi' il
resto della pipeline (incluse le colonne piatte lat/lon della F6) lo tratta senza modifiche.

Builder sintetico con lo schema reale di `sync_item`. NOTA onesta: nel campione reale a disposizione
(FFS Android 14 Hickman, Pixel 7a) questa tabella e' VUOTA e la cache GMS ha solo il lock -> la
geolocalizzazione Android in quell'acquisizione e' povera di dati; qui si valida la LOGICA del parser
sullo schema reale, cosi' su un'immagine con luoghi salvati i punti vengono estratti.
"""
import sqlite3

from app.motore import _percorsi

_percorsi.aggiungi_src()
import parsing_app  # noqa: E402


def _db(path, righe):
    """righe = lista di (corpus, key_string, timestamp_ms, latitude_e7, longitude_e7)."""
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE sync_item (corpus INTEGER, key_string TEXT, timestamp BIGINT, "
                "merge_key BIGINT, feature_fprint BIGINT, latitude INTEGER, longitude INTEGER, "
                "is_local BOOLEAN, sync_item BLOB, PRIMARY KEY (corpus, key_string))")
    con.executemany("INSERT INTO sync_item(corpus,key_string,timestamp,latitude,longitude) "
                    "VALUES(?,?,?,?,?)", righe)
    con.commit(); con.close()
    return str(path)


def test_estrae_posizione_in_formato_e7(tmp_path):
    p = _db(tmp_path / "gmm_myplaces.db",
            [(0, "casa", 1700000000000, 407128000, -740060000)])   # 40.7128, -74.0060
    r = parsing_app.parse_gmm_myplaces_android(sqlite3.connect(p))[0]
    assert r["artefatto"] == "posizione"
    assert r["gps"] == {"lat": 40.7128, "lon": -74.006}
    assert r["data"] == parsing_app.ms_to_iso(1700000000000)


def test_righe_senza_coordinate_ignorate(tmp_path):
    p = _db(tmp_path / "gmm_myplaces.db",
            [(0, "vuota", 1700000000000, 0, 0),
             (0, "buona", 1700000000000, 455000000, 92000000)])    # 45.5, 9.2
    recs = parsing_app.parse_gmm_myplaces_android(sqlite3.connect(p))
    assert len(recs) == 1 and recs[0]["gps"] == {"lat": 45.5, "lon": 9.2}


def test_detection_e_routing(tmp_path):
    p = _db(tmp_path / "gmm_myplaces.db", [(0, "ufficio", 1700000000000, 455000000, 92000000)])
    assert parsing_app._e_noto(p)
    voce = {"percorso": p, "sorgente": {"tipo": "file", "path": p}}
    recs = parsing_app.analizza([voce], {})
    assert any(x["artefatto"] == "posizione" and x["gps"]["lat"] == 45.5 for x in recs)


def test_tabella_assente_nessun_crash(tmp_path):
    p = tmp_path / "gmm_myplaces.db"
    con = sqlite3.connect(p); con.execute("CREATE TABLE X (a)"); con.commit(); con.close()
    assert parsing_app.parse_gmm_myplaces_android(sqlite3.connect(str(p))) == []
