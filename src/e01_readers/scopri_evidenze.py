'''
Fase F1: scopre le evidenze in una cartella del caso e ne riconosce il formato dalla firma, non dall'estensione.
Riconosce solo lo strato PIÙ ESTERNO: cosa c'è dentro si scopre scendendo (F2-F5).
'''
try:
    from helpers import *  # noqa: F403
except ImportError:
    def descrivi_estrattore(*_a, **_k):
        return {}
    def riepilogo(*_a, **_k):
        return {}
    def salva_riepilogo(*_a, **_k):
        return None


def _try_import(mod_name):
    try:
        return __import__(mod_name)
    except ImportError:
        return None


pyewf = _try_import("pyewf")
pyvhdi = _try_import("pyvhdi")
pyvmdk = _try_import("pyvmdk")
pyqcow = _try_import("pyqcow")
pybde = _try_import("pybde")
pyluksde = _try_import("pyluksde")
pyfvde = _try_import("pyfvde")
pyvslvm = _try_import("pyvslvm")
pyvsgpt = _try_import("pyvsgpt")
pypff = _try_import("pypff")
pytsk3 = _try_import("pytsk3")
import magic
import json
import os
import zipfile
import tarfile


CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
TEST_DATA_DIR = os.path.normpath(os.path.join(CURRENT_DIR, "..", "..", "test_data"))
OUTPUT_DIR = os.path.join(CURRENT_DIR, "output")

_DOC_ZIP_EXTS = {
    ".docx", ".xlsx", ".pptx", ".docm", ".xlsm", ".pptm",
    ".odt", ".ods", ".odp", ".epub", ".jar", ".apk", ".ipa",
    ".pages", ".numbers", ".key",
}


def ha_tabella_partizioni(percorso):
    """True se TSK trova una tabella delle partizioni al byte 0 (MBR, GPT, BSD, Mac): immagine raw di un disco intero."""
    if pytsk3 is None:
        return False
    try:
        pytsk3.Volume_Info(pytsk3.Img_Info(percorso))
        return True
    except IOError:
        return False


def ha_file_system(percorso):
    """True se TSK trova un file system al byte 0: immagine raw di una singola partizione (es. dd di /dev/sda1)."""
    if pytsk3 is None:
        return False
    try:
        pytsk3.FS_Info(pytsk3.Img_Info(percorso))
        return True
    except IOError:
        return False


# (formato, strato, libreria, funzione di controllo). L'ORDINE CONTA:
# - prima i contenitori (hanno una firma propria all'inizio del file);
# - poi cifratura e volumi, che nei file raw stanno al byte 0. BitLocker va prima di tutto ciò che
#   guarda il settore di boot, perché un volume BitLocker To Go si presenta apposta come FAT.
_CANDIDATI_RICONOSCITORI = [
    ("EWF",       "contenitore", "pyewf",    pyewf,    "check_file_signature"),
    ("VHD/VHDX",  "contenitore", "pyvhdi",   pyvhdi,   "check_file_signature"),
    ("VMDK",      "contenitore", "pyvmdk",   pyvmdk,   "check_file_signature"),
    ("QCOW",      "contenitore", "pyqcow",   pyqcow,   "check_file_signature"),
    ("BitLocker", "cifratura",   "pybde",    pybde,    "check_volume_signature"),
    ("LUKS",      "cifratura",   "pyluksde", pyluksde, "check_volume_signature"),
    ("FileVault", "cifratura",   "pyfvde",   pyfvde,   "check_volume_signature"),
    ("LVM",       "volumi",      "pyvslvm",  pyvslvm,  "check_volume_signature"),
    ("GPT",       "volumi",      "pyvsgpt",  pyvsgpt,  "check_volume_signature"),
    ("PST/OST",   "file",        "pypff",    pypff,    "check_file_signature"),
]
RICONOSCITORI = [
    (fmt, strato, lib_nome, getattr(mod, fn_nome))
    for fmt, strato, lib_nome, mod, fn_nome in _CANDIDATI_RICONOSCITORI
    if mod is not None
] + ([
    # generici, per ultimi: il raw non ha firma, si riconosce da cosa contiene.
    # Stanno dopo BitLocker perché TSK scambierebbe bdetogo.raw per un file system FAT.
    ("partizioni (raw)",  "volumi",      "pytsk3", ha_tabella_partizioni),
    ("file system (raw)", "file system", "pytsk3", ha_file_system),
] if pytsk3 is not None else [])

# cartelle che sono UNA evidenza: si riconoscono dai file che contengono
STRUTTURE_CARTELLE = [
    ("backup iTunes", {"Manifest.db", "Info.plist"}),   # backup iOS: file rinominati con il loro SHA-1
]

# quale script sa già aprire ogni formato (cresce tappa dopo tappa)
GESTORI = {"EWF": "e01_reader.py"}


def riconosci_file(percorso):
    """Prova i riconoscitori in ordine. Restituisce (formato, strato, riconosciuto_da) oppure (None, None, None)."""
    for formato, strato, libreria, controllo in RICONOSCITORI:
        try:
            if controllo(percorso):
                return formato, strato, f"{libreria} (firma)"
        except (IOError, OSError):
            pass                        # file troppo corto o illeggibile per quel formato: si passa al successivo
    
    return None, None, None             # nessuna libreria lo riconosce: se ne occuperà libmagic (solo descrizione)
    

def riconosci_cartella(nomi_file):
    """Restituisce il nome della struttura se la cartella contiene tutti i file che la caratterizzano."""
    for nome, richiesti in STRUTTURE_CARTELLE:
        if richiesti <= set(nomi_file):              # <= su insiemi = "è sottoinsieme di"
            return nome 
    return None
    

