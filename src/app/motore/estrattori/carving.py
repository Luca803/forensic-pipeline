'''
Estrattore "carving" (L3): recupera per firma i file dallo spazio non allocato di un'immagine disco
e li emette come Record `file_carvato`. È a livello di evidenza (come `plaso`/`artefatti_win`) e usa
il PROCESSO ESTERNO `carving_runner` (blkls -> foremost). Nessun codice GPL integrato.

I byte dei file recuperati si salvano nella cartella del caso (`<caso>/carvati/<hash16>/fNNNNN.ext`)
così restano apribili/esportabili anche a caso riaperto. Se gli strumenti mancano, emette un Record
'errore' (nessun crash).
'''
import hashlib
import inspect
import os
import shutil

from .base import Estrattore, registra
from ..modello import Record
from .. import _percorsi

_percorsi.aggiungi_src()
import carving_runner  # noqa: E402
from forense_io import ev_dir_hash, log_forense, safe_tempdir  # noqa: E402

_log = log_forense("estrattori.carving")
_FORMATI_CONTENITORE_NON_RAW = {"VHD/VHDX", "VMDK", "QCOW", "LVM"}


def _apri(percorso):
    """Apre l'immagine (E01/raw) e ritorna l'oggetto immagine pytsk3 (per enumerare le partizioni)."""
    import comune
    try:
        img, _fs, _off = comune.apri_immagine(percorso)
        return img
    except Exception:
        import pytsk3
        return pytsk3.Img_Info(percorso)


def _partizioni(img):
    """Partizioni leggibili dell'immagine: [{offset, block_size, ...}]."""
    import comune
    return comune.partizioni(img)


def _sha256(percorso):
    h = hashlib.sha256()
    try:
        with open(percorso, "rb") as fh:
            for blk in iter(lambda: fh.read(65536), b""):
                h.update(blk)
        return h.hexdigest()
    except OSError:
        return None


def _chiama_estrai_non_allocato(percorso, offset, dest, block_size):
    fn = carving_runner.estrai_non_allocato
    try:
        params = inspect.signature(fn).parameters
        if "block_size" in params:
            return fn(percorso, offset, dest, block_size=block_size)
    except (TypeError, ValueError):
        pass
    return fn(percorso, offset, dest)


class CarvingEstrattore(Estrattore):
    nome = "carving"

    def applicabile(self, voce):
        return False            # a livello di evidenza, non per singola voce

    def _errore(self, evidenza, messaggio, suffisso="err"):
        return Record(id=f"{evidenza.id}#carving#{suffisso}", evidenza_id=evidenza.id, voce_id=None,
                      tipo_record="errore", estrattore="carving", dati={"errore": messaggio})

    def _salva(self, caso_dir, ev_id, n, f, artifacts_subdir=""):
        """Copia il file carvato in `<caso>/[<artifacts_subdir>/]carvati/<hash16>/fNNNNN.ext`
        e ritorna il percorso RELATIVO (con '/'). Rilancia `OSError` se la copia fallisce."""
        ext = (f.get("estensione") or "bin")
        cartella = ev_dir_hash(ev_id)
        prefisso = f"{artifacts_subdir.strip('/')}/" if artifacts_subdir else ""
        rel = f"{prefisso}carvati/{cartella}/f{n:05}.{ext}"
        if caso_dir:
            dest = os.path.join(caso_dir, *rel.split("/"))
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            shutil.copyfile(f["percorso"], dest)
        return rel

    def _record(self, evidenza, part, f, rel):
        return Record(
            id=f"{evidenza.id}#carving#{rel}", evidenza_id=evidenza.id, voce_id=None,
            tipo_record="file_carvato", estrattore="carving", data=None,
            provenienza={"partizione": part.get("offset", 0), "percorso": rel},
            dati={"tipo": f.get("tipo"), "estensione": f.get("estensione"),
                  "dimensione": f.get("dimensione"), "hash": _sha256(f.get("percorso")),
                  "firma": f.get("estensione"), "file": rel, "possibile_falso_positivo": True})

    def estrai(self, evidenza, adattatore=None, password=None, caso_dir=None,
               tetto=carving_runner.TETTO, annullato=None, artifacts_subdir=""):
        if carving_runner.disponibilita() is None:
            yield self._errore(evidenza, "carving non disponibile: servono TSK (blkls) e foremost "
                                         "(binario locale, anche dentro l'immagine Docker del progetto).")
            return
        if getattr(evidenza, "cifrato", False):     # blkls (CLI su percorso) non vede il volume DECIFRATO
            yield self._errore(evidenza, "carving non ancora supportato sulle evidenze cifrate: il non "
                                         "allocato va letto dal volume DECIFRATO, non accessibile a blkls "
                                         "via percorso. (Supporto pieno: incremento successivo.)")
            return
        if getattr(evidenza, "formato", None) in _FORMATI_CONTENITORE_NON_RAW:
            yield self._errore(evidenza, f"carving via blkls non supportato sul contenitore {evidenza.formato} "
                                         "(richiede immagine E01 o raw).")
            return

        img = None
        partizioni = None
        try:
            if adattatore is not None and evidenza.adattatore == "ewf" and hasattr(adattatore, "fs_tsk"):
                res = adattatore.fs_tsk(evidenza, password)
                if res:
                    img, partizioni = res
            if img is None:
                img = _apri(evidenza.percorso)
        except Exception as e:                      # immagine cifrata/illeggibile da TSK via percorso
            yield self._errore(evidenza, f"immagine non apribile per il carving (cifrata o formato non "
                                         f"leggibile da TSK via percorso): {type(e).__name__}: {e}")
            return
        if img is None:
            yield self._errore(evidenza, "immagine non apribile per il carving.")
            return

        n = 0
        try:
            if partizioni is None:
                partizioni = _partizioni(img)
            with safe_tempdir(prefix="carving_") as d:
                for pi, part in enumerate(partizioni):
                    if n >= tetto or (annullato is not None and annullato()):
                        break
                    unalloc = os.path.join(d, f"unalloc_{pi}.raw")
                    out_dir = os.path.join(d, f"carve_{pi}")        # NUOVA: foremost non sovrascrive
                    try:
                        bs = part.get("block_size", 512)
                        if not _chiama_estrai_non_allocato(evidenza.percorso, part.get("offset", 0), unalloc, bs):
                            continue
                        for f in carving_runner.carva(unalloc, out_dir, carving_runner.TIPI, tetto - n):
                            if annullato is not None and annullato():
                                break
                            try:
                                rel = self._salva(caso_dir, evidenza.id, n, f, artifacts_subdir=artifacts_subdir)
                            except OSError as e:
                                _log.warning("copia file carvato fallita (%s): %s", f.get("percorso"), e)
                                yield self._errore(evidenza, f"copia file carvato fallita: {e}", suffisso=f"save{n}")
                                n += 1
                                continue
                            yield self._record(evidenza, part, f, rel)
                            n += 1
                            if n >= tetto:
                                break
                    except Exception as e:                          # una partizione illeggibile non aborta le altre
                        _log.warning("carving partizione %s fallito: %s", part.get("offset", 0), e)
                        yield self._errore(evidenza, f"carving partizione {part.get('offset', 0)}: "
                                                     f"{type(e).__name__}: {e}",
                                           suffisso=f"part{part.get('offset', 0)}")
                        continue
        finally:
            try:
                img.close()
            except Exception as e:
                _log.debug("errore chiusura immagine carving: %s", e)


registra(CarvingEstrattore())
