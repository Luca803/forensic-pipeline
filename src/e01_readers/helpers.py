'''
    File che racchiude tutta una serie di funzioni helper per i vari file python
''' 

from datetime import datetime, timezone
import pyewf
import pytsk3
import hashlib
import sqlite3
import os
import time
import json
import magic
import sys
from collections import Counter

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "common"))
from forense_io import log_forense
from tipo_file import MIME_CONTENITORI, categoria_da_mime   # unica fonte, condivisa col mobile (A11 inc.3)
import tempi   # serializzazione timestamp centralizzata (precisione sub-secondo)

_log = log_forense("e01_helpers")

# elenco di voci da scartare presenti nei dischi
VOCI_VIRTUALI_TSK = {"$OrphanFiles", "$MBR", "$FAT1", "$FAT2"}

# file di sistema che non si indicizzano come testo ma da cui si estraggono eventi
FONTI_EVENTI_NTFS = {"$MFT", "$LogFile", "$UsnJrnl"}

# file di metadati NTFS riservati alla radice (fallback se inode non disponibile)
_NTFS_METADATI_RADICE = {
    "$MFTMirr", "$Bitmap", "$Boot", "$BadClus", "$Secure", "$UpCase",
    "$Extend", "$AttrDef", "$Volume", "$Quota", "$ObjId", "$Reparse",
    "$MFT", "$LogFile", "$Txf", "$TxfLog", "$Tops", "$RmMetadata", "$Repair",
}

# nomi leggibili dei tipi di file system restituiti da pytsk3 (fs.info.ftype)
TIPI_FS = {
    pytsk3.TSK_FS_TYPE_NTFS: "NTFS",
    pytsk3.TSK_FS_TYPE_FAT12: "FAT12",
    pytsk3.TSK_FS_TYPE_FAT16: "FAT16",
    pytsk3.TSK_FS_TYPE_FAT32: "FAT32",
    pytsk3.TSK_FS_TYPE_EXFAT: "exFAT",
    pytsk3.TSK_FS_TYPE_EXT2: "ext2",
    pytsk3.TSK_FS_TYPE_EXT3: "ext3",
    pytsk3.TSK_FS_TYPE_EXT4: "ext4",
}   

# file system che salvano l'ora locale senza fuso: le date dipendono dal fuso scelto
FS_CON_ORA_LOCALE = {"FAT12", "FAT16", "FAT32"}

# MIME_CONTENITORI e categoria_da_mime sono definiti in src/common/tipo_file.py (importati sopra)



class EWFImgInfo(pytsk3.Img_Info):
    """
        Questa classe é un adattatore: permette a pytsk3 di leggere un E01 tramite pyewf.

        Con questa pytsk3 "vede" l'E01 come se fosse un disco normale.
        Questo perché pytsk3 sa leggere solo file "normali" (raw), in cui il byte N del disco si trova al
        byte N del file. Nell'E01 invece i dati sono compressi e divisi in segmenti: il byte
        N del disco è sparso chissà dove, in qualche file .E0x.
    """

    def __init__(self, ewf_handle):
        self._ewf_handle = ewf_handle
        # TSK_IMG_TYPE_EXTERNAL = "i byte te li fornisco io con read()"
        super().__init__(url="", type=pytsk3.TSK_IMG_TYPE_EXTERNAL)

    def close(self):
        self._ewf_handle.close()

    def read(self, offset, size):
        # pytsk3 chiede 'size' byte a partire da 'offset': li prendo da pyewf
        self._ewf_handle.seek(offset)
        return self._ewf_handle.read(size)

    def get_size(self):
        return self._ewf_handle.get_media_size()
    
    def get_hash_values(self):
        """Hash del disco originale registrati nell'E01 al momento dell'acquisizione (es. {'MD5': '...'})."""
        return self._ewf_handle.get_hash_values()



