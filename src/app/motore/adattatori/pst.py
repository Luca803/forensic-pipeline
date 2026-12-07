'''
Adattatore per gli archivi di posta PST/OST (Outlook). Riusa `email_readers/pst_reader.leggi_pst`.
L'inventario è l'albero delle cartelle/messaggi; i messaggi veri diventano Record in estrazione
(la façade, per un'evidenza PST, li ricava da leggi_pst).
'''
from .base import Adattatore, registra
from ..modello import normalizza_voce
from .. import _percorsi

_percorsi.aggiungi_src()


class PstAdattatore(Adattatore):
    nome = "pst"
    formati = {"PST/OST"}

    def inventario(self, evidenza, password=None, con_hash=True):
        import pst_reader
        voci, _messaggi = pst_reader.leggi_pst(evidenza.percorso)
        return [normalizza_voce(d, evidenza.id) for d in voci]


registra(PstAdattatore())
