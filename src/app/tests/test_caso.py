import pytest

from app.motore.caso import Caso
from app.motore.modello import Record, Voce, Evidenza


def _rec(tipo, testo):
    return Record(id=f"r:{testo}", evidenza_id="E1", tipo_record=tipo, estrattore="x",
                  dati={"testo": testo})


def _ev(eid):
    return Evidenza(id=eid, percorso="/p", formato="EWF", gestito=True, adattatore="ewf")


def _voce(eid, perc):
    return Voce(id=f"{eid}:{perc}", evidenza_id=eid, percorso=perc, tipo="file")


def test_salva_riapri_ritrova(tmp_path):
    c = Caso.crea(tmp_path / "x.caso", "x"); c.aggiungi_record([_rec("messaggio", "ciao mondo")]); c.chiudi()
    d = Caso.apri(tmp_path / "x.caso")
    assert len(d.query(filtri={"tipo_record": "messaggio"}, testo=None)) == 1


def test_ricerca_testo(tmp_path):
    c = Caso.crea(tmp_path / "x.caso", "x"); c.aggiungi_record([_rec("messaggio", "appuntamento al porto")]); c.chiudi()
    assert Caso.apri(tmp_path / "x.caso").query(None, testo="porto")


def test_fallback_like_senza_fts(monkeypatch, tmp_path):
    monkeypatch.setattr("app.motore.caso._ha_fts5", lambda con: False)
    c = Caso.crea(tmp_path / "x.caso", "x"); c.aggiungi_record([_rec("messaggio", "parola")]); c.chiudi()
    assert Caso.apri(tmp_path / "x.caso").query(None, testo="parola")


def test_aggiungi_voci_ed_evidenza(tmp_path):
    c = Caso.crea(tmp_path / "x.caso", "x")
    c.aggiungi_evidenza(_ev("E1")); c.aggiungi_voci([_voce("E1", "a/b.db")]); c.chiudi()
    d = Caso.apri(tmp_path / "x.caso")
    assert d.conta("evidenze") == 1 and d.conta("voci") == 1


def test_rinomina_caso(tmp_path):
    c = Caso.crea(tmp_path / "x.caso", "vecchio nome"); c.rinomina("nuovo nome"); c.chiudi()
    assert Caso.apri(tmp_path / "x.caso").leggi_caso_meta()["nome"] == "nuovo nome"


def test_copertura(tmp_path):
    c = Caso.crea(tmp_path / "x.caso", "x")
    c.copertura({"testo": {"ok": 3, "errori": 1, "saltati": 0}}); c.chiudi()
    assert Caso.apri(tmp_path / "x.caso").conta("copertura") == 1


def test_conta_tipi_e_query_per_lista(tmp_path):
    c = Caso.crea(tmp_path / "x.caso", "x")
    c.aggiungi_record([_rec("messaggio", "a"), _rec("messaggio", "b"), _rec("chiamata", "c"),
                       _rec("win_eventi_log", "d")])
    c.chiudi()
    d = Caso.apri(tmp_path / "x.caso")
    assert d.conta_tipi() == {"messaggio": 2, "chiamata": 1, "win_eventi_log": 1}
    righe = d.query(filtri={"tipi": ["messaggio", "chiamata"]})          # una "categoria" = più tipi
    assert len(righe) == 3 and {r["tipo_record"] for r in righe} == {"messaggio", "chiamata"}


def _email(rid, n_all):
    return Record(id=rid, evidenza_id="E1", tipo_record="email", estrattore="email",
                  dati={"oggetto": "o", "n_allegati": n_all,
                        "allegati": [{"nome": "a.zip", "idx": 0}] if n_all else None})


def test_query_limite(tmp_path):
    """Un FFS completo produce decine di migliaia di record: la query accetta un LIMIT per non
    caricarli tutti nella tabella (altrimenti il webview crolla, come con l'albero)."""
    c = Caso.crea(tmp_path / "x.caso", "x")
    c.aggiungi_record([_rec("messaggio", f"m{i}") for i in range(10)])
    c.chiudi()
    d = Caso.apri(tmp_path / "x.caso")
    assert len(d.query(limite=3)) == 3
    assert len(d.query()) == 10          # senza limite: tutti


