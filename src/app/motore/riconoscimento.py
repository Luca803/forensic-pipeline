'''
Livello di riconoscimento del motore: `scopri(percorso)` → lista di `Evidenza`.
Riusa `scopri_evidenze.scopri` (F1: firme per dischi/PST/iTunes + archivi mobile) e mappa
ogni formato a un adattatore, segnando `gestito`/`cifrato`. I percorsi delle Evidenze sono
ASSOLUTI, così gli adattatori possono aprirle direttamente.
'''
import os

from .modello import Evidenza
from . import _percorsi

_percorsi.aggiungi_src()
from forense_io import open_sqlite_readonly  # noqa: E402

# formato riconosciuto -> nome dell'adattatore che lo gestisce
FORMATO_ADATTATORE = {
    "EWF": "ewf",
    "VHD/VHDX": "dfvfs", "VMDK": "dfvfs", "QCOW": "dfvfs",
    "BitLocker": "dfvfs", "LUKS": "dfvfs", "FileVault": "dfvfs",
    "LVM": "dfvfs", "GPT": "dfvfs",
    "partizioni (raw)": "dfvfs", "file system (raw)": "dfvfs",
    "PST/OST": "pst",
    "backup iTunes": "ios",
    "FFS (zip)": "ffs", "FFS (tar)": "ffs",
    "UFDR": "ufdr",
    "adb backup": "android_ab",
    "cartella (file sciolti)": "fs_dir",
    "file singolo": "fs_dir",
}
# formati cifrati "per natura" (serve la chiave). backup iTunes/.ab: la cifratura si accerta dopo.
CIFRATI = {"BitLocker", "LUKS", "FileVault"}


def _ab_cifrato(percorso):
    """Legge l'intestazione testuale di un .ab: 4ª riga = algoritmo di cifratura ('none' se assente)."""
    try:
        with open(percorso, "rb") as f:
            righe = f.read(256).split(b"\n")
        return len(righe) > 3 and righe[3].strip() not in (b"none", b"")
    except OSError:
        return False


def _itunes_cifrato(cartella):
    """Un backup iTunes è cifrato se il suo Manifest.db non è un SQLite leggibile."""
    import sqlite3
    con = None
    try:
        con = open_sqlite_readonly(os.path.join(cartella, "Manifest.db"))
        con.execute("SELECT count(*) FROM Files")
        return False
    except FileNotFoundError:
        return False
    except sqlite3.DatabaseError:
        return True
    finally:
        if con is not None:
            con.close()


def _assoluto(base, rel):
    return rel if os.path.isabs(rel) else os.path.normpath(os.path.join(base, rel))


def _da_dict(d, base):
    formato = d["formato"]
    adatt = FORMATO_ADATTATORE.get(formato)
    percorso = _assoluto(base, d["percorso"])
    cifrato = formato in CIFRATI
    if formato == "adb backup":
        cifrato = _ab_cifrato(percorso)
    elif formato == "backup iTunes":                 # cifrato -> ios_cifrato, altrimenti ios
        cifrato = _itunes_cifrato(percorso)
        adatt = "ios_cifrato" if cifrato else "ios"
    return Evidenza(
        id=percorso,
        percorso=percorso,
        formato=formato,
        strato=d.get("strato", ""),
        riconosciuto_da=d.get("riconosciuto_da", ""),
        tipo_voce=d.get("tipo_voce", "file"),
        segmenti=[_assoluto(base, s) for s in d.get("segmenti", [])],
        mime=d.get("mime"),
        descrizione=d.get("descrizione"),
        cifrato=cifrato,
        gestito=adatt is not None,
        adattatore=adatt,
        motivo=None if adatt else f"formato «{formato}»: nessun adattatore",
    )


def scopri(percorso, *, includi_file_sciolti=False):
    """Riconosce le evidenze in un file/cartella/archivio. Restituisce `list[Evidenza]`.

    Con ``includi_file_sciolti=False`` (default, compatibile con la UI) i file generici non
    contenitori risultano non gestiti; con ``includi_file_sciolti=True`` espone i file singoli e
    le cartelle eterogenee anche come evidenze ``fs_dir`` escludendo i contenitori gia' riconosciuti.
    """
    import scopri_evidenze

    real_root = os.path.realpath(percorso)
    base = real_root if os.path.isdir(real_root) else os.path.dirname(real_root) or "."
    grezze = scopri_evidenze.scopri(real_root)

    if not includi_file_sciolti:
        return [_da_dict(d, base) for d in grezze]

    evidenze = []
    excluded_paths = []
    ha_sciolti = False
    for d in grezze:
        ev = _da_dict(d, base)
        if ev.gestito:
            evidenze.append(ev)
            excluded_paths.append(os.path.realpath(ev.percorso))
            for seg in ev.segmenti:
                excluded_paths.append(os.path.realpath(seg))
        elif d.get("formato") == "non riconosciuto":
            ha_sciolti = True
        else:
            # formato noto non gestito (es. LVM/BitLocker senza binding)
            evidenze.append(ev)
            excluded_paths.append(os.path.realpath(ev.percorso))

    if os.path.isfile(real_root):
        if not evidenze and ha_sciolti:
            import magic
            try:
                mime = magic.from_file(real_root, mime=True)
                descr = magic.from_file(real_root)
            except Exception:
                mime, descr = None, None
            return [Evidenza(
                id=real_root,
                percorso=real_root,
                formato="file singolo",
                strato="file system",
                riconosciuto_da="fs_dir (file sciolto)",
                tipo_voce="file",
                segmenti=[real_root],
                mime=mime,
                descrizione=descr,
                cifrato=False,
                gestito=True,
                adattatore="fs_dir",
            )]
        return evidenze

    if os.path.isdir(real_root) and ha_sciolti:
        evidenze.append(Evidenza(
            id=f"{real_root}#fs_dir",
            percorso=real_root,
            formato="cartella (file sciolti)",
            strato="file system",
            riconosciuto_da="fs_dir (ricorsivo sola lettura)",
            tipo_voce="cartella",
            segmenti=[],
            cifrato=False,
            gestito=True,
            adattatore="fs_dir",
            meta={"excluded_paths": sorted(set(excluded_paths))},
        ))
    return evidenze
