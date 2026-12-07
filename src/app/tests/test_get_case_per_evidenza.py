'''
F12 - Cruscotto per-evidenza: aggregati gia' prodotti, ma non assemblati per evidenza.

`get_case` chiamava `conta_tipi()` senza argomento -> solo il totale globale del caso. I metodi di
`caso.py` (`conta_tipi`, `conta_cancellati`, `app_distinte`, `intervallo_date`) supportano gia' il
filtro `evidenza_id`. Qui si estende `EvidenceInfo` con gli aggregati per-evidenza e li si popola in
`get_case`, senza ri-estrazione: base per un cruscotto per dispositivo (conteggi, app, intervallo date).
'''
from app.motore.modello import Evidenza, Record
from tir_tes import ForensicsClient


def test_get_case_popola_aggregati_per_evidenza(tmp_path):
    client = ForensicsClient(tmp_path / "cases")
    info = client.create_case("Aggreg", case_id="agg-01")

    from app.motore.caso import Caso
    caso = Caso.apri(info.case_dir)
    try:
        caso.aggiungi_evidenza(Evidenza(id="EV1", percorso="/a", formato="FFS", gestito=True, adattatore="ffs"))
        caso.aggiungi_evidenza(Evidenza(id="EV2", percorso="/b", formato="EWF", gestito=True, adattatore="ewf"))
        caso.aggiungi_record([
            Record(id="EV1#m1", evidenza_id="EV1", tipo_record="messaggio", estrattore="db_app",
                   dati={"testo": "x", "app": "WhatsApp"}),
            Record(id="EV1#m2", evidenza_id="EV1", tipo_record="messaggio", estrattore="db_app",
                   dati={"testo": "y", "app": "WhatsApp"}),
            Record(id="EV2#e1", evidenza_id="EV2", tipo_record="win_eventi_log", estrattore="artefatti_win", dati={}),
            Record(id="EV2#e2", evidenza_id="EV2", tipo_record="win_eventi_log", estrattore="artefatti_win", dati={}),
            Record(id="EV2#e3", evidenza_id="EV2", tipo_record="win_eventi_log", estrattore="artefatti_win", dati={}),
            Record(id="EV2#c1", evidenza_id="EV2", tipo_record="record_cancellato", estrattore="cancellati", dati={}),
        ])
    finally:
        caso.chiudi()

    ci = client.get_case("agg-01")
    per_ev = {e.id: e for e in ci.evidence}

    assert per_ev["EV1"].record_count == 2
    assert per_ev["EV1"].record_counts_by_type == {"messaggio": 2}
    assert per_ev["EV1"].apps == ["WhatsApp"]
    assert per_ev["EV1"].deleted_count == 0

    assert per_ev["EV2"].record_count == 4
    assert per_ev["EV2"].record_counts_by_type == {"win_eventi_log": 3, "record_cancellato": 1}
    assert per_ev["EV2"].deleted_count == 1
    assert per_ev["EV2"].apps == []

    # il totale globale del caso resta la somma di tutto
    assert ci.record_counts_by_type == {"messaggio": 2, "win_eventi_log": 3, "record_cancellato": 1}
