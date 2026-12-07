'''
Adattatori per i backup iTunes/Finder (iOS), in chiaro e cifrati.
Chiaro: riusa `backup_itunes.voci_da_backup` (i file sono su disco, sorgente "file").
Cifrato: riusa `backup_itunes_cifrato.voci_da_backup_cifrato` con la password; estrazione via il
contesto "ios_cifrato".
'''
from .base import Adattatore, registra
from ..modello import normalizza_voce
from .. import _percorsi

_percorsi.aggiungi_src()


class IosAdattatore(Adattatore):
    nome = "ios"
    formati = {"backup iTunes"}

    def inventario(self, evidenza, password=None, con_hash=True):
        import backup_itunes
        voci = backup_itunes.voci_da_backup(evidenza.percorso)
        return [normalizza_voce(d, evidenza.id) for d in voci]

    def contesto(self, evidenza, password=None):
        # backup in chiaro: ogni voce ha sorgente {"tipo":"file","path":...}, nessun contesto da aprire
        return {}, lambda: None


class IosCifratoAdattatore(Adattatore):
    nome = "ios_cifrato"
    formati = set()        # riconosciuto come "backup iTunes" cifrato (vedi riconoscimento._itunes_cifrato)

    def inventario(self, evidenza, password=None, con_hash=True):
        import backup_itunes_cifrato
        voci = backup_itunes_cifrato.voci_da_backup_cifrato(evidenza.percorso, password)
        return [normalizza_voce(d, evidenza.id) for d in voci]

    def contesto(self, evidenza, password=None):
        from contesti import apri_contesto
        return apri_contesto({"tipo": "ios_cifrato", "percorso": evidenza.percorso, "password": password})


registra(IosAdattatore())
registra(IosCifratoAdattatore())
