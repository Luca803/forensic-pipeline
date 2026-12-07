'''
F6 - Schema `dati` normalizzato: coordinate piatte lat/lon sul record.

Le coordinate stanno sotto `exif.GPS.{lat,lon}` nei media e sotto `gps.{lat,lon}`
nelle posizioni/foto: nessun campo piatto comune -> impossibile filtrare per area.
Qui si proiettano in due colonne native `lat REAL, lon REAL` (riempite all'INSERT,
migrate sui casi vecchi con ALTER) e si aggiunge un filtro geografico a riquadro
(`filtri["geo"]`) che gira sulle colonne indicizzate, senza estrazione JSON.
'''
import os
import sqlite3

from app.motore.caso import Caso, _coord_record
from app.motore.modello import Record


def _rec(rid, dati, tipo="posizione"):
    return Record(id=rid, evidenza_id="E", tipo_record=tipo, estrattore="x", dati=dati)


# --- proiezione pura ------------------------------------------------------
def test_coord_da_exif_gps():
    assert _coord_record({"exif": {"GPS": {"lat": 45.07, "lon": 7.68}}}) == (45.07, 7.68)


def test_coord_da_gps():
    assert _coord_record({"gps": {"lat": 40.1, "lon": -74.2}}) == (40.1, -74.2)


def test_coord_assente_o_non_dict():
    assert _coord_record({"foo": 1}) == (None, None)
    assert _coord_record(None) == (None, None)
    assert _coord_record({"gps": "non-un-dict"}) == (None, None)
    assert _coord_record({"exif": "non-un-dict"}) == (None, None)


def test_coord_fuori_range_scartata():
    assert _coord_record({"gps": {"lat": 200.0, "lon": 7.0}}) == (None, None)
    assert _coord_record({"gps": {"lat": 45.0, "lon": 999.0}}) == (None, None)


def test_coord_non_numerica_scartata():
    assert _coord_record({"gps": {"lat": "n/d", "lon": None}}) == (None, None)


# --- persistenza: colonne lat/lon popolate all'INSERT ---------------------
def test_aggiungi_record_popola_lat_lon(tmp_path):
    c = Caso.crea(tmp_path / "g.caso", "g")
    c.aggiungi_record([
        _rec("m1", {"exif": {"GPS": {"lat": 45.07, "lon": 7.68}}}, tipo="media"),
        _rec("p1", {"gps": {"lat": 40.1, "lon": -74.2}}),
        _rec("x1", {"testo": "nessuna coordinata"}, tipo="messaggio"),
    ])
    c.chiudi()
    con = sqlite3.connect(os.path.join(str(tmp_path / "g.caso"), "caso.sqlite"))
    righe = {r[0]: (r[1], r[2]) for r in con.execute("SELECT id, lat, lon FROM record")}
    con.close()
    assert righe["m1"] == (45.07, 7.68)
    assert righe["p1"] == (40.1, -74.2)
    assert righe["x1"] == (None, None)


# --- filtro geografico a riquadro -----------------------------------------
def test_filtro_geo_bounding_box(tmp_path):
    c = Caso.crea(tmp_path / "gf.caso", "gf")
    c.aggiungi_record([
        _rec("dentro", {"gps": {"lat": 45.0, "lon": 7.5}}),
        _rec("fuori", {"gps": {"lat": 10.0, "lon": 7.5}}),
        _rec("senza", {"testo": "x"}, tipo="messaggio"),
    ])
    c.chiudi()
    d = Caso.apri(tmp_path / "gf.caso")
    res = d.query({"geo": {"lat_min": 44.0, "lat_max": 46.0, "lon_min": 7.0, "lon_max": 8.0}})
    assert {r["id"] for r in res} == {"dentro"}


# --- migrazione: caso creato prima di lat/lon -----------------------------
def test_migrazione_aggiunge_lat_lon_su_caso_vecchio(tmp_path):
    os.makedirs(tmp_path / "old.caso")
    con = sqlite3.connect(os.path.join(str(tmp_path / "old.caso"), "caso.sqlite"))
    con.executescript("""
        CREATE TABLE record(rid INTEGER PRIMARY KEY, id TEXT, evidenza_id TEXT, voce_id TEXT,
            tipo_record TEXT, estrattore TEXT, derivato INTEGER, data TEXT, provenienza_json TEXT,
            dati_json TEXT, testo_cerca TEXT);
        CREATE TABLE voci(id TEXT PRIMARY KEY, evidenza_id TEXT, cancellato INTEGER);
        CREATE TABLE evidenze(id TEXT PRIMARY KEY, percorso TEXT);
        CREATE TABLE caso(nome TEXT, creato TEXT, versione_app TEXT, note TEXT);
    """)
    con.commit()
    con.close()
    d = Caso.apri(tmp_path / "old.caso")
    cols = {r[1] for r in d._con.execute("PRAGMA table_info(record)")}
    assert {"lat", "lon"} <= cols
    # e un nuovo INSERT popola le colonne migrate
    d.aggiungi_record([_rec("p1", {"gps": {"lat": 45.0, "lon": 7.0}})])
    lat, lon = d._con.execute("SELECT lat, lon FROM record WHERE id='p1'").fetchone()
    assert (lat, lon) == (45.0, 7.0)
    d.chiudi()
