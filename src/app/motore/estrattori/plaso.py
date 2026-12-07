'''
Estrattore "plaso": super-timeline dell'intera immagine con Plaso (log2timeline + psort), eseguito
come PROCESSO ESTERNO (Docker o binari locali, non nella .venv). È a livello di evidenza — come
`artefatti_win` — e si applica alle immagini disco (ewf/dfvfs). Riusa `common/plaso_runner`.

Se Plaso non è disponibile (niente Docker/immagine né binari) l'estrazione non fallisce: emette un
record 'errore' che spiega come installarlo.
'''
import os
import tempfile

from .base import Estrattore, registra
from ..modello import Record
from .. import _percorsi

_percorsi.aggiungi_src()


class PlasoEstrattore(Estrattore):
    nome = "plaso"

    def applicabile(self, voce):
        return False            # a livello di evidenza, non per singola voce

    def _errore(self, evidenza, messaggio):
        return Record(id=f"{evidenza.id}#plaso#err", evidenza_id=evidenza.id, voce_id=None,
                      tipo_record="errore", estrattore="plaso", dati={"errore": messaggio})

    def estrai(self, evidenza, adattatore=None, password=None, parsers=None, annullato=None):
        import plaso_runner
        from forense_io import safe_tempdir
        if annullato is not None and annullato():
            return
        if plaso_runner.disponibilita() is None:
            yield self._errore(evidenza, "Plaso non disponibile: serve Docker con l'immagine "
                                         "log2timeline/plaso, oppure log2timeline.py/psort.py nel PATH.")
            return
        with safe_tempdir(prefix="plaso_") as d:
            jsonl = plaso_runner.genera_timeline(os.path.realpath(evidenza.percorso), d, parsers=parsers)
            if not jsonl:
                yield self._errore(evidenza, "Plaso non ha prodotto una timeline "
                                             "(immagine illeggibile o esecuzione fallita).")
                return
            for i, e in enumerate(plaso_runner.eventi(jsonl)):
                if annullato is not None and annullato():
                    break
                yield Record(id=f"{evidenza.id}#plaso#{i}", evidenza_id=evidenza.id, voce_id=None,
                             tipo_record="evento_plaso", estrattore="plaso",
                             data=e.get("data"), provenienza={"parser": e.get("parser")}, dati=e)


registra(PlasoEstrattore())
