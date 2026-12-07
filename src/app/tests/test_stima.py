'''
Modello di costo per la stima dei tempi di estrazione (pre-stima + ETA live).
'''
from app.motore import stima
from app.motore.stima import stima_intervallo, tempo_umano, costo_passo


def test_stima_intervallo_somma_solo_i_selezionati_e_trova_il_dominante():
    conteggi = {"media": 21695, "db_app": 67, "cancellati": 852, "testo": 14480}
    lo, hi, dom = stima_intervallo(conteggi, {"db_app", "cancellati"})
    assert dom == "cancellati"            # 852×1.0 > 67×0.5: pesa di più
    assert 0 < lo <= hi
    # 'media' su 21k immagini domina e porta la stima alle ORE
    lo2, hi2, dom2 = stima_intervallo(conteggi, {"media", "db_app"})
    assert dom2 == "media" and hi2 > 3600


def test_stima_intervallo_estrattore_a_evidenza_costo_fisso():
    # plaso non ha un conteggio di voci (None), ma ha un costo fisso
    lo, hi, dom = stima_intervallo({"plaso": None}, {"plaso"})
    assert dom == "plaso" and hi >= lo > 0


def test_stima_intervallo_vuota():
    assert stima_intervallo({}, set()) == (0.0, 0.0, None)


def test_costo_passo_per_voce_e_fisso():
    assert costo_passo("db_app", 10) > 0
    assert costo_passo("media", 0) == 0          # nessuna voce -> nessun costo
    assert costo_passo("plaso") > 0              # fisso, indipendente dalle voci


def test_tempo_umano_scala():
    assert tempo_umano(45) == "45 s"
    assert tempo_umano(600) == "10 min"
    assert tempo_umano(5400 * 2) == "3,0 ore"
    assert tempo_umano(0) == "0 s"


# ---------- la stima tiene conto dei thread (pesantezza), restando un LIMITE SUPERIORE ----------
def test_speedup_mai_oltre_il_parallelismo_ideale():
    """Vincolo: lo speedup ASSUNTO non supera mai il numero di thread (altrimenti la stima
    scenderebbe sotto il tempo reale). È conservativo (efficienza < 100%) e 1.0 a 1 thread
    o per gli estrattori seriali."""
    assert stima._speedup("media", 1) == 1.0
    assert 1.0 < stima._speedup("media", 8) <= 8          # scala, ma non oltre l'ideale
    assert stima._speedup("media", 8) < 8                 # conservativo (efficienza < 100%)
    assert stima._speedup("db_app", 8) == 1.0             # estrattore seriale: nessuno speedup


def test_stima_scala_con_la_pesantezza_ma_resta_conservativa():
    """Più thread -> stima più bassa (media è parallela), ma MAI sotto costo_seriale/thread
    (così stima >= tempo reale)."""
    conteggi = {"media": 1000}
    _, hi1, _ = stima_intervallo(conteggi, {"media"}, workers=1)
    _, hi8, _ = stima_intervallo(conteggi, {"media"}, workers=8)
    assert hi8 < hi1                 # la pesantezza abbassa la stima
    assert hi8 > hi1 / 8            # ma non fino allo speedup ideale: resta un limite superiore


def test_stima_estrattori_seriali_non_scalano_coi_thread():
    """db_app/cancellati sono seriali (GIL): la stima non deve calare aumentando i thread."""
    conteggi = {"db_app": 1000}
    _, hi1, _ = stima_intervallo(conteggi, {"db_app"}, workers=1)
    _, hi8, _ = stima_intervallo(conteggi, {"db_app"}, workers=8)
    assert hi8 == hi1


def test_costo_passo_scala_coi_thread_per_media():
    """Il costo-passo (peso della barra) di media cala coi thread, ma non oltre l'ideale."""
    c1 = costo_passo("media", 1000, workers=1)
    c8 = costo_passo("media", 1000, workers=8)
    assert c1 / 8 < c8 < c1
    assert costo_passo("db_app", 1000, workers=8) == costo_passo("db_app", 1000, workers=1)
