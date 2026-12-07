'''
A11 inc.3 - Apertura del CONTESTO di un'evidenza, per leggere i byte via sorgente_byte.
apri_contesto(spec) -> (ctx, chiudi): ctx è il dizionario di handle aperti che
sorgente_byte.leggi_byte() usa; chiudi() li rilascia. Modulo IMPORT-SAFE (nessun main),
con import pesanti fatti in modo pigro: lo usano sia l'estrazione testo sia i media.

Qui stanno gli apritori "complessi" (ab, ios_cifrato, dfvfs) e la registrazione dei
rispettivi lettori di byte. I leggeri (zip/tar/file) sono registrati in sorgente_byte;
l'apritore e01 (pyewf/pytsk3) lo gestisce estrai_testo, che ha già quelle librerie.

spec: {"tipo": archivio|ab|ios_cifrato|dfvfs, "percorso": <path>, "password": <opz>}
'''
import os
import sys

_COMMON_DIR = os.path.dirname(os.path.abspath(__file__))
if _COMMON_DIR not in sys.path:
    sys.path.insert(0, _COMMON_DIR)
from forense_io import FileSizeLimitError, get_max_file_bytes, log_forense, read_bounded
from sorgente_byte import registra_lettore

_log = log_forense("contesti")


# ---------- lettori di byte per le evidenze complesse (registrati all'import) ----------
def _leggi_ios_cifrato(s, ctx, n, max_bytes=None):
    """Decifra e restituisce i byte di un file del backup iOS cifrato (per dominio + percorso relativo)."""
    limit = get_max_file_bytes() if (n is None and max_bytes is None) else max_bytes
    dati = ctx["backup"].extract_file_as_bytes(s["relative_path"], domain_like=s.get("domain_like"))
    if n is not None:
        return dati[:n] if dati else dati
    if limit and limit > 0 and dati is not None and len(dati) > limit:
        raise FileSizeLimitError(f"file iOS cifrato oltre il limite di {limit} byte")
    return dati


def _leggi_dfvfs(s, ctx, n, max_bytes=None):
    """Naviga il file system dalla radice fino alla location e ne legge i byte (dfVFS).
    Si naviga per nome (gli stessi nomi usati per costruire la location): robusto e indipendente
    dalla forma interna del path spec."""
    from dfvfs.resolver import resolver
    limit = get_max_file_bytes() if (n is None and max_bytes is None) else max_bytes
    entry = resolver.Resolver.OpenFileEntry(ctx["base_specs"][s["spec_index"]])   # radice del file system
    for parte in s["location"].strip("/").split("/"):
        if not parte:
            continue
        trovato = next((sub for sub in entry.sub_file_entries if sub.name == parte), None)
        if trovato is None:
            raise ValueError(f"percorso dfvfs non trovato: {s['location']}")
        entry = trovato
    oggetto = entry.GetFileObject()
    if oggetto is None:
        raise ValueError(f"impossibile aprire file object dfvfs: {s['location']}")
    try:
        return oggetto.read(n) if n is not None else read_bounded(oggetto, limit)
    finally:
        try:
            oggetto.close()
        except Exception as e:
            _log.debug("errore chiusura file object dfVFS %r: %s", s.get("location"), e)


registra_lettore("ios_cifrato", _leggi_ios_cifrato)
registra_lettore("dfvfs", _leggi_dfvfs)


# ---------- Mediatore dfVFS: "prendi tutto" e sblocca con la password (non interattivo) ----------
def _mediatore_dfvfs(password):
    from dfvfs.helpers import volume_scanner
    from dfvfs.lib import errors

    class _Med(volume_scanner.VolumeScannerMediator):
        def __init__(self, pw):
            super().__init__()
            self.pw = pw

        def GetPartitionIdentifiers(self, c, ids): return ids
        def GetVolumeIdentifiers(self, c, ids): return ids
        def GetAPFSVolumeIdentifiers(self, c, ids): return ids
        def GetLVMVolumeIdentifiers(self, c, ids): return ids
        def GetVSSStoreIdentifiers(self, c, ids): return ids
        def GetVolumeSnapshotIdentifiers(self, c, ids): return ids

        def UnlockEncryptedVolume(self, scanner, c, nodo, cred):
            for t in ("password", "recovery_password"):
                if t in cred.CREDENTIALS:
                    try:
                        if scanner.Unlock(c, nodo.path_spec, t, self.pw):
                            return True
                    except errors.BackEndError as e:
                        _log.debug("sblocco volume dfVFS (%s) fallito: %s", t, e)
            return False

    return _Med(password)


# ---------- apertura del contesto ----------
def apri_contesto(spec):
    """Apre l'evidenza descritta da spec e restituisce (ctx, chiudi)."""
    tipo = spec["tipo"]
    perc = spec.get("percorso")
    if tipo in ("archivio", "zip", "tar"):
        import zipfile
        import tarfile
        if zipfile.is_zipfile(perc):
            z = zipfile.ZipFile(perc)
            return {"zip": z}, z.close
        t = tarfile.open(perc)
        return {"tar": t}, t.close
    if tipo == "ab":
        from android_ab import apri_ab
        _meta, tar = apri_ab(perc, spec.get("password"))
        return {"tar": tar}, tar.close
    if tipo == "ios_cifrato":
        from iphone_backup_decrypt import EncryptedBackup
        backup = EncryptedBackup(backup_directory=perc, passphrase=spec["password"])
        backup.test_decryption()

        def _chiudi_ios():
            for attr in ("_temporary_manifest_file", "_manifest_db_path"):
                p = getattr(backup, attr, None)
                if isinstance(p, str) and os.path.exists(p):
                    try:
                        os.unlink(p)
                    except OSError as e:
                        _log.debug("rimozione temp backup iOS %r: %s", p, e)

        return {"backup": backup}, _chiudi_ios
    if tipo == "dfvfs":
        from dfvfs.helpers import volume_scanner
        scanner = volume_scanner.VolumeScanner(mediator=_mediatore_dfvfs(spec.get("password")))
        base_specs = scanner.GetBasePathSpecs(perc)
        return {"base_specs": base_specs}, (lambda: None)
    raise ValueError(f"tipo di evidenza non gestito da contesti: {tipo!r}")
