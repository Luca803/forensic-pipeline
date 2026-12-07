'''
Estrattore di testo da documenti e contenitori (F7/F9). Riusa `estrai_testo.estrai`
(PDF via pypdf, testo via charset-normalizer, resto via Tika). Se Tika non è attivo,
`estrai` degrada marcando i record come non estratti (nessun crash).

Parallelizzato come `media` (vedi `paralleli.mappa_ordinata`): lettore SERIALE su un solo `ctx`
-> N worker. Gestisce l'avvio/arresto automatico di Tika quando necessario se `TIKA_SERVER_JAR`
è configurata. Errori di lettura/parsing isolati per-voce ed emessi come Record `errore`.
'''
from .base import Estrattore, errore_record, registra
from ..modello import Record
from . import paralleli
from .. import _percorsi

_percorsi.aggiungi_src()
from forense_io import log_forense  # noqa: E402

_log = log_forense("estrattori.testo")


def _serve_tika(voci):
    for v in voci:
        m = (v.mime or "").lower()
        if m and m != "application/pdf" and not m.startswith("text/"):
            return True
    return False


class TestoEstrattore(Estrattore):
    nome = "testo"

    def applicabile(self, voce):
        return bool(voce.sorgente and voce.mime and voce.categoria in ("documento", "contenitore"))

    def estrai(self, voci, ctx, evidenza, workers=None, annullato=None, max_bytes=None):
        import estrai_testo
        from sorgente_byte import leggi_byte
        applicabili = [v for v in voci if self.applicabile(v)]

        tika_proc = None
        if _serve_tika(applicabili):
            try:
                tika_proc = estrai_testo.avvia_tika()
            except Exception as e:
                _log.warning("avvio Tika fallito (Office/contenitori degradano): %s", e)

        def sorgenti():                     # SERIALE (thread chiamante): un solo ctx, byte in ordine
            for v in applicabili:
                try:
                    yield v, leggi_byte({"sorgente": v.sorgente}, ctx, max_bytes=max_bytes), None
                except Exception as e:
                    yield v, None, e

        def lavora(terna):                  # -> lista di Record (una voce può dare più record)
            v, b, err = terna
            if err is not None:
                return [errore_record(evidenza, v, "testo", err, 0)]
            try:
                inv = {"id": v.id, "percorso": v.percorso, "mime": v.mime,
                       "evidenza": evidenza.id, "hash": v.hash}
                out = []
                for idx, rec in enumerate(estrai_testo.estrai(inv, b)):
                    rid_base = rec.get("id") or f"{v.id}#testo#{idx}"
                    if idx > 0 and rid_base == f"{v.id}#tika:?":
                        rid_base = f"{v.id}#tika:{idx}"
                    if rec.get("errore") and not rec.get("testo"):
                        out.append(Record(
                            id=rid_base if "#err" in rid_base or idx == 0 else f"{rid_base}#err{idx}",
                            evidenza_id=evidenza.id,
                            voce_id=v.id,
                            tipo_record="errore",
                            estrattore="testo",
                            provenienza={"percorso": v.percorso},
                            dati=rec,
                        ))
                    else:
                        out.append(Record(
                            id=rid_base,
                            evidenza_id=evidenza.id,
                            voce_id=v.id,
                            tipo_record="testo",
                            estrattore="testo",
                            provenienza={"percorso": v.percorso},
                            dati=rec,
                        ))
                return out
            except Exception as e:
                return [errore_record(evidenza, v, "testo", e, 0)]

        n_worker = paralleli.worker_effettivi(workers)
        try:
            for blocco in paralleli.mappa_ordinata(sorgenti(), lavora, n_worker, annullato):
                yield from blocco               # appiattisce preservando l'ordine
        finally:
            if tika_proc is not None:
                estrai_testo.ferma_tika(tika_proc)


registra(TestoEstrattore())