def crea_evidenza(percorsi, tipo_voce, formato, strato, riconosciuto_da, mime=None, descrizione=None, base=None):
    if base is None:
        base = TEST_DATA_DIR                                           # default: la radice dei campioni
    relativi = [os.path.relpath(p, base) for p in percorsi]           # relativi alla radice esaminata
    return { 
        "id": relativi[0],
        "percorso": relativi[0],
        "segmenti": relativi,
        "tipo_voce": tipo_voce,                                        # file / cartella
        "dimensione": sum(os.path.getsize(p) for p in percorsi) if tipo_voce == "file" else None,
        "formato": formato or "non riconosciuto",
        "strato": strato,
        "riconosciuto_da": riconosciuto_da or "libmagic (solo descrizione)",
        "mime": mime,
        "descrizione": descrizione,
        "gestore": GESTORI.get(formato),                               # None = nessuno script lo apre ancora
    }   
    

def _riconosci_archivio(percorso):
    """Archivi mobile NON coperti dai riconoscitori a firma (zip FFS, UFDR, tar, .ab): serve
    sbirciare il contenuto. Restituisce (formato, strato, riconosciuto_da) oppure None."""
    try:
        with open(percorso, "rb") as f:
            testa = f.read(14)
    except OSError:
        return None
    if testa == b"ANDROID BACKUP":
        return "adb backup", "contenitore", "app (intestazione .ab)"
    ext = os.path.splitext(percorso)[1].lower()
    if ext in _DOC_ZIP_EXTS:
        return None
    if zipfile.is_zipfile(percorso):
        try:
            with zipfile.ZipFile(percorso) as z:
                nomi = z.namelist()
        except zipfile.BadZipFile:
            return None
        if "report.xml" in nomi:                      # UFDR Cellebrite: report.xml alla radice
            return "UFDR", "contenitore", "app (report.xml)"
        # Documenti Office / ODF / APK / JAR sono ZIP ma non sono estratti mobile FFS
        if "[Content_Types].xml" in nomi or "mimetype" in nomi or "AndroidManifest.xml" in nomi:
            return None
        return "FFS (zip)", "contenitore", "app (contenuto zip)"
    if tarfile.is_tarfile(percorso):
        return "FFS (tar)", "contenitore", "app (contenuto tar)"
    return None


def _riconosci(percorso):
    """riconosci_file (firma) con fallback agli archivi mobile."""
    formato, strato, riconosciuto_da = riconosci_file(percorso)
    if formato is None:
        arch = _riconosci_archivio(percorso)
        if arch:
            formato, strato, riconosciuto_da = arch
    return formato, strato, riconosciuto_da


def scopri(cartella=None):
    """F1 su un percorso qualsiasi: un file singolo oppure una cartella (si cammina).
    Restituisce la lista dei dizionari-evidenza (come crea_evidenza); non scrive nulla.
    I percorsi sono relativi alla radice esaminata."""
    base = cartella if cartella is not None else TEST_DATA_DIR
    if os.path.isfile(base):
        formato, strato, da = _riconosci(base)
        mime = magic.from_file(base, mime=True); descrizione = magic.from_file(base)
        segmenti = pyewf.glob(base) if (formato == "EWF" and pyewf is not None) else [base]
        return [crea_evidenza(segmenti, "file", formato, strato, da, mime, descrizione,
                              base=os.path.dirname(base) or ".")]

    evidenze, gia_coperti = [], set()
    for corrente, sottocartelle, nomi_file in os.walk(base):
        sottocartelle.sort()                 # ordine stabile: stessi input, stesso output
        struttura = riconosci_cartella(nomi_file)
        if struttura:
            evidenze.append(crea_evidenza([corrente], "cartella", struttura, "backup",
                                          "struttura della cartella", base=base))
            sottocartelle[:] = []            # non si scende: la cartella è un'unica evidenza
            continue
        for nome in sorted(nomi_file):
            percorso = os.path.join(corrente, nome)
            if percorso in gia_coperti or os.path.getsize(percorso) == 0:
                continue                     # segmento già contato, o file vuoto (es. .gitkeep)
            formato, strato, da = _riconosci(percorso)
            mime = magic.from_file(percorso, mime=True)
            descrizione = magic.from_file(percorso)
            segmenti = [percorso]
            if formato == "EWF" and pyewf is not None:
                segmenti = pyewf.glob(percorso)          # tutti i segmenti, da qualunque si parta
                gia_coperti.update(segmenti)
            evidenze.append(crea_evidenza(segmenti, "file", formato, strato, da, mime, descrizione, base=base))
    return evidenze


if __name__ == "__main__":
    evidenze = scopri(TEST_DATA_DIR)
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    with open(os.path.join(OUTPUT_DIR, "evidenze.jsonl"), "w", encoding="utf-8") as f:
        for e in evidenze:
            f.write(json.dumps(e, ensure_ascii=False) + "\n")

    for e in evidenze:
        print(f"  {e['formato']:<18} {e['gestore'] or '-':<15} {e['percorso']}   [{e['descrizione'] or e['riconosciuto_da']}]"[:160])

    # --- riepilogo di copertura ---
    sezioni = {
        "totale_evidenze": len(evidenze),
        "formati": riepilogo(evidenze, "formato", "gestore", titolo="Evidenze per formato"),
        "da_gestire": riepilogo([e for e in evidenze if not e["gestore"]], "strato", "formato",
                                titolo="Senza gestore (lavoro da fare)"),
    }
    salva_riepilogo(os.path.join(OUTPUT_DIR, "riepilogo_evidenze.json"), "scopri_evidenze", None, sezioni)
