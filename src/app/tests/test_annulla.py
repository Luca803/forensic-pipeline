'''
Annullo cooperativo dell'estrazione: `Lavoro.annulla()` ferma il lavoro e lo segna "annullato";
`Facciata._conta` smette di consumare i record quando il Lavoro è annullato (così un passo lungo
come `media` su migliaia di immagini si ferma entro ~1 elemento).
'''
import time

from app.motore.lavoro import Lavoro
from app.motore.facciata import Facciata
from app.motore.modello import Record, Evidenza


def test_lavoro_annulla_ferma_e_segna_stato():
    visti = []

    def fn(lav):
        i = 0
        while not lav.annullato and i < 10_000_000:   # gira finché non lo annulli
            i += 1
        visti.append(i)

    lav = Lavoro(fn).avvia()
    time.sleep(0.02)
    lav.annulla()
    lav.attendi(2)
    assert lav.stato == "annullato"
    assert visti and visti[0] < 10_000_000            # fermato dall'annullo, non dal guard


def test_lavoro_finisce_normale_resta_finito():
    lav = Lavoro(lambda l: None).avvia().attendi(2)
    assert lav.stato == "finito"


def test_conta_si_ferma_quando_annullato():
    f = Facciata()
    lav = Lavoro(lambda l: None)                      # serve solo per il flag
    ev = Evidenza(id="E", percorso="/p", formato="X", gestito=True, adattatore="a")

    def gen():
        for i in range(100):
            if i == 2:
                lav.annulla()                         # annullo a metà flusso
            yield Record(id=f"r{i}", evidenza_id="E", tipo_record="x", estrattore="t", dati={})

    copertura = {}
    f._conta(copertura, "t", gen(), None, ev, lav)
    assert copertura["t"]["ok"] <= 3                  # non ha consumato tutti i 100 record