def _msg(rid, da_me, media=None):
    """Messaggio di chat: `da_me` (bool) = direzione; `media` (path) = allegato multimediale."""
    d = {"app": "WhatsApp", "interlocutore": "X", "testo": "t", "da_me": da_me}
    if media:
        d["media"], d["media_tipo"] = media, "immagine"
    return Record(id=rid, evidenza_id="E1", tipo_record="messaggio", estrattore="db_app", dati=d)


def _chiamata(rid, direzione):
    return Record(id=rid, evidenza_id="E1", tipo_record="chiamata", estrattore="db_app",
                  dati={"numero": "123", "direzione": direzione, "durata_s": 10})


def test_filtro_allegati_o_media(tmp_path):
    """Casella unica 'allegati/media': email con n_allegati>0 OPPURE chat con un `media` (foto/video/…)."""
    c = Caso.crea(tmp_path / "x.caso", "x")
    c.aggiungi_record([_email("e_no", 0), _email("e_si", 2),
                       _msg("m_media", True, media="IMG/x.jpg"), _msg("m_plain", True)])
    c.chiudi()
    d = Caso.apri(tmp_path / "x.caso")
    assert {r["id"] for r in d.query(filtri={"con_allegati_media": True})} == {"e_si", "m_media"}


def test_filtro_direzione(tmp_path):
    """Direzione semantica su dati eterogenei: messaggi (`da_me` bool) + chiamate (`direzione` str).
    Inviati = da_me OR uscente; Ricevuti = non-da_me OR entrante; Perse = chiamate perse."""
    c = Caso.crea(tmp_path / "x.caso", "x")
    c.aggiungi_record([_msg("m_inv", True), _msg("m_ric", False),
                       _chiamata("c_usc", "uscente"), _chiamata("c_ent", "entrante"),
                       _chiamata("c_persa", "persa")])
    c.chiudi()
    d = Caso.apri(tmp_path / "x.caso")
    assert {r["id"] for r in d.query({"direzione": "inviati"})} == {"m_inv", "c_usc"}
    assert {r["id"] for r in d.query({"direzione": "ricevuti"})} == {"m_ric", "c_ent"}
    assert {r["id"] for r in d.query({"direzione": "perse"})} == {"c_persa"}


def test_filtro_direzione_media_fallback_senza_json(monkeypatch, tmp_path):
    """Senza JSON1 i due filtri degradano a LIKE sul JSON serializzato (`"da_me": true`,
    `"direzione": "persa"`, `"media": "..."`): best-effort, come app/interlocutore."""
    monkeypatch.setattr("app.motore.caso._ha_json", lambda con: False)
    c = Caso.crea(tmp_path / "x.caso", "x")
    c.aggiungi_record([_msg("m_inv", True), _msg("m_ric", False), _chiamata("c_persa", "persa"),
                       _msg("m_media", True, media="IMG/x.jpg"), _msg("m_plain", True)])
    c.chiudi()
    d = Caso.apri(tmp_path / "x.caso")
    assert d._json is False                                              # ramo LIKE attivo
    assert {r["id"] for r in d.query({"direzione": "inviati"})} == {"m_inv", "m_media", "m_plain"}
    assert {r["id"] for r in d.query({"direzione": "perse"})} == {"c_persa"}
    assert {r["id"] for r in d.query({"con_allegati_media": True})} == {"m_media"}


def test_crea_rifiuta_caso_esistente(tmp_path):
    """Creare un caso dove ne esiste già uno DEVE fallire: altrimenti i record si sommano a quelli vecchi."""
    import pytest
    Caso.crea(tmp_path / "x.caso", "x").chiudi()
    with pytest.raises(FileExistsError):
        Caso.crea(tmp_path / "x.caso", "x")


