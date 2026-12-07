'''
Adattatore per i dischi via dfVFS (raw, VHD/VHDX, VMDK, QCOW, GPT, LVM, VSS, BitLocker/LUKS/APFS).
Riusa `disk_readers/dfvfs_reader.voci_da_immagine`. Per gli artefatti Windows espone anche il
file system TSK (`fs_tsk`): apre l'immagine via dfVFS (anche VHDX/VMDK/QCOW2/LVM/VSS e volumi
cifrati) adattando ogni volume a `pytsk3.Img_Info`, con fallback a raw `pytsk3.Img_Info`.
'''
from .base import Adattatore, registra
from ..modello import normalizza_voce
from .. import _percorsi

_percorsi.aggiungi_src()
from forense_io import log_forense  # noqa: E402

_log = log_forense("adattatori.dfvfs")


def _img_tsk_da_fileobject(fo):
    """Adatta un file-object dfVFS (volume in chiaro o decifrato) a pytsk3.Img_Info, così i parser
    degli artefatti (che vogliono un file system TSK) girano su qualunque contenitore/cifratura."""
    import pytsk3

    class _DfvfsImg(pytsk3.Img_Info):
        def __init__(self, fo):
            self._fo = fo
            self._size = fo.get_size()
            self._altri = []
            super().__init__(url="", type=pytsk3.TSK_IMG_TYPE_EXTERNAL)

        def registra_extra(self, altro_img):
            self._altri.append(altro_img)

        def close(self):
            for extra in self._altri:
                try:
                    extra.close()
                except Exception as e:
                    _log.debug("errore chiusura volume dfVFS extra: %s", e)
            self._altri.clear()
            if self._fo is not None:
                try:
                    self._fo.close()
                except Exception as e:
                    _log.debug("errore chiusura file-object dfVFS: %s", e)
                self._fo = None

        def read(self, offset, size):
            self._fo.seek(offset)
            return self._fo.read(size)

        def get_size(self):
            return self._size

    return _DfvfsImg(fo)


class DfvfsAdattatore(Adattatore):
    nome = "dfvfs"
    formati = {"VHD/VHDX", "VMDK", "QCOW", "GPT", "LVM",
               "BitLocker", "LUKS", "FileVault", "partizioni (raw)", "file system (raw)"}

    def inventario(self, evidenza, password=None, con_hash=True):
        import dfvfs_reader
        from classifica_utilita import applica_utilita
        _specs, voci = dfvfs_reader.voci_da_immagine(evidenza.percorso, password)
        applica_utilita(voci)
        return [normalizza_voce(d, evidenza.id) for d in voci]

    def contesto(self, evidenza, password=None):
        from contesti import apri_contesto
        return apri_contesto({"tipo": "dfvfs", "percorso": evidenza.percorso, "password": password})

    def fs_tsk(self, evidenza, password=None):
        import pytsk3
        import comune
        import dfvfs_reader
        from dfvfs.resolver import resolver
        from dfvfs.helpers import volume_scanner

        scanner = volume_scanner.VolumeScanner(mediator=dfvfs_reader.Mediatore(password))
        base_specs = scanner.GetBasePathSpecs(evidenza.percorso)
        img0 = None
        imgs_aperti = []
        partizioni = []
        try:
            for i, spec in enumerate(base_specs):
                target_spec = getattr(spec, "parent", None) or spec
                fo = resolver.Resolver.OpenFileObject(target_spec)
                img = _img_tsk_da_fileobject(fo)
                imgs_aperti.append(img)
                try:
                    fs = pytsk3.FS_Info(img)
                except OSError as e:
                    _log.debug("volume dfVFS %d non leggibile da TSK (es. APFS): %s", i, e)
                    imgs_aperti.pop()
                    img.close()
                    continue
                if img0 is None:
                    img0 = img
                else:
                    img0.registra_extra(img)
                bs = getattr(getattr(fs, "info", None), "block_size", None) or 512
                partizioni.append({
                    "offset": 0,
                    "dimensione": fo.get_size(),
                    "block_size": bs,
                    "fs": fs,
                    "descr": f"volume dfVFS {i} ({spec.type_indicator})",
                    "sistema": comune._ha_windows(fs),
                })
        except Exception:
            for img in imgs_aperti:
                try:
                    img.close()
                except Exception:
                    pass
            raise

        if not partizioni and not evidenza.cifrato:
            # Fallback per raw senza wrapper dfVFS leggibile da TSK sul parent
            img = pytsk3.Img_Info(evidenza.percorso)
            return img, comune.partizioni(img)
        return img0, partizioni


registra(DfvfsAdattatore())
