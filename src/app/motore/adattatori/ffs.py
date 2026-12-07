'''
Adattatore per gli estratti del file system completo (FFS) in zip/tar.
Riusa `mobile_readers/estratto_fs.leggi_estratto`. Lettura byte via il contratto `apri_contesto`.
'''
from .base import Adattatore, registra
from ..modello import normalizza_voce
from .. import _percorsi

_percorsi.aggiungi_src()


class FfsAdattatore(Adattatore):
    nome = "ffs"
    formati = {"FFS (zip)", "FFS (tar)"}

    def inventario(self, evidenza, password=None, con_hash=True):
        import estratto_fs
        from classifica_utilita import applica_utilita
        _tipo, voci = estratto_fs.leggi_estratto(evidenza.percorso)
        applica_utilita(voci)
        return [normalizza_voce(d, evidenza.id) for d in voci]

    def contesto(self, evidenza, password=None):
        from contesti import apri_contesto
        return apri_contesto({"tipo": "archivio", "percorso": evidenza.percorso})


registra(FfsAdattatore())
