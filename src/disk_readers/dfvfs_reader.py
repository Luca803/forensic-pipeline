'''
A8 - Lettore di dischi con dfVFS. dfVFS è il "motore che impila gli strati": data un'immagine,
riconosce da solo contenitore (E01/VMDK/VHDX/QCOW2/raw), tabella delle partizioni, volumi (LVM),
Shadow Copy (VSS) e cifratura (BitLocker/LUKS/APFS), e apre il file system in cima. A noi basta:
  1) dare l'immagine e, se cifrata, la password (ipotesi: fornita);
  2) camminare il file system e stampare l'albero.
È il contrario dell'approccio "a mano" degli E01 (pyewf + adattatore + pytsk3): un solo codice
copre quasi tutti i formati disco.
'''
import datetime
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "common"))
from albero import stampa_albero   # visualizzatore condiviso (src/common/albero.py)
from classifica_utilita import applica_utilita, conteggio_utilita   # A11
from forense_io import log_forense
import tempi   # serializzazione timestamp centralizzata (precisione sub-secondo)
from tipo_file import mime_e_categoria   # A11 inc.2: tipo vero dai byte (firma)
from dfvfs.helpers import volume_scanner
from dfvfs.lib import errors
from dfvfs.resolver import resolver

_log = log_forense("dfvfs_reader")

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
TEST_DATA_DIR = os.path.normpath(os.path.join(CURRENT_DIR, "..", "..", "test_data"))
OUTPUT_DIR = os.path.join(CURRENT_DIR, "output")

# Immagine da leggere e password (None se non cifrata). Esempi:
#   01_dischi/ntfs-fixed.vhdx, ext2.vmdk, ext2.qcow2, gpt.raw, lvm.raw, vss.raw
#   02_cifrati/bdetogo.raw (bde-TEST), luks1.raw (luksde-TEST), apfs_encrypted.dmg (apfs-TEST)
IMMAGINE = os.path.join(TEST_DATA_DIR, "02_cifrati", "bdetogo.raw")
PASSWORD = "bde-TEST"


class Mediatore(volume_scanner.VolumeScannerMediator):
    """
    Risponde alle domande di dfVFS durante la scansione SENZA interazione:
    - sceglie tutte le partizioni/volumi/snapshot trovati;
    - sblocca i volumi cifrati con la password fornita.
    """
    def __init__(self, password=None):
        super().__init__()
        self.password = password

    # "prendi tutto" invece di chiedere all'utente quali identificatori usare
    def GetPartitionIdentifiers(self, scan_context, identifiers): return identifiers
    def GetVolumeIdentifiers(self, scan_context, identifiers): return identifiers
    def GetAPFSVolumeIdentifiers(self, scan_context, identifiers): return identifiers
    def GetLVMVolumeIdentifiers(self, scan_context, identifiers): return identifiers
    def GetVSSStoreIdentifiers(self, scan_context, identifiers): return identifiers
    def GetVolumeSnapshotIdentifiers(self, scan_context, identifiers): return identifiers

    def UnlockEncryptedVolume(self, scanner, scan_context, locked_node, credentials):
        """Prova a sbloccare con la password nota (password o recovery_password)."""
        for tipo in ("password", "recovery_password"):
            if tipo in credentials.CREDENTIALS:
                try:
                    if scanner.Unlock(scan_context, locked_node.path_spec, tipo, self.password):
                        return True
                except errors.BackEndError as e:
                    _log.debug("sblocco volume dfVFS (%s) fallito: %s", tipo, e)
        return False


def _dfvfs_ts_iso(dt_val):
    """Converte un oggetto dfdatetime (o datetime/epoch) in stringa ISO-8601 UTC."""
    if dt_val is None:
        return None
    try:
        if hasattr(dt_val, "CopyToDateTimeStringISO8601"):
            s = dt_val.CopyToDateTimeStringISO8601()
            return s if s and s != "Not set" else None
        if hasattr(dt_val, "GetPlasoTimestamp"):
            ts = dt_val.GetPlasoTimestamp()
            if ts is not None:
                return tempi.da_unix(ts / 1_000_000)
        if isinstance(dt_val, datetime.datetime):
            return tempi.iso_utc(dt_val)
        if isinstance(dt_val, (int, float)):
            return tempi.da_unix(dt_val)
        if isinstance(dt_val, str) and dt_val:
            return dt_val
    except Exception as e:
        _log.debug("conversione timestamp dfVFS fallita (%r): %s", dt_val, e)
    return None


def _date_da_entry(entry):
    date = {}
    for attr, chiave in (
        ("modification_time", "modifica"),
        ("access_time", "accesso"),
        ("change_time", "cambio_metadati"),
        ("creation_time", "creazione"),
    ):
        try:
            val = getattr(entry, attr, None)
        except Exception:
            val = None
        iso = _dfvfs_ts_iso(val)
        if iso is not None:
            date[chiave] = iso
    return date


def _e_cancellato(entry):
    fn = getattr(entry, "IsAllocated", None)
    if callable(fn):
        try:
            return not bool(fn())
        except Exception:
            return False
    return False


