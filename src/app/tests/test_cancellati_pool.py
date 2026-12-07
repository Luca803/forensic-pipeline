'''
F2 (ProcessPool) - Carving dei record cancellati parallelizzato su piu' DB.

Il carving SQLite e' Python puro (GIL-bound): i thread non darebbero speedup, i PROCESSI si'.
`carva_db(byte)` e' la funzione PURA e picklable (byte -> record gia' puliti) affidata ai worker;
`estrai_in_pool(voci, ctx, ev, workers=N)` legge i byte nel processo PADRE (serve il contesto, non
picklable) e distribuisce il carving a un ProcessPoolExecutor, restituendo `(voce, [Record])` per ogni
DB completato. Parita' col percorso seriale (`estrai`) garantita; con workers<=1 ricade sul seriale.
'''
import pickle
import sqlite3

from app.motore.estrattori.cancellati import carva_db, CancellatiEstrattore
from app.motore.modello import Evidenza, Voce
from app.motore import _percorsi

_percorsi.aggiungi_src()
from sqlite_cancellati import record_cancellati  # noqa: E402

_EV = Evidenza(id="E", percorso="/ev", formato="test")


def _db_bytes(path, prefix="nota"):
    con = sqlite3.connect(path)
    con.execute("PRAGMA secure_delete=OFF")
    con.execute("CREATE TABLE note(id INTEGER, testo TEXT)")
    con.executemany("INSERT INTO note VALUES (?, ?)",
                    [(i, f"{prefix} numero {i} con contenuto abbastanza lungo da occupare spazio")
                     for i in range(1000)])
    con.commit()
    con.execute("DELETE FROM note WHERE id < 950")      # libera pagine intere -> cancellati recuperabili
    con.commit(); con.close()
    with open(path, "rb") as f:
        return f.read()


def _voce(path, vid):
    return Voce(id=vid, evidenza_id="E", percorso=str(path),
                sorgente={"tipo": "file", "path": str(path)})


def test_carva_db_pura_e_picklable(tmp_path):
    dati = _db_bytes(tmp_path / "note.db")
    puliti = carva_db(dati)
    assert puliti, "nessun record carvato"
    assert all("confidenza" in d for d in puliti)
    assert len(puliti) == len(record_cancellati(dati, {"note": 2}))   # parita' col riferimento
    assert pickle.loads(pickle.dumps(puliti)) == puliti               # requisito del ProcessPool


def test_pool_parita_col_seriale(tmp_path):
    est = CancellatiEstrattore()
    voci = []
    for nome, vid in [("a.db", "E:1"), ("b.db", "E:2"), ("c.db", "E:3")]:
        _db_bytes(tmp_path / nome, prefix=vid)
        voci.append(_voce(tmp_path / nome, vid))

    seriale = {v.id: list(est.estrai([v], {}, _EV)) for v in voci}
    pool = {v.id: recs for v, recs in est.estrai_in_pool(voci, {}, _EV, workers=3)}

    assert set(pool) == set(seriale) == {"E:1", "E:2", "E:3"}
    for vid in seriale:
        assert len(pool[vid]) == len(seriale[vid]) > 0
        assert all(r.tipo_record == "record_cancellato" and r.voce_id == vid for r in pool[vid])
        assert all("confidenza" in r.dati for r in pool[vid])
        assert all(r.id == f"{vid}#canc{i}" for i, r in enumerate(pool[vid], 1))


def test_pool_un_worker_ricade_sul_seriale(tmp_path):
    est = CancellatiEstrattore()
    _db_bytes(tmp_path / "a.db")
    out = list(est.estrai_in_pool([_voce(tmp_path / "a.db", "E:1")], {}, _EV, workers=1))
    assert len(out) == 1 and out[0][0].id == "E:1" and out[0][1]


def test_pool_salta_telemetria_e_segnala_letture_fallite(tmp_path):
    est = CancellatiEstrattore()
    _db_bytes(tmp_path / "msgstore.db")
    buona = _voce(tmp_path / "msgstore.db", "E:1")
    tele = _voce(tmp_path / "google_app_measurement_local.db", "E:2")   # deny-list
    rotta = _voce(tmp_path / "assente.db", "E:3")                       # file inesistente -> errore lettura
    res = {v.id: recs for v, recs in est.estrai_in_pool([buona, tele, rotta], {}, _EV, workers=2)}
    assert "E:2" not in res                                              # telemetria saltata a monte
    assert res["E:1"] and all(r.tipo_record == "record_cancellato" for r in res["E:1"])
    assert res["E:3"] and res["E:3"][0].tipo_record == "errore"         # lettura fallita -> record errore