def test_conta_tipi_e_intervallo_per_evidenza(tmp_path):
    """I conteggi (pillole) e l'intervallo date si possono isolare su una sola evidenza."""
    c = Caso.crea(tmp_path / "x.caso", "x")
    c.aggiungi_record([
        Record(id="a1", evidenza_id="E1", tipo_record="messaggio", estrattore="x",
               data="2022-01-05T10:00:00Z", dati={}),
        Record(id="a2", evidenza_id="E1", tipo_record="messaggio", estrattore="x",
               data="2022-02-01T10:00:00Z", dati={}),
        Record(id="b1", evidenza_id="E2", tipo_record="win_eventi_log", estrattore="y",
               data="2019-05-05T10:00:00Z", dati={})])
    c.chiudi()
    d = Caso.apri(tmp_path / "x.caso")
    assert d.conta_tipi() == {"messaggio": 2, "win_eventi_log": 1}          # tutto il caso
    assert d.conta_tipi("E1") == {"messaggio": 2}                           # solo l'evidenza E1
    assert d.conta_tipi("E2") == {"win_eventi_log": 1}
    assert d.intervallo_date("E1") == ("2022-01-05T10:00:00Z", "2022-02-01T10:00:00Z")
    assert d.intervallo_date("E2") == ("2019-05-05T10:00:00Z", "2019-05-05T10:00:00Z")


def test_query_filtri_avanzati_data_app_interlocutore(tmp_path):
    """Filtri del punto 4: intervallo di date, app esatta, interlocutore/numero (OR su più campi)."""
    c = Caso.crea(tmp_path / "x.caso", "x")
    c.aggiungi_record([
        Record(id="m1", evidenza_id="E1", tipo_record="messaggio", estrattore="db_app",
               data="2022-01-05T10:00:00Z", dati={"app": "WhatsApp", "interlocutore": "Mario", "testo": "ciao"}),
        Record(id="m2", evidenza_id="E1", tipo_record="messaggio", estrattore="db_app",
               data="2022-06-01T10:00:00Z", dati={"app": "SMS", "interlocutore": "3391234567", "testo": "ok"}),
        Record(id="c1", evidenza_id="E1", tipo_record="chiamata", estrattore="db_app",
               data="2022-03-01T10:00:00Z", dati={"numero": "3391234567", "direzione": "uscente"})])
    c.chiudi()
    d = Caso.apri(tmp_path / "x.caso")
    assert {r["id"] for r in d.query({"data_da": "2022-02-01", "data_a": "2022-03-31"})} == {"c1"}  # estremi inclusi
    assert {r["id"] for r in d.query({"data_da": "2022-06-01"})} == {"m2"}
    assert {r["id"] for r in d.query({"app": "WhatsApp"})} == {"m1"}                                # app esatta
    assert {r["id"] for r in d.query({"interlocutore": "3391234567"})} == {"m2", "c1"}              # interlocutore O numero
    assert {r["id"] for r in d.query({"interlocutore": "mario"})} == {"m1"}                         # LIKE case-insensitive
    assert d.query({"app": "WhatsApp", "interlocutore": "3391234567"}) == []                        # i filtri si sommano (AND)
    assert d.app_distinte() == ["SMS", "WhatsApp"]


def test_evidenza_meta_roundtrip(tmp_path):
    c = Caso.crea(tmp_path / "x.caso", "x")
    ev = _ev("E1"); ev.meta = {"Modello": "iPhone12,1", "iOS": "16.1"}
    c.aggiungi_evidenza(ev); c.chiudi()
    e0 = Caso.apri(tmp_path / "x.caso").leggi_evidenze()[0]
    assert e0["meta"]["Modello"] == "iPhone12,1" and e0["meta"]["iOS"] == "16.1"


def test_leggi_voce_singola(tmp_path):
    """Riaprendo un caso enorme non si caricano tutte le voci (milioni): l'anteprima/apertura di un
    file risolve UNA voce per id dal DB. Voce assente -> None."""
    c = Caso.crea(tmp_path / "x.caso", "x")
    c.aggiungi_voci([_voce("E1", "a/b.jpg"), _voce("E1", "c/d.txt")])
    c.chiudi()
    d = Caso.apri(tmp_path / "x.caso")
    v = d.leggi_voce("E1:a/b.jpg")
    assert v is not None and v.percorso == "a/b.jpg" and v.evidenza_id == "E1"
    assert d.leggi_voce("E1:inesistente") is None


