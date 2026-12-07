'''
Parallelizzazione degli estrattori a byte: un lettore SERIALE (un solo `ctx` per evidenza,
non thread-safe) alimenta un pool di worker che fanno il lavoro pesante (OCR = sottoprocesso,
VLM = HTTP, PIL in C): quel lavoro sta FUORI dal GIL, quindi i thread danno speedup reale.

`mappa_ordinata` restituisce i risultati NELL'ORDINE di input, con una finestra che limita
quanti input si leggono in anticipo (memoria limitata sulle evidenze grandi). Modulo puro:
nessuna dipendenza da Record o da librerie forensi.
'''
import contextvars
import os
from collections import deque
from concurrent.futures import ThreadPoolExecutor

# etichette di "pesantezza" offerte nella UI (passo di estrazione)
PRESET = ("leggera", "bilanciata", "intensa", "massima")
_CAP_VLM = 2                      # il VLM (Ollama) serializza sul modello: pochi worker bastano


def thread_da_pesantezza(nome, cpu=None):
    """Traduce un preset di pesantezza nel numero di thread, sui core reali della macchina.
    `cpu` None -> os.cpu_count() (a sua volta può essere None in certi container -> 1)."""
    cpu = cpu or os.cpu_count() or 1
    if nome == "leggera":
        return 1
    if nome == "intensa":
        return max(1, cpu * 3 // 4)
    if nome == "massima":
        return cpu
    return max(1, cpu // 2)       # "bilanciata" (anche per nomi ignoti)


def worker_effettivi(workers, usa_vlm=False, cpu=None):
    """Worker effettivi di un estrattore: `workers` esplicito (>0) se dato, altrimenti il default
    'bilanciata'; con il VLM attivo il numero è capato (Ollama serializza). Sempre >= 1."""
    base = workers if (isinstance(workers, int) and workers > 0) else thread_da_pesantezza("bilanciata", cpu)
    return min(base, _CAP_VLM) if usa_vlm else base


def mappa_ordinata(sorgenti, lavora, workers, annullato=None, finestra=None):
    """Applica `lavora` agli elementi di `sorgenti` su `workers` thread, restituendo i risultati
    IN ORDINE di input, con al più `finestra` task in volo (default workers*2).

    sorgenti : iterabile PIGRO; consumato in SERIE qui (così la lettura byte dall'unico ctx
               resta a un solo thread).
    lavora   : funzione(elem) -> risultato, eseguita nei worker.
    workers  : numero di thread (coercito a >= 1).
    annullato: callable()->bool; se True smette di leggere/sottomettere e di restituire.
    finestra : massimo task in volo (default workers*2) -> backpressure.
    """
    workers = max(1, int(workers or 1))

    def _stop():
        return annullato is not None and annullato()

    # workers==1: ciclo seriale equivalente alla versione non parallela
    if workers == 1:
        for x in sorgenti:
            if _stop():
                return
            yield lavora(x)
        return

    if finestra is None:
        finestra = workers * 2
    finestra = max(workers, finestra)

    it = iter(sorgenti)
    coda = deque()
    esauriti = False
    ex = ThreadPoolExecutor(max_workers=workers)

    def _riempi():
        nonlocal esauriti
        while len(coda) < finestra and not esauriti and not _stop():
            try:
                x = next(it)
            except StopIteration:
                esauriti = True
                return
            coda.append(ex.submit(contextvars.copy_context().run, lavora, x))

    try:
        _riempi()
        while coda:
            risultato = coda.popleft().result()   # ordine di input; rilancia l'eccezione del worker
            yield risultato
            if _stop():
                break
            _riempi()
    finally:
        ex.shutdown(cancel_futures=True)
