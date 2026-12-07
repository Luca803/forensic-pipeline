'''
Adattatore per gli UFDR (Cellebrite): lo zip con report.xml + i file estratti.
Riusa `mobile_readers/ufdr.voci_dai_file`. (Gli artefatti già decodificati del report.xml
diventeranno Record in estrazione, Fase A successiva.)
'''
import zipfile

from .base import Adattatore, registra
from ..modello import normalizza_voce
from .. import _percorsi

_percorsi.aggiungi_src()


class UfdrAdattatore(Adattatore):
    nome = "ufdr"
    formati = {"UFDR"}

    def inventario(self, evidenza, password=None, con_hash=True):
        import ufdr
        from classifica_utilita import applica_utilita
        with zipfile.ZipFile(evidenza.percorso) as z:
            voci = ufdr.voci_dai_file(z)
        applica_utilita(voci)
        return [normalizza_voce(d, evidenza.id) for d in voci]

    def contesto(self, evidenza, password=None):
        from contesti import apri_contesto
        return apri_contesto({"tipo": "archivio", "percorso": evidenza.percorso})


registra(UfdrAdattatore())