def _caso_con_record(tmp_path):
    c = Caso.crea(tmp_path / "rec.caso", "rec")
    c.aggiungi_record([
        Record(id="m1", evidenza_id="E1", tipo_record="messaggio", estrattore="db_app",
               data="2024-07-28T14:03:00Z", dati={"app": "WhatsApp", "interlocutore": "Mario", "testo": "ciao"}),
        Record(id="e1", evidenza_id="E1", tipo_record="email", estrattore="email",
               data="2024-07-28T09:00:00Z", dati={"oggetto": "o", "corpo": "testo"})])
    return c


def _caso_con_voci(tmp_path):
    c = Caso.crea(tmp_path / "voc.caso", "voc")
    c.aggiungi_voci([
        Voce(id="E1:cartellaX", evidenza_id="E1", percorso="cartellaX", tipo="cartella"),
        Voce(id="E1:buono.txt", evidenza_id="E1", percorso="buono.txt", tipo="file", utilita="utile"),
        Voce(id="E1:scarto.tmp", evidenza_id="E1", percorso="scarto.tmp", tipo="file", utilita="scartabile"),
        Voce(id="E1:ignoto.bin", evidenza_id="E1", percorso="ignoto.bin", tipo="file")])
    return c


def test_itera_record_coincide_con_query_filtri(tmp_path):
    caso = _caso_con_record(tmp_path)                    # 1 msg WhatsApp 2024-07-28 + 1 email
    assert list(caso.itera_record({"tipo_record": "messaggio"})) == caso.query({"tipo_record": "messaggio"})
    import types
    assert isinstance(caso.itera_record(), types.GeneratorType)


def test_itera_voci_filtri(tmp_path):
    caso = _caso_con_voci(tmp_path)                      # 1 cartella, 1 file 'utile', 1 'scartabile', 1 utilita=None
    perc = {v.percorso for v in caso.itera_voci(solo_file=True)}
    assert "cartellaX" not in perc                        # niente nodi-cartella
    su = {v.percorso for v in caso.itera_voci(solo_utili=True)}
    assert "scarto.tmp" not in su and "ignoto.bin" in su  # scartabile fuori, utilita None dentro


def test_leggi_evidenze_e_intervallo(tmp_path):
    c = Caso.crea(tmp_path / "x.caso", "x")
    c.aggiungi_evidenza(_ev("E1"))
    c.aggiungi_record([Record(id="r1", evidenza_id="E1", tipo_record="evento", estrattore="x",
                              data="2022-01-05T10:00:00Z", dati={}),
                       Record(id="r2", evidenza_id="E1", tipo_record="evento", estrattore="x",
                              data="2022-03-20T10:00:00Z", dati={})])
    c.chiudi()
    d = Caso.apri(tmp_path / "x.caso")
    assert [e["formato"] for e in d.leggi_evidenze()] == ["EWF"]
    assert d.intervallo_date() == ("2022-01-05T10:00:00Z", "2022-03-20T10:00:00Z")


# --- Lente «Cancellati» (L1/L2) -----------------------------------------------

@pytest.fixture
def caso_lente(tmp_path):
    """Store misto per la lente: una voce viva + una cancellata (L1); record di testo su
    entrambe, un record_cancellato (L2) su voce viva, e un record orfano (voce_id NULL)."""
    c = Caso.crea(tmp_path / "lente.caso", "lente")
    c.aggiungi_evidenza(_ev("E1"))
    c.aggiungi_voci([
        Voce(id="v_vivo", evidenza_id="E1", percorso="doc/vivo.txt", tipo="file"),
        Voce(id="v_canc", evidenza_id="E1", percorso="doc/canc.txt", tipo="file", cancellato=True)])
    c.aggiungi_record([
        Record(id="t_canc", evidenza_id="E1", tipo_record="testo", estrattore="estrai_testo",
               voce_id="v_canc", dati={"testo": "documento recuperato"}),
        Record(id="t_vivo", evidenza_id="E1", tipo_record="testo", estrattore="estrai_testo",
               voce_id="v_vivo", dati={"testo": "ciao"}),
        Record(id="rec_canc", evidenza_id="E1", tipo_record="record_cancellato", estrattore="cancellati",
               voce_id="v_vivo", dati={"tabella": "ZWAMESSAGE", "valori": [1, 2]}),
        Record(id="orfano", evidenza_id="E1", tipo_record="win_eventi_log", estrattore="plaso",
               voce_id=None, dati={"descrizione": "evento"})])
    return c


