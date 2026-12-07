'''
Task 3/4 — export del caso in JSONL. Assemblatori di testo + documento_da_* (Task 3);
esporta_caso end-to-end (Task 4).
'''
from app.motore.esporta import documento_da_voce, documento_da_record, esporta_caso
from app.motore.modello import Voce, Record, Evidenza
from app.motore.caso import Caso


def test_documento_da_voce_5_chiavi_e_segni():
    v = Voce(id="e:foto/a.jpg", evidenza_id="e", percorso="foto/a.jpg", tipo="file",
             dimensione=2048, mime="image/jpeg", utilita="utile", cancellato=True)
    d = documento_da_voce(v, "Backup iPhone")
    assert set(d) == {"id", "tipo", "testo", "percorso", "metadati"}
    assert d["tipo"] == "file" and d["percorso"] == "foto/a.jpg"
    assert "a.jpg" in d["testo"] and "cancellat" in d["testo"].lower()
    assert d["metadati"]["mime"] == "image/jpeg" and d["metadati"]["evidenza"] == "Backup iPhone"


def test_documento_da_record_corpo_intero_e_fallback():
    lungo = "x" * 500
    msg = {"id": "r1", "tipo_record": "messaggio", "evidenza_id": "e", "voce_id": None,
           "estrattore": "db_app", "data": "2024-07-28T14:03:00Z",
           "provenienza_json": '{"tabella":"ZWAMESSAGE"}',
           "dati_json": '{"app":"WhatsApp","interlocutore":"Mario","da_me":false,"testo":"%s"}' % lungo}
    d = documento_da_record(msg, "Backup iPhone")
    assert lungo in d["testo"]                             # corpo INTERO, non troncato
    assert d["metadati"]["app"] == "WhatsApp" and d["tipo"] == "messaggio"
    ignoto = {"id": "r2", "tipo_record": "cosa_strana", "evidenza_id": "e", "voce_id": None,
              "estrattore": "x", "data": None, "provenienza_json": None,
              "dati_json": '{"campo":"valore"}'}
    d2 = documento_da_record(ignoto, "E")
    assert "campo" in d2["testo"] and "valore" in d2["testo"]   # fallback: nessun dato perso


def test_documento_da_record_json_rotto_non_crasha():
    r = {"id": "r3", "tipo_record": "messaggio", "evidenza_id": "e", "voce_id": None,
         "estrattore": "x", "data": None, "provenienza_json": "{non json", "dati_json": None}
    d = documento_da_record(r, "E")
    assert set(d) == {"id", "tipo", "testo", "percorso", "metadati"}   # emesso lo stesso


def test_documento_da_record_campi_mancanti_non_crasha():
    # messaggio senza 'testo' e senza 'data' (Review Focus: record senza i campi attesi)
    r = {"id": "r4", "tipo_record": "messaggio", "evidenza_id": "e", "voce_id": None,
         "estrattore": "db_app", "data": None, "provenienza_json": "{}",
         "dati_json": '{"app":"WhatsApp","interlocutore":"Mario"}'}
    d = documento_da_record(r, "E")
    assert "WhatsApp" in d["testo"] and "Mario" in d["testo"]   # contesto senza corpo, nessun errore


def test_documento_posizione_conserva_gps():
    # i parser salvano le coordinate in dati["gps"] (parsing_app.py:223-224), non top-level
    r = {"id": "p1", "tipo_record": "posizione", "evidenza_id": "e", "voce_id": None,
         "estrattore": "db_app", "data": "2024-07-28T14:03:00Z",
         "provenienza_json": '{"db":"var/mobile/cache_encryptedB.db"}',
         "dati_json": '{"artefatto":"posizione","gps":{"lat":45.1234,"lon":9.19},"data":"2024-07-28T14:03:00Z"}'}
    d = documento_da_record(r, "E")
    assert "45.1234" in d["testo"] and "9.19" in d["testo"]     # coordinate nel testo, non «?,?»


def test_documento_contatto_conserva_recapiti():
    r = {"id": "c1", "tipo_record": "contatto", "evidenza_id": "e", "voce_id": None,
         "estrattore": "db_app", "data": None, "provenienza_json": '{"db":"contacts2.db"}',
         "dati_json": '{"artefatto":"contatto","nome":"Mario Rossi","organizzazione":"ACME",'
                      '"recapiti":["+39333","m@x.it"]}'}
    d = documento_da_record(r, "E")
    assert "Mario Rossi" in d["testo"] and "+39333" in d["testo"] and "m@x.it" in d["testo"]


def test_documento_percorso_dalla_chiave_db():
    # db_app salva provenienza {"db": <path>}: il percorso top-level deve usarlo
    r = {"id": "m1", "tipo_record": "messaggio", "evidenza_id": "e", "voce_id": None,
         "estrattore": "db_app", "data": None, "provenienza_json": '{"db":"var/mobile/ChatStorage.sqlite"}',
         "dati_json": '{"app":"WhatsApp","interlocutore":"Mario","testo":"ciao"}'}
    d = documento_da_record(r, "E")
    assert d["percorso"] == "var/mobile/ChatStorage.sqlite"


