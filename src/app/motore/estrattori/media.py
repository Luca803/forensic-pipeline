'''
Estrattore media (immagini): EXIF + pHash + OCR Tesseract + (opzionale) lettura VLM.
Riusa `interpreta_media.interpreta_una`. Il VLM (Ollama) è opzionale: `usa_vlm=False` di default,
così l'estrazione funziona anche senza il modello locale (solo OCR).

Parallelizzato (vedi `paralleli.mappa_ordinata`): un LETTORE SERIALE legge i byte dall'unico `ctx`
(non thread-safe), N worker fanno il lavoro pesante (OCR = sottoprocesso, VLM = HTTP: fuori dal GIL).
L'ordine dei Record resta quello delle voci; errori di lettura e di interpretazione sono isolati
per-voce (diventano un Record 'errore', l'estrazione prosegue).
'''
import inspect
import re

from .base import Estrattore, errore_record, registra
from ..modello import Record
from . import paralleli
from .. import _percorsi

_percorsi.aggiungi_src()

_RE_EXIF_DT = re.compile(r"^(\d{4}):(\d{2}):(\d{2})[ T](\d{2}:\d{2}:\d{2})")


def _data_exif_iso(rec):
    exif = rec.get("exif") or {}
    val = exif.get("DateTimeOriginal") or exif.get("DateTime")
    if not val:
        return None
    m = _RE_EXIF_DT.match(str(val).strip())
    if not m:
        return None
    return f"{m.group(1)}-{m.group(2)}-{m.group(3)}T{m.group(4)}"


class MediaEstrattore(Estrattore):
    nome = "media"

    def applicabile(self, voce):
        return bool(voce.sorgente and voce.categoria == "immagine")

    def estrai(self, voci, ctx, evidenza, usa_vlm=False, lang="ita+eng", workers=None,
               annullato=None, ocr=None, usa_ocr=True, max_bytes=None):
        import interpreta_media
        import ocr_motori
        from sorgente_byte import leggi_byte
        motore = ocr_motori.motore_ocr(ocr) if usa_ocr else None
        ocr_label = motore.nome if motore is not None else "disabled"
        ver = interpreta_media.versioni(usa_vlm, ocr_label)
        applicabili = [v for v in voci if self.applicabile(v)]

        def sorgenti():                     # SERIALE (thread chiamante): un solo ctx, byte in ordine
            for v in applicabili:
                try:
                    yield v, leggi_byte({"sorgente": v.sorgente}, ctx, max_bytes=max_bytes), None
                except Exception as e:      # lettura fallita: isola la voce, non fermare le altre
                    yield v, None, e

        accetta_usa_ocr = False
        try:
            params = inspect.signature(interpreta_media.interpreta_una).parameters
            accetta_usa_ocr = "usa_ocr" in params or any(
                p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()
            )
        except (TypeError, ValueError):
            pass

        def lavora(terna):                  # worker: lavoro pesante fuori dal GIL
            v, b, err = terna
            if err is not None:
                return errore_record(evidenza, v, "media", err, 0)
            try:
                kw_interp = {"ocr_motore": motore}
                if accetta_usa_ocr or not usa_ocr:
                    kw_interp["usa_ocr"] = usa_ocr
                rec = interpreta_media.interpreta_una(b, v.id, v.mime, usa_vlm, lang, ver, **kw_interp)
                if rec.get("errore"):
                    return Record(
                        id=f"{v.id}#media#err",
                        evidenza_id=evidenza.id,
                        voce_id=v.id,
                        tipo_record="errore",
                        estrattore="media",
                        provenienza={"percorso": v.percorso},
                        dati={"errore": rec["errore"], "percorso": v.percorso, **rec},
                    )
                if rec.get("saltato"):   # fallimento BENIGNO (non-immagine / formato non supportato)
                    return Record(
                        id=f"{v.id}#media#skip",
                        evidenza_id=evidenza.id,
                        voce_id=v.id,
                        tipo_record="saltato",
                        estrattore="media",
                        provenienza={"percorso": v.percorso},
                        dati={"saltato": rec["saltato"], "percorso": v.percorso, **rec},
                    )
                return Record(
                    id=f"{v.id}#media",
                    evidenza_id=evidenza.id,
                    voce_id=v.id,
                    tipo_record="media",
                    estrattore="media",
                    data=_data_exif_iso(rec),
                    provenienza={"percorso": v.percorso},
                    dati=rec,
                )
            except Exception as e:
                return errore_record(evidenza, v, "media", e, 0)

        # motore GPU (EasyOCR): la GPU serializza -> concorrenza fissa (1); altrimenti il preset
        gpu_cap = motore.concorrenza if motore is not None else None
        n_worker = gpu_cap or paralleli.worker_effettivi(workers, usa_vlm)
        yield from paralleli.mappa_ordinata(sorgenti(), lavora, n_worker, annullato)


registra(MediaEstrattore())