def test_solo_cancellati_include_L1_e_L2(caso_lente):
    ids = {r["id"] for r in caso_lente.query({"solo_cancellati": True})}
    assert ids == {"t_canc", "rec_canc"}        # L1 (testo da file cancellato) + L2 (record_cancellato)
    assert "t_vivo" not in ids


def test_colonna_cancellato_riflette_i_casi(caso_lente):
    per_id = {r["id"]: r["cancellato"] for r in caso_lente.query()}
    assert per_id["t_canc"] and per_id["rec_canc"]
    assert not per_id["t_vivo"]


def test_record_senza_voce_non_e_cancellato(caso_lente):
    per_id = {r["id"]: r["cancellato"] for r in caso_lente.query()}
    assert not per_id["orfano"]                  # voce_id NULL -> LEFT JOIN -> falsy, nessun errore


def test_query_invariata_piu_colonna(caso_lente):
    righe = caso_lente.query()
    assert {r["id"] for r in righe} == {"t_canc", "t_vivo", "rec_canc", "orfano"}  # stessi record
    assert "cancellato" in righe[0]              # unica chiave nuova


def test_itera_record_coincide_con_query(caso_lente):
    assert {r["id"] for r in caso_lente.itera_record()} == {r["id"] for r in caso_lente.query()}
    assert all("cancellato" in r for r in caso_lente.itera_record())


def test_ricerca_testo_con_join(caso_lente):
    # il ramo testo (FTS o LIKE) deve funzionare col JOIN attivo (rid qualificato)
    assert {r["id"] for r in caso_lente.query(testo="ciao")} == {"t_vivo"}


def test_solo_cancellati_si_combina(caso_lente):
    # solo_cancellati in AND con un filtro di tipo: solo i record_cancellato
    ids = {r["id"] for r in caso_lente.query({"solo_cancellati": True, "tipo_record": "record_cancellato"})}
    assert ids == {"rec_canc"}


def test_conta_cancellati(caso_lente):
    assert caso_lente.conta_cancellati() == 2                       # L1 + L2
    assert caso_lente.conta_cancellati("E1") == 2
    assert caso_lente.conta_cancellati("ALTRA") == 0


@pytest.fixture
def caso_lente_carv(tmp_path):
    """Caso con un file_carvato (L3, voce_id NULL) e un record orfano NON cancellato."""
    c = Caso.crea(tmp_path / "carv.caso", "carv")
    c.aggiungi_evidenza(_ev("E1"))
    c.aggiungi_record([
        Record(id="carv1", evidenza_id="E1", tipo_record="file_carvato", estrattore="carving",
               voce_id=None, provenienza={"percorso": "carvati/E1/f00000.jpg"},
               dati={"tipo": "immagine", "estensione": "jpg", "file": "carvati/E1/f00000.jpg"}),
        Record(id="orfano", evidenza_id="E1", tipo_record="win_eventi_log", estrattore="plaso",
               voce_id=None, dati={"descrizione": "evento"})])
    return c


def test_file_carvato_cancellato_ma_non_gli_altri_orfani(caso_lente_carv):
    per_id = {r["id"]: r["cancellato"] for r in caso_lente_carv.query()}
    assert per_id["carv1"]            # file_carvato -> cancellato
    assert not per_id["orfano"]       # altro record voce_id=None NON cancellato
    ids = {r["id"] for r in caso_lente_carv.query({"solo_cancellati": True})}
    assert "carv1" in ids
    assert caso_lente_carv.conta_cancellati() >= 1
