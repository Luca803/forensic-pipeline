'''
Test dell'astrazione di parallelizzazione `estrattori/paralleli.py`:
`mappa_ordinata` (pool a finestra: ordine, concorrenza reale, backpressure, annullo) e,
più avanti, il mapping di pesantezza. Test puri: nessun tesseract/ollama/Record.
'''
import threading
import time

import pytest

from app.motore.estrattori import paralleli


def test_ordine_preservato_con_durate_variabili():
    """I risultati escono nell'ordine di input anche se i worker finiscono in ordine diverso."""
    def lavora(x):
        time.sleep((7 - x % 5) / 1000)      # durate diverse -> fine fuori ordine
        return x * 10
    out = list(paralleli.mappa_ordinata(iter(range(20)), lavora, workers=4))
    assert out == [x * 10 for x in range(20)]


def test_concorrenza_reale_raggiunge_workers():
    """Con N worker, il picco di esecuzioni simultanee osservato è esattamente N (parallelismo vero)."""
    attivi = {"n": 0, "picco": 0}
    lock = threading.Lock()

    def lavora(x):
        with lock:
            attivi["n"] += 1
            attivi["picco"] = max(attivi["picco"], attivi["n"])
        time.sleep(0.02)
        with lock:
            attivi["n"] -= 1
        return x

    list(paralleli.mappa_ordinata(iter(range(40)), lavora, workers=4))
    assert attivi["picco"] == 4


def test_backpressure_non_tira_tutto_in_anticipo():
    """La finestra limita quanti input vengono letti in anticipo (memoria limitata su evidenze grandi)."""
    tirati = []

    def sorgenti():
        for x in range(100):
            tirati.append(x)
            yield x

    gen = paralleli.mappa_ordinata(sorgenti(), lambda x: x, workers=2, finestra=6)
    next(gen)                          # consuma UN solo risultato
    assert len(tirati) <= 8            # ~finestra, non ~100


def test_annullo_ferma_presto():
    """Se `annullato()` diventa vero, smette di leggere/restituire molto prima della fine."""
    stop = {"v": False}

    def lavora(x):
        if x == 3:
            stop["v"] = True
        time.sleep(0.005)
        return x

    out = list(paralleli.mappa_ordinata(iter(range(1000)), lavora, workers=2,
                                        annullato=lambda: stop["v"]))
    assert len(out) < 1000


def test_workers_uno_equivale_seriale():
    """workers=1 -> ciclo seriale, stesso output."""
    out = list(paralleli.mappa_ordinata(iter(range(10)), lambda x: x + 1, workers=1))
    assert out == list(range(1, 11))


def test_sorgenti_vuoto_nessun_errore():
    """Nessuna voce applicabile: zero risultati, nessun errore (Review Focus)."""
    assert list(paralleli.mappa_ordinata(iter([]), lambda x: x, workers=4)) == []


def test_eccezione_nel_lavora_si_propaga_senza_deadlock():
    """Un'eccezione non catturata in `lavora` si propaga al consumatore senza bloccare la coda
    (Review Focus: niente deadlock, il pool si chiude)."""
    def lavora(x):
        if x == 5:
            raise ValueError("bum")
        return x

    with pytest.raises(ValueError):
        list(paralleli.mappa_ordinata(iter(range(50)), lavora, workers=3))


# ---------- pesantezza -> numero di thread ----------
def test_preset_su_12_core():
    """Le 4 etichette su 12 core; nome ignoto -> come 'bilanciata'."""
    f = paralleli.thread_da_pesantezza
    assert (f("leggera", 12), f("bilanciata", 12), f("intensa", 12), f("massima", 12)) == (1, 6, 9, 12)
    assert f("ignoto", 12) == 6


def test_thread_cpu_none_non_crasha():
    """os.cpu_count() può restituire None (container): fallback a 1, niente crash (Review Focus)."""
    assert paralleli.thread_da_pesantezza("massima", None) >= 1


def test_worker_effettivi_default_e_cap_vlm():
    """Default = bilanciata; override esplicito rispettato; <=0 -> default; con VLM cap a 2 (Review Focus)."""
    assert paralleli.worker_effettivi(None, cpu=12) == 6      # default bilanciata
    assert paralleli.worker_effettivi(0, cpu=12) == 6         # <=0 -> default
    assert paralleli.worker_effettivi(10, cpu=12) == 10       # override esplicito
    assert paralleli.worker_effettivi(10, usa_vlm=True, cpu=12) == 2   # cap VLM
