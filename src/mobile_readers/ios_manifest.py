'''
Logica comune del Manifest.db di un backup iOS, condivisa da:
  - backup_itunes.py          (A2, backup in chiaro)
  - backup_itunes_cifrato.py  (A4, backup cifrato, cursore fornito da iphone_backup_decrypt)
Lo schema della tabella Files è identico nei due casi: cambia solo COME si ottiene il cursore.
'''
from datetime import datetime, timezone
import plistlib

TIPO_FLAG = {1: "file", 2: "cartella", 4: "link"}      # valori del campo flags in Files


def iso(ts):
    """Epoch Unix -> ISO 8601 UTC (None se assente)."""
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if ts else None


def metadati_da_blob(blob):
    """
    Il campo 'file' di ogni riga è un plist NSKeyedArchiver: dentro, un dict (MBFile)
    con la dimensione e le date (epoch Unix). Si cerca il primo dict che contiene "Size".
    """
    if not blob:
        return {}
    for o in plistlib.loads(blob).get("$objects", []):
        if isinstance(o, dict) and "Size" in o:
            return {"dimensione": o.get("Size"),
                    "date": {"modifica": iso(o.get("LastModified")),
                             "cambio_metadati": iso(o.get("LastStatusChange")),
                             "creazione": iso(o.get("Birth"))}}
    return {}


def voci_da_cursor(cursor):
    """
    Esegue la query sulla tabella Files e restituisce la lista di voci (una per file/cartella/link):
    fileID, dominio, percorso reale (domain + relativePath), tipo, dimensione, date.
    """
    voci = []
    cursor.execute("SELECT fileID, domain, relativePath, flags, file FROM Files")
    for fid, dom, rel, flags, blob in cursor.fetchall():
        m = metadati_da_blob(blob) if flags == 1 else {}
        voci.append({
            "fileID": fid,                                   # file su disco: backup/<fid[:2]>/<fid>
            "dominio": dom,
            "percorso": f"{dom}/{rel}" if rel else dom,      # percorso REALE sul telefono
            "tipo": TIPO_FLAG.get(flags, f"? ({flags})"),
            "dimensione": m.get("dimensione"),
            "date": m.get("date"),
        })
    return voci


def conteggi_per_tipo(voci):
    """Quante voci per tipo (file / cartella / link)."""
    return {t: sum(1 for v in voci if v["tipo"] == t) for t in ("file", "cartella", "link")}