def _chiave_visita(indice, entry, loc):
    spec_entry = getattr(entry, "path_spec", None)
    comp = getattr(spec_entry, "comparable", None)
    if comp is not None:
        return (indice, comp)
    ident = getattr(entry, "identifier", None)
    if ident is not None:
        return (indice, ident)
    return (indice, loc)


def voci_da_immagine(immagine, password=None, max_depth=256):
    """
    Scansiona l'immagine con dfVFS e restituisce (lista_specifiche, voci).
    Ogni voce: id univoco, percorso, tipo, dimensione, date MACB, cancellato.
    Protegge da cicli di directory (track visitati + max_depth) e chiude ogni file object.
    """
    scanner = volume_scanner.VolumeScanner(mediator=Mediatore(password))
    base_specs = scanner.GetBasePathSpecs(immagine)        # una per ogni file system trovato
    voci = []
    for indice, spec in enumerate(base_specs):
        prefisso = f"volume{indice}" if len(base_specs) > 1 else ""
        try:
            radice = resolver.Resolver.OpenFileEntry(spec)
        except Exception as e:
            _log.warning("apertura radice dfVFS volume %d fallita: %s", indice, e)
            continue
        if radice is None:
            continue
        visitati = set()
        pila = [(radice, prefisso, "", 0)]         # (entry, percorso_display, location, depth)
        while pila:
            entry, percorso, loc, depth = pila.pop()
            if depth >= max_depth:
                _log.warning("profondita' massima (%d) raggiunta in dfVFS su %s", max_depth, percorso)
                continue
            chiave = _chiave_visita(indice, entry, loc)
            if chiave in visitati:
                _log.warning("ciclo di directory rilevato in dfVFS su %s", percorso)
                continue
            visitati.add(chiave)

            try:
                figli = list(entry.sub_file_entries)
            except Exception as e:
                _log.warning("lettura sotto-voci dfVFS fallita su %s: %s", percorso, e)
                continue

            for sub in figli:
                nome = sub.name or "?"
                p = f"{percorso}/{nome}" if percorso else nome
                loc_sub = f"{loc}/{nome}"            # location dentro il fs, senza il prefisso di volume
                e_dir = sub.IsDirectory()
                dimensione = sub.size if sub.IsFile() else None
                cancellato = _e_cancellato(sub)
                ident = getattr(sub, "identifier", None)
                v = {
                    "id": f"vol{indice}:{ident if ident is not None else loc_sub}:{int(cancellato)}:{p}",
                    "percorso": p,
                    "tipo": "cartella" if e_dir else ("link" if sub.IsLink() else "file"),
                    "dimensione": dimensione,
                    "date": _date_da_entry(sub),
                    "cancellato": cancellato,
                    "spec_index": indice,
                }
                if sub.IsFile():
                    v["sorgente"] = {"tipo": "dfvfs", "spec_index": indice, "location": loc_sub}
                    if dimensione:
                        fo = None
                        try:
                            fo = sub.GetFileObject()
                            if fo is not None:
                                v["mime"], v["categoria"] = mime_e_categoria(fo.read(8192))
                        except Exception as e:
                            _log.debug("sniff MIME dfVFS fallito su %s: %s", p, e)
                        finally:
                            if fo is not None:
                                try:
                                    fo.close()
                                except Exception:
                                    pass
                voci.append(v)
                if e_dir:
                    pila.append((sub, p, loc_sub, depth + 1))
    return base_specs, voci


def main():
    print(f"Immagine: {IMMAGINE}")
    try:
        base_specs, voci = voci_da_immagine(IMMAGINE, PASSWORD)
    except errors.ScannerError as errore:
        # es. LUKS2: pyluksde non lo supporta -> usare cryptsetup (processo esterno)
        print(f"  dfVFS non riesce ad aprire: {errore}")
        print("  (es. LUKS2 non è supportato da pyluksde: serve cryptsetup.)")
        raise SystemExit

    applica_utilita(voci)                                 # A11
    tipi_strato = ", ".join(sorted({s.type_indicator for s in base_specs}))
    conteggi = {t: sum(1 for v in voci if v["tipo"] == t) for t in ("file", "cartella", "link")}
    print(f"  file system trovati: {len(base_specs)} ({tipi_strato})   voci: {len(voci)}  {conteggi}")
    print(f"  per utilità: {conteggio_utilita(voci)}")

    print("\nStruttura:")
    stampa_albero(voci, max_figli=15)

    os.makedirs(OUTPUT_DIR, exist_ok=True)
    nome_out = "dfvfs_" + os.path.splitext(os.path.basename(IMMAGINE))[0] + ".jsonl"
    percorso_out = os.path.join(OUTPUT_DIR, nome_out)
    with open(percorso_out, "w", encoding="utf-8") as f:
        for v in voci:
            f.write(json.dumps(v, ensure_ascii=False) + "\n")
    print(f"\nScritte {len(voci)} voci in {percorso_out}")


if __name__ == "__main__":
    main()