def unix_to_utc(timestamp):
    """Converte un timestamp Unix (secondi dal 1970) in testo UTC."""
    if not timestamp:
        return "-" * 19
    try:
        return datetime.fromtimestamp(timestamp, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    except (OverflowError, OSError, ValueError) as e:
        _log.warning("timestamp Unix fuori scala in unix_to_utc (%r): %s", timestamp, e)
        return "-" * 19


def unix_to_iso(timestamp):
    """Converte un timestamp Unix in ISO 8601 UTC (formato per JSON/Elasticsearch). None se assente."""
    return tempi.da_unix(timestamp) if timestamp else None


def open_e01(path):
    """Funzione per creare una immagine adatta a pytsk3 per leggere il disco"""
    handle = pyewf.handle()
    handle.open(pyewf.glob(path))
    return EWFImgInfo(handle)


def calculate_hash(voce, blocco=1024 * 1024):
    """
        Calcola MD5, SHA-1 e SHA-256 di un file pytsk3 leggendolo a blocchi.
        Conviene chiamarla solo se necessario perché implica la lettura di tutto il file
    """
    md5, sha1, sha256 = hashlib.md5(), hashlib.sha1(), hashlib.sha256()
    dimensione = voce.info.meta.size
    offset = 0 
    while offset < dimensione:
        dati = voce.read_random(offset, min(blocco, dimensione - offset))
        if not dati:
            break
        md5.update(dati)
        sha1.update(dati)
        sha256.update(dati)
        offset += len(dati)

    return {"md5": md5.hexdigest(), "sha1": sha1.hexdigest(), "sha256": sha256.hexdigest()}


def verifica_integrita(img, hash_attesi, blocco=1024 * 1024):
    """
    Fase F0 in codice: ricalcola l'hash del disco leggendo TUTTI i byte dell'immagine
    e lo confronta con quello registrato all'acquisizione (è ciò che fa 'ewfverify').
    Costa la lettura dell'intera immagine: su dischi reali va reso opzionale.
    Restituisce un dizionario con esito ("ok" / "FALLITA" / "non disponibile"),
    algoritmo, valore atteso e valore calcolato.
    """
    if not hash_attesi:
        return {"esito": "non disponibile", "motivo": "nessun hash registrato nell'immagine"}
    algo = "md5" if "md5" in hash_attesi else next(iter(hash_attesi))   # preferisci l'MD5 se c'è
    calcolatore = hashlib.new(algo)
    dimensione = img.get_size()
    offset = 0
    while offset < dimensione:
        dati = img.read(offset, min(blocco, dimensione - offset))
        if not dati:
            break
        calcolatore.update(dati)
        offset += len(dati)
    calcolato = calcolatore.hexdigest()
    atteso = hash_attesi[algo]
    return {
        "esito": "ok" if calcolato == atteso.lower() else "FALLITA",
        "algoritmo": algo,
        "atteso": atteso,
        "calcolato": calcolato,
    }


def carica_hash_noti_da_testo(percorso):
    """Legge un file di testo con un hash per riga (righe vuote e con # ignorate)."""
    hash_noti = set()
    with open(percorso) as f:
        for riga in f:
            riga = riga.strip().lower()
            if riga and not riga.startswith("#"):
                hash_noti.add(riga)

    return hash_noti


def hash_in_nsrl(connessione, sha256):
    """
    BOZZA, NON ancora collegata: oggi la NSRL è simulata con un file di testo
    (carica_hash_noti_da_testo). Qui per quando si userà il database NSRL RDSv3 (SQLite).
    Da verificare sullo schema reale.
    """
    riga = connessione.execute(
        "SELECT 1 FROM FILE WHERE sha256 = ? LIMIT 1", (sha256.upper(),)
    ).fetchone()

    return riga is not None


def classifica_file(nome, dimensione, hashes=None, hash_noti=None, percorso=None, inode=None):
    """
    Smista un file (fase F6). Restituisce una coppia (destinazione, motivo):
    ("testo", None)      -> file da cui estrarre il contenuto
    ("eventi", motivo)   -> fonte per la timeline
    ("escluso", motivo)  -> da non elaborare, con il motivo (per tracciabilità)
    """
    nome_base = nome.split(":")[0]          # "$UsnJrnl:$J" -> "$UsnJrnl"

    # 1. controlli economici (solo nome, inode e dimensione)
    if nome_base in VOCI_VIRTUALI_TSK:
        return "escluso", "voce virtuale di TSK"
    if percorso and "/.fseventsd/" in percorso:
        return "eventi", "FSEvents di macOS (timeline)"
    if nome_base in FONTI_EVENTI_NTFS:
        return "eventi", "fonte di eventi NTFS (timeline)"
    if dimensione == 0:
        return "escluso", "file vuoto"
    if nome.startswith("$"):
        in_radice = (percorso is None) or (percorso.strip("/").count("/") == 0)
        if inode is not None:
            if inode < 24 and in_radice:
                return "escluso", "metadato del file system NTFS"
        elif in_radice and nome_base in _NTFS_METADATI_RADICE:
            return "escluso", "metadato del file system NTFS"
    if nome.startswith("._"):
        return "escluso", "file AppleDouble di macOS"

    # 2. controllo costoso: hash noti (solo se gli hash sono stati calcolati)
    if hashes and hash_noti:
        for tipo, valore in hashes.items():
            if valore in hash_noti:
                return "escluso", f"hash noto ({tipo})"

    return "testo", None


def segna_duplicati(risultati):
    """Per ogni SHA-256 già visto, marca le copie successive con il riferimento alla prima."""
    primo_visto = {}                                   # sha256 -> id della prima copia
    for record in risultati:
        if not record["hash"]:
            continue
        sha = record["hash"]["sha256"]
        riferimento = record["id"]
        if sha in primo_visto:
            record["duplicato_di"] = primo_visto[sha]
        else:
            primo_visto[sha] = riferimento


def imposta_fuso_analisi(fuso="UTC"):
    """
    Fissa il fuso orario del processo. pytsk3 lo usa per convertire in UTC le date
    dei file system che salvano l'ORA LOCALE senza fuso (FAT12/16/32).
    Senza questa chiamata il risultato dipenderebbe dal PC su cui gira l'analisi.
    """
    os.environ["TZ"] = fuso
    time.tzset()            # rende effettivo il cambio per il processo in corso
    return fuso


def rileva_tipo(voce, quanti_byte=8192):
    """Riconosce il tipo reale di un file dai primi byte (firma), non dall'estensione."""
    dimensione = voce.info.meta.size
    inizio = voce.read_random(0, min(dimensione, quanti_byte))
    mime = magic.from_buffer(inizio, mime=True)       # es. "application/pdf"
    descrizione = magic.from_buffer(inizio)           # es. "PDF document, version 1.4"
    return mime, descrizione


def cifrato_efs(voce):
    """
    True se il file NTFS è cifrato con EFS (cifratura per file di Windows).
    Si riconosce dall'attributo $LOGGED_UTILITY_STREAM (tipo 0x100) chiamato "$EFS",
    che contiene la chiave del file cifrata con il certificato dell'utente.
    Legge solo gli attributi nella MFT, non il contenuto: è un controllo economico.
    """
    for attributo in voce:                                            # un file NTFS ha più attributi ($SI, $FN, $DATA, ...)
        if attributo.info.type == pytsk3.TSK_FS_ATTR_TYPE_NTFS_LOG:   # 0x100 = $LOGGED_UTILITY_STREAM
            nome = attributo.info.name                                # bytes, oppure None se l'attributo non ha nome
            if nome and nome.decode("utf-8", "replace") == "$EFS":
                return True
    return False


def descrivi_estrattore(script, versione):
    """Chi ha prodotto i record: script, versione, librerie e data. Serve per la catena di custodia."""
    return {
        "script": script,
        "versione": versione,
        "librerie": {
            "pyewf": pyewf.get_version(),            # es. "20260924"
            "pytsk3": pytsk3.get_version(),          # es. "20260715"
            "sleuthkit": pytsk3.TSK_VERSION_STR,     # versione di TSK dentro pytsk3, es. "4.15.0"
            "libmagic": str(magic.version()),        # es. "548" (= file 5.48)
        },
        "data_analisi": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


def carica_jsonl(percorso):
    """Legge un file JSONL: una riga = un record (dizionario)."""
    with open(percorso, encoding="utf-8") as f:
        return [json.loads(riga) for riga in f]


def riepilogo(records, *campi, titolo=""):
    """
    Conta i record per combinazione di valori dei campi indicati e stampa una tabella,
    dalla combinazione più frequente alla meno frequente. Restituisce un dizionario salvabile in JSON.
    """
    conteggi = Counter(tuple(r.get(c) for c in campi) for r in records)
    print(f"\n{titolo} – {len(records)} record, per {', '.join(campi)}:")
    for valori, n in conteggi.most_common():
        print(f"  {n:>7}  " + " | ".join(str(v) for v in valori))
    return {" | ".join(str(v) for v in valori): n for valori, n in conteggi.items()}   # le tuple non vanno in JSON


def salva_riepilogo(percorso, stadio, estrattore, sezioni):
    """Salva i conteggi di un lancio, per confrontarli con i lanci successivi."""
    with open(percorso, "w", encoding="utf-8") as f:
        json.dump({"stadio": stadio, "estrattore": estrattore, **sezioni}, f, ensure_ascii=False, indent=2)
    print(f"\nRiepilogo salvato in {percorso}")
