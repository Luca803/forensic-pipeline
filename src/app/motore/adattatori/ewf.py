'''
Adattatore per le immagini EWF (E01). Riusa `e01_readers.e01_reader.inventario_e01`.
Per gli artefatti Windows espone il file system TSK via `comune.apri_tutte` (apre l'E01 con pyewf).
Il contesto per la lettura byte costruisce il ctx atteso dall'apritore "e01" (img + cache fs per offset).
'''
import inspect

from .base import Adattatore, registra
from ..modello import normalizza_voce
from .. import _percorsi

_percorsi.aggiungi_src()


class EwfAdattatore(Adattatore):
    nome = "ewf"
    formati = {"EWF"}

    def inventario(self, evidenza, password=None, con_hash=True, sniff_mime=True):
        import e01_reader
        # verifica=con_hash: l'hash di acquisizione si legge sempre (gratis, dall'header EWF),
        # ma la verifica d'integrita' (F0) rilegge l'intera immagine -> solo in modalita' hashing.
        kw = {"con_hash": con_hash, "verifica": con_hash}
        try:
            if "sniff_mime" in inspect.signature(e01_reader.inventario_e01).parameters:
                kw["sniff_mime"] = sniff_mime
        except (TypeError, ValueError):
            pass
        voci, meta = e01_reader.inventario_e01(evidenza.percorso, **kw)
        # Catena di custodia: porta l'hash di acquisizione (e l'esito della verifica, se fatta)
        # dentro l'evidenza, senza sovrascrivere i metadati gia' presenti (es. source_sha256).
        nuovi = {k: meta[k] for k in ("hash_evidenza", "integrita") if meta and k in meta}
        if nuovi:
            evidenza.meta = {**(evidenza.meta or {}), **nuovi}
        return [normalizza_voce(d, evidenza.id) for d in voci]

    def contesto(self, evidenza, password=None):
        import estrai_testo  # noqa: F401  (side-effect: registra l'apritore di byte "e01")
        from helpers import open_e01
        img = open_e01(evidenza.percorso)
        return {"img": img, "fs_per_offset": {}}, img.close

    def fs_tsk(self, evidenza, password=None):
        import comune
        return comune.apri_tutte(evidenza.percorso)


registra(EwfAdattatore())