def test_documento_record_metadato_cancellato():
    base = {"id": "r1", "tipo_record": "testo", "evidenza_id": "e", "voce_id": "v1",
            "estrattore": "estrai_testo", "data": None, "provenienza_json": None,
            "dati_json": '{"testo":"x"}'}
    assert documento_da_record({**base, "cancellato": 1}, "E")["metadati"]["cancellato"] is True
    assert documento_da_record({**base, "cancellato": 0}, "E")["metadati"]["cancellato"] is False
    assert documento_da_record(base, "E")["metadati"]["cancellato"] is False   # chiave assente -> False


def test_documento_record_file_carvato():
    # carving L3: l'export esistente deve già coprirlo (percorso da provenienza, cancellato dalla colonna)
    r = {"id": "c1", "tipo_record": "file_carvato", "evidenza_id": "E", "voce_id": None,
         "estrattore": "carving", "data": None,
         "provenienza_json": '{"partizione":0,"percorso":"carvati/E/f00001.pdf"}',
         "dati_json": '{"tipo":"documento","estensione":"pdf","file":"carvati/E/f00001.pdf"}',
         "cancellato": 1}
    d = documento_da_record(r, "Disco")
    assert d["percorso"] == "carvati/E/f00001.pdf"      # dalla provenienza
    assert d["metadati"]["cancellato"] is True
    assert d["metadati"]["tipo_record"] == "file_carvato"


def _caso_misto(tmp_path):
    c = Caso.crea(tmp_path / "misto.caso", "misto")
    c.aggiungi_evidenza(Evidenza(id="E1", percorso="/img", formato="EWF", gestito=True, adattatore="ewf"))
    c.aggiungi_voci([
        Voce(id="E1:doc/buono.txt", evidenza_id="E1", percorso="doc/buono.txt", tipo="file",
             dimensione=10, utilita="utile"),
        Voce(id="E1:tmp/scarto.tmp", evidenza_id="E1", percorso="tmp/scarto.tmp", tipo="file",
             dimensione=5, utilita="scartabile")])
    c.aggiungi_record([
        Record(id="m1", evidenza_id="E1", tipo_record="messaggio", estrattore="db_app",
               data="2024-07-28T14:03:00Z", dati={"app": "WhatsApp", "interlocutore": "Mario", "testo": "ciao"}),
        Record(id="e1", evidenza_id="E1", tipo_record="email", estrattore="email",
               data="2024-07-28T09:00:00Z", dati={"oggetto": "o", "corpo": "corpo mail"})])
    return c


def test_esporta_caso_bundle(tmp_path):
    caso = _caso_misto(tmp_path)        # 2 file (1 scartabile) + 1 messaggio + 1 email
    out = tmp_path / "bundle"
    man = esporta_caso(caso, str(out), struttura=True, contenuto=True)
    righe = (out / "documenti.jsonl").read_text(encoding="utf-8").splitlines()
    import json
    docs = [json.loads(r) for r in righe]
    assert all(set(d) == {"id", "tipo", "testo", "percorso", "metadati"} for d in docs)
    assert len(docs) == 2 + 2                              # 2 file struttura + 2 record contenuto
    assert (out / "albero.md").exists() and "manifest.json" in man["file"]
    assert man["conteggi"]["documenti_struttura"] == 2 and man["conteggi"]["documenti_contenuto"] == 2


def test_esporta_solo_struttura_e_solo_utili(tmp_path):
    caso = _caso_misto(tmp_path)
    out = tmp_path / "b2"
    esporta_caso(caso, str(out), struttura=True, contenuto=False, solo_utili=True)
    import json
    docs = [json.loads(r) for r in (out / "documenti.jsonl").read_text(encoding="utf-8").splitlines()]
    assert all(d["tipo"] == "file" for d in docs)          # niente contenuto
    assert len(docs) == 1                                  # lo scartabile è fuori


def test_esporta_solo_contenuto_albero_e_nota(tmp_path):
    caso = _caso_misto(tmp_path)
    out = tmp_path / "b4"
    esporta_caso(caso, str(out), struttura=False, contenuto=True)
    alb = (out / "albero.md").read_text(encoding="utf-8")
    assert "non inclusa" in alb.lower() and "buono.txt" not in alb   # nota, non l'albero completo


def test_esporta_caso_vuoto_e_sovrascrittura(tmp_path):
    caso = Caso.crea(str(tmp_path / "vuoto.caso"), "vuoto")
    out = tmp_path / "b3"; out.mkdir(); (out / "altro.txt").write_text("resta")
    man = esporta_caso(caso, str(out))
    assert (out / "documenti.jsonl").read_text() == ""     # bundle valido, vuoto
    assert man["conteggi"]["documenti_struttura"] == 0
    assert (out / "altro.txt").exists()                    # file estranei non toccati
