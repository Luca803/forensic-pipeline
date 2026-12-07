'''
F2 (parte sicura) - Carving cancellati: meno rumore, budget per-DB, confidenza.

Tre correzioni che NON riducono la copertura forense (si lascia invariato il default
`extract_deleted_sqlite`):
  (1) deny-list dei DB di pura telemetria/analytics (churn enorme, nessun dato probatorio)
      -> saltati dal carving dei cancellati;
  (2) budget per-DB (max record / byte / tempo) -> abortisce i DB patologici senza fermare il job;
  (3) confidenza [0,1] su ogni record carvato + scarto dei falsi positivi del byte-slide
      (record NON attribuiti a schema e senza testo sostanziale).
'''
import sqlite3

from app.motore.estrattori.cancellati import _db_rumore, CancellatiEstrattore
from app.motore.modello import Evidenza, Voce
from app.motore import _percorsi

_percorsi.aggiungi_src()
from sqlite_cancellati import record_cancellati, _confidenza, _testo_sostanziale  # noqa: E402


def _db_con_cancellati(path):
    con = sqlite3.connect(path)
    con.execute("PRAGMA secure_delete=OFF")
    con.execute("CREATE TABLE note(id INTEGER, testo TEXT)")
    con.executemany("INSERT INTO note VALUES (?, ?)",
                    [(i, f"nota numero {i} con contenuto abbastanza lungo da occupare spazio") for i in range(1000)])
    con.commit()
    con.execute("DELETE FROM note WHERE id < 950")     # libera pagine intere -> cancellati recuperabili
    con.commit()
    con.close()
    with open(path, "rb") as f:
        return f.read()


# (1) deny-list -----------------------------------------------------------
def test_denylist_riconosce_telemetria():
    assert _db_rumore("google_app_measurement_local.db")
    assert _db_rumore("app_firebase_analytics.db")
    assert not _db_rumore("msgstore.db")
    assert not _db_rumore("addressbook.sqlitedb")


def test_applicabile_salta_i_db_di_telemetria():
    est = CancellatiEstrattore()
    tele = Voce(id="E:1", evidenza_id="E", percorso="data/google_app_measurement_local.db", sorgente={"k": 1})
    msg = Voce(id="E:2", evidenza_id="E", percorso="data/msgstore.db", sorgente={"k": 1})
    assert est.applicabile(tele) is False
    assert est.applicabile(msg) is True


# (3) confidenza + scarto -------------------------------------------------
def test_confidenza_piu_alta_se_attribuito():
    valori = ["33312345", "messaggio di prova lungo"]
    c_attr = _confidenza(valori, "sms", None)
    c_none = _confidenza(valori, None, None)
    assert 0.0 <= c_none < c_attr <= 1.0


def test_testo_sostanziale_taglia_i_falsi_positivi():
    assert _testo_sostanziale(["questoeunlungotesto"])    # un testo >= 8 char
    assert _testo_sostanziale(["abc", "def"])             # due campi testuali
    assert not _testo_sostanziale(["abc", 1, None])       # un solo testo corto -> falso positivo


def test_record_carvati_portano_la_confidenza(tmp_path):
    dati = _db_con_cancellati(tmp_path / "note.db")
    recs = record_cancellati(dati, {"note": 2})
    assert recs, "nessun record recuperato"
    assert all("confidenza" in r for r in recs)
    attribuiti = [r for r in recs if r["tabella"] == "note"]
    assert attribuiti and all(r["confidenza"] >= 0.6 for r in attribuiti)


# (2) budget per-DB -------------------------------------------------------
def test_budget_max_record_tronca(tmp_path):
    dati = _db_con_cancellati(tmp_path / "note.db")
    pieno = record_cancellati(dati, {"note": 2})
    troncato = record_cancellati(dati, {"note": 2}, max_record=5)
    assert len(troncato) <= 5 < len(pieno)


def test_budget_timeout_zero_abortisce(tmp_path):
    dati = _db_con_cancellati(tmp_path / "note.db")
    assert record_cancellati(dati, {"note": 2}, timeout_s=0) == []
