'''
Adattatore per il backup Android "adb backup" (.ab). Riusa `mobile_readers/backup_android.voci_da_ab`
(decodifica intestazione + AES + zlib + tar). Estrazione via il contesto "ab", che ri-decodifica il file.
'''
from .base import Adattatore, registra
from ..modello import normalizza_voce
from .. import _percorsi

_percorsi.aggiungi_src()


class AndroidAbAdattatore(Adattatore):
    nome = "android_ab"
    formati = {"adb backup"}

    def inventario(self, evidenza, password=None, con_hash=True):
        import backup_android
        voci = backup_android.voci_da_ab(evidenza.percorso, password)
        return [normalizza_voce(d, evidenza.id) for d in voci]

    def contesto(self, evidenza, password=None):
        from contesti import apri_contesto
        return apri_contesto({"tipo": "ab", "percorso": evidenza.percorso, "password": password})


registra(AndroidAbAdattatore())
