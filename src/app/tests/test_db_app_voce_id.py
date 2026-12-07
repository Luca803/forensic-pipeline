'''
F7 - Tracciabilita' `voce_id` sui record derivati da DB.

I record di messaggio/chiamata/contatto/posizione nascono dal parsing di un file-DB. Finora
`voce_id` veniva valorizzato SOLO quando il record portava un media risolvibile nell'estrazione;
altrimenti restava None, quindi dal record non si risaliva al file-DB sorgente e l'anteprima
on-demand (che usa `voce_id`) non li copriva.

`parsing_app` mette in ogni record la chiave `db` = `voce.percorso` del file sorgente
(parsing_app.py:1107,1135). Qui si fissa: `voce_id` di BASE = la Voce del file-DB sorgente;
un media risolvibile resta piu' specifico e ha la precedenza (per l'anteprima del media).
'''
from app.motore.estrattori.db_app import DbAppEstrattore
from app.motore.modello import Evidenza, Voce
from app.motore import _percorsi

_percorsi.aggiungi_src()
import parsing_app  # noqa: E402


def _esegui(monkeypatch, voci, records):
    monkeypatch.setattr(parsing_app, "analizza", lambda *a, **k: list(records))
    ev = Evidenza(id="E", percorso="x", formato="FFS", adattatore="ffs")
    return list(DbAppEstrattore().estrai(voci, None, ev))


def test_voce_id_risale_al_db_sorgente(monkeypatch):
    # un messaggio SENZA media: prima restava voce_id=None; ora punta alla Voce del DB sorgente
    v_db = Voce(id="E:1", evidenza_id="E", percorso="data/msgstore.db", sorgente={"k": 1})
    out = _esegui(monkeypatch, [v_db],
                  [{"artefatto": "messaggio", "db": "data/msgstore.db", "testo": "ciao"}])
    assert len(out) == 1
    assert out[0].voce_id == "E:1"


def test_media_risolvibile_ha_la_precedenza(monkeypatch):
    # un messaggio con media presente nell'estrazione: voce_id = Voce del MEDIA (piu' specifico)
    v_db = Voce(id="E:1", evidenza_id="E", percorso="data/msgstore.db", sorgente={"k": 1})
    v_media = Voce(id="E:2", evidenza_id="E", percorso="Media/IMG_0001.jpg", sorgente={"k": 2})
    out = _esegui(monkeypatch, [v_db, v_media],
                  [{"artefatto": "messaggio", "db": "data/msgstore.db", "media": "Media/IMG_0001.jpg"}])
    assert out[0].voce_id == "E:2"


def test_db_non_nell_estrazione_resta_senza_voce(monkeypatch):
    # se il DB sorgente non e' tra le voci, nessun aggancio inventato: voce_id resta None
    v_db = Voce(id="E:1", evidenza_id="E", percorso="data/msgstore.db", sorgente={"k": 1})
    out = _esegui(monkeypatch, [v_db],
                  [{"artefatto": "messaggio", "db": "data/altro_sconosciuto.db", "testo": "x"}])
    assert out[0].voce_id is None
