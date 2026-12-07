'''
Fase F7+F9 (tappe B1/B2): estrae il testo dai file "testo" dell'inventario (inventario.jsonl)
e scrive testi.jsonl. Tre strade complementari:
  - PDF            -> pypdf (testo per pagina + metadati);
  - testo semplice -> charset-normalizer (rileva la codifica);
  - tutto il resto -> Apache Tika, endpoint ricorsivo /rmeta/text (Office, OLE2, iWork,
                      zip/gz e oggetti incorporati: ogni figlio diventa un record con genitore_id).
Il server Tika: se non è già attivo e la variabile d'ambiente TIKA_SERVER_JAR punta al jar,
lo script lo avvia da sé e lo ferma alla fine; altrimenti ci si collega a TIKA_URL.
'''

try:
    from helpers import *  # noqa: F403
except ImportError:
    def descrivi_estrattore(script, versione):
        import datetime as _dt
        return {
            "script": script,
            "versione": versione,
            "eseguito_il": _dt.datetime.now(_dt.timezone.utc).isoformat(),
            "librerie": {},
        }
from pypdf import PdfReader
from charset_normalizer import from_bytes
import charset_normalizer
import pypdf
try:
    import pytsk3
except ImportError:
    pytsk3 = None
import requests
import io
import json
import logging
import os
import re
import subprocess
import sys
import tarfile
import threading
import time
import urllib.parse
import zipfile
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "common"))
from forense_io import FileSizeLimitError, get_max_file_bytes, log_forense, read_bounded  # noqa: E402
from process_control import active_process_registry  # noqa: E402
from sorgente_byte import leggi_byte, registra_lettore   # A11 inc.3: lettura byte generica
from contesti import apri_contesto as apri_contesto_altri   # A11 inc.3: contesti ab/ios_cifrato/dfvfs

_log = log_forense("estrai_testo")
_MAX_TIKA_CHARS = int(os.environ.get("APP_TIKA_WRITE_LIMIT", 10_000_000))


CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
TEST_DATA_DIR = os.path.normpath(os.path.join(CURRENT_DIR, "..", "..", "test_data"))   # campioni: <repo>/test_data
OUTPUT_DIR = os.path.join(CURRENT_DIR, "output")                                       # output: accanto agli script
VERSIONE_SCRIPT = "0.3"

# Codifiche plausibili per il caso: è CONTESTO, come il fuso orario (va dichiarato, non indovinato).
# Dispositivi dell'Europa occidentale: Unicode + codifiche occidentali di Windows, ISO e Mac.
# Senza questo vincolo charset-normalizer scambia l'italiano in cp1252 per cp1250: "caffè" -> "caffč".
CODIFICHE_CASO = ["utf_8", "utf_16", "utf_16_le", "utf_16_be", "cp1252", "latin_1", "iso8859_15", "mac_roman"]

# Server Tika. TIKA_URL: dove contattarlo. TIKA_SERVER_JAR: se impostata, lo script avvia il server da sé.
TIKA_URL = os.environ.get("TIKA_URL", "http://localhost:9998")
TIKA_JAR = os.environ.get("TIKA_SERVER_JAR")

ESTRATTORE = descrivi_estrattore("estrai_testo.py", VERSIONE_SCRIPT)
ESTRATTORE["librerie"]["pypdf"] = pypdf.__version__
ESTRATTORE["librerie"]["charset_normalizer"] = charset_normalizer.__version__
try:
    ESTRATTORE["librerie"]["tika (python)"] = getattr(__import__("tika"), "__version__", "?")
except ImportError:
    ESTRATTORE["librerie"]["tika (python)"] = "non installato"
ESTRATTORE["codifiche_ammesse"] = CODIFICHE_CASO        # l'ipotesi sulle codifiche finisce nel record


# ---------------------------------------------------------------- lettura dal disco
def leggi_voce(fs, record, max_bytes=None):
    """Riapre il file dall'inode registrato nell'inventario e ne restituisce tutti i byte (limitati)."""
    voce = fs.open_meta(inode=record["inode"])
    size = voce.info.meta.size
    limit = get_max_file_bytes() if max_bytes is None else int(max_bytes)
    if limit and limit > 0 and size > limit:
        raise FileSizeLimitError(f"file {record.get('percorso')!r} di {size} byte supera il limite {limit}")
    return voce.read_random(0, size)


# ---------------------------------------------------------------- testo semplice
def decodifica_testo(dati, codifiche=CODIFICHE_CASO):
    """
    Sceglie tra le codifiche ammesse quella che dà il testo più "pulito" (charset-normalizer).
    BOM, UTF-8 e UTF-16 senza BOM vengono riconosciuti da soli; tra le codifiche a un byte decide la lista del caso.
    Restituisce (testo, codifica, caos): caos 0 = testo pulito.
    (None, None, None) se nessuna codifica ammessa dà un testo plausibile: probabilmente non è testo.
    """
    migliore = from_bytes(dati, cp_isolation=codifiche).best()
    if migliore is None:
        return None, None, None
    return str(migliore), migliore.encoding, round(migliore.chaos, 3)


# ---------------------------------------------------------------- PDF
class RaccoltaAvvisi(logging.Handler):
    """Raccoglie gli avvisi di una libreria (qui pypdf) per salvarli nel record, invece di lasciarli solo sul terminale."""
    def __init__(self):
        super().__init__(level=logging.WARNING)
        self.messaggi = []

    def emit(self, record):
        self.messaggi.append(record.getMessage()[:300])     # tronca: alcuni avvisi contengono interi dizionari dei font


_PYPDF_LOCK = threading.Lock()
_PYPDF_BUFFERS = {}


class _ThreadLocalPyPdfHandler(logging.Handler):
    """Handler unico sul logger globale `pypdf` che instrada ogni avviso solo al thread corrente."""
    def __init__(self):
        super().__init__(level=logging.WARNING)

    def emit(self, record):
        tid = threading.get_ident()
        with _PYPDF_LOCK:
            buf = _PYPDF_BUFFERS.get(tid)
            if buf is not None:
                buf.append(record.getMessage()[:300])


_PYPDF_HANDLER = None


def _assicura_handler_pypdf():
    global _PYPDF_HANDLER
    with _PYPDF_LOCK:
        if _PYPDF_HANDLER is None:
            _PYPDF_HANDLER = _ThreadLocalPyPdfHandler()
            logging.getLogger("pypdf").addHandler(_PYPDF_HANDLER)


def estrai_pdf(dati):
    """Restituisce (pagine, metadati del documento, avvisi di pypdf) in modo thread-safe."""
    _assicura_handler_pypdf()
    tid = threading.get_ident()
    avvisi = []
    with _PYPDF_LOCK:
        _PYPDF_BUFFERS[tid] = avvisi
    try:
        lettore = PdfReader(io.BytesIO(dati))        # pypdf vuole un file: BytesIO trasforma i byte in un file in memoria
        if lettore.is_encrypted:
            raise ValueError("PDF cifrato")
        pagine = [{"numero": i + 1, "testo": pagina.extract_text() or ""}
                  for i, pagina in enumerate(lettore.pages)]
        info = lettore.metadata or {}
        metadati = {"titolo": str(info.get("/Title")) if info.get("/Title") else None,
                    "autore": str(info.get("/Author")) if info.get("/Author") else None,
                    "creazione": str(info.get("/CreationDate")) if info.get("/CreationDate") else None,   # formato PDF "D:20100101..."
                    "programma": str(info.get("/Producer")) if info.get("/Producer") else None}
    finally:
        with _PYPDF_LOCK:
            _PYPDF_BUFFERS.pop(tid, None)
    return pagine, metadati, list(avvisi)


# ---------------------------------------------------------------- Tika (Office, contenitori, annidati)
def tika_attivo():
    """True se il server Tika risponde su TIKA_URL."""
    try:
        return requests.get(TIKA_URL + "/version", timeout=3).ok
    except requests.RequestException:
        return False


def avvia_tika():
    """
    Assicura un server Tika attivo. Se risponde già (avviato a mano o come servizio) non fa nulla.
    Altrimenti, se TIKA_SERVER_JAR è impostata, lo avvia e restituisce il processo da fermare a fine lavoro.
    Restituisce None se non c'è un server da gestire (già attivo, oppure nessun jar: Tika non sarà usato).
    """
    if tika_attivo():
        return None
    if not TIKA_JAR:
        return None
    porta = str(urllib.parse.urlparse(TIKA_URL).port or 9998)
    proc = subprocess.Popen(["java", "-jar", TIKA_JAR, "--port", porta],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    reg = active_process_registry.get()
    if reg is not None:
        reg.register(proc)
    for _ in range(30):                              # attende l'avvio (max 30 s)
        time.sleep(1)
        if tika_attivo():
            return proc
    ferma_tika(proc)
    raise RuntimeError(f"Tika non è partito entro 30 s (jar: {TIKA_JAR})")


def ferma_tika(proc):
    """Termina in sicurezza il server Tika avviato dallo script/estrattore."""
    if proc is None:
        return
    reg = active_process_registry.get()
    if reg is not None:
        reg.unregister(proc)
    try:
        proc.terminate()
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()
        try:
            proc.wait(timeout=5)
        except Exception:
            pass
    except Exception as e:
        _log.debug("errore arresto processo Tika: %s", e)


def estrai_con_tika(dati):
    """Invia i byte all'endpoint RICORSIVO /rmeta/text con limiti anti zip-bomb."""
    headers = {
        "Accept": "application/json",
        "X-Tika-MaxEmbeddedResources": "50",
        "writeLimit": str(_MAX_TIKA_CHARS),
    }
    with requests.put(TIKA_URL + "/rmeta/text", data=dati, headers=headers,
                      timeout=120, stream=True) as r:
        r.raise_for_status()
        r.raw.decode_content = True
        body = read_bounded(r.raw, get_max_file_bytes())
    return json.loads(body.decode("utf-8"))


def _content_type(doc):
    """Content-Type di un documento Tika (a volte è una lista: si prende il primo)."""
    ct = doc.get("Content-Type")
    return ct[0] if isinstance(ct, list) else ct


# ---------------------------------------------------------------- record di output
def nuovo_record(inv, suffisso_id, **extra):
    """Costruisce un record di testo collegato alla voce d'inventario (voce_id); extra sovrascrive i campi."""
    base = {
        "id": (inv.get("id") or inv.get("percorso") or "?") + suffisso_id,
        "voce_id": inv.get("id") or inv.get("percorso"),   # legame con la voce dell'inventario
        "genitore_id": None,                         # per i figli: il contenitore da cui provengono
        "percorso_interno": None,                    # per i figli: percorso dentro il contenitore (da Tika)
        "caso_id": inv.get("caso_id"),               # assenti sulle evidenze non-E01: tolleriamo None
        "evidenza": inv.get("evidenza"),
        "hash_evidenza": inv.get("hash_evidenza"),
        "percorso": inv.get("percorso"),
        "sha256": (inv.get("hash") or {}).get("sha256"),
        "mime": inv.get("mime"),                     # tipo del file nell'inventario (libmagic)
        "content_type": None,                        # tipo secondo Tika (più preciso per i figli)
        "metodo": None, "codifica": None, "caos_codifica": None,
        "metadati_documento": None, "pagine": None,
        "testo": None, "avvisi": [], "errore": None,
        "estrattore": ESTRATTORE,
    }
    base.update(extra)
    return base


def estrai(inv, dati):
    """Sceglie il metodo in base al MIME e restituisce una LISTA di record (il file + eventuali figli)."""
    mime = inv["mime"]
    try:
        if mime == "application/pdf":
            pagine, metadati, avvisi = estrai_pdf(dati)
            return [nuovo_record(inv, "#testo", metodo="pypdf", pagine=pagine,
                                 metadati_documento=metadati, avvisi=avvisi,
                                 testo="\n\n".join(p["testo"] for p in pagine))]

        if mime.startswith("text/"):
            testo, codifica, caos = decodifica_testo(dati)
            if testo is None:
                return [nuovo_record(inv, "#testo", metodo="charset-normalizer",
                                     errore="nessuna codifica ammessa dà un testo plausibile: probabilmente non è testo")]
            return [nuovo_record(inv, "#testo", metodo="charset-normalizer",
                                 codifica=codifica, caos_codifica=caos, testo=testo)]

        # tutto il resto (Office vecchio e nuovo, iWork, zip/gz, annidati) -> Tika ricorsivo
        docs = estrai_con_tika(dati)
        if not docs:
            return [nuovo_record(inv, "#tika", metodo="tika", errore="risposta Tika vuota")]
        principale, *figli = docs
        records = [nuovo_record(inv, "#tika", metodo="tika", content_type=_content_type(principale),
                                testo=(principale.get("X-TIKA:content") or "").strip() or None)]
        for d in figli:                              # oggetti incorporati: un record per ciascuno (F7)
            interno = d.get("X-TIKA:embedded_resource_path")
            records.append(nuovo_record(inv, "#tika:" + (interno or "?"),
                                        genitore_id=inv["id"], percorso_interno=interno,
                                        metodo="tika", content_type=_content_type(d),
                                        testo=(d.get("X-TIKA:content") or "").strip() or None))
        return records

    except Exception as errore:                      # un file rotto o Tika irraggiungibile non deve fermare l'analisi
        return [nuovo_record(inv, "#testo", errore=f"{type(errore).__name__}: {errore}")]


# ---------------------------------------------------------------- A11 inc.3: lettura generica dei byte
def _leggi_byte_e01(s, ctx, n, max_bytes=None):
    """Apritore 'e01' (pyewf+pytsk3): registrato qui perché richiede librerie pesanti."""
    if pytsk3 is None:
        raise RuntimeError("pytsk3 non disponibile: impossibile leggere byte E01")
    fs = ctx["fs_per_offset"].get(s["offset"])
    if fs is None:
        fs = pytsk3.FS_Info(ctx["img"], offset=s["offset"])
        ctx["fs_per_offset"][s["offset"]] = fs
    voce = fs.open_meta(inode=s["inode"])
    size = s.get("size")
    if size is None:
        size = voce.info.meta.size
    if n is not None:
        return voce.read_random(0, min(n, size))
    limit = get_max_file_bytes() if max_bytes is None else int(max_bytes)
    if limit and limit > 0 and size > limit:
        raise FileSizeLimitError(f"voce E01 inode={s['inode']} di {size} byte supera il limite {limit}")
    return voce.read_random(0, size)


registra_lettore("e01", _leggi_byte_e01)


def apri_contesto_e01(nome_evidenza):
    """Apre un E01 (per nome relativo in test_data) e restituisce (ctx, chiudi)."""
    img = open_e01(os.path.join(TEST_DATA_DIR, nome_evidenza))
    return {"img": img, "fs_per_offset": {}}, img.close


def apri_contesto_archivio(percorso):
    """Apre uno zip o un tar (estratti FFS/UFDR) e restituisce (ctx, chiudi)."""
    if zipfile.is_zipfile(percorso):
        z = zipfile.ZipFile(percorso)
        return {"zip": z}, z.close
    t = tarfile.open(percorso)
    return {"tar": t}, t.close


def _da_estrarre(r):
    """File con contenuto testuale estraibile e con una sorgente di byte, non duplicato."""
    return bool(r.get("sorgente") and r.get("categoria") in ("documento", "contenitore")
                and not r.get("duplicato_di"))


def estrai_da_inventario(records, apri_contesto):
    """
    Estrae il testo da QUALUNQUE evidenza: raggruppa le voci per evidenza, apre il contesto
    (apri_contesto(nome) -> (ctx, chiudi)) e per ogni voce chiama estrai() sui byte letti con
    leggi_byte(). Riusa la stessa estrai() della pipeline E01: cambia solo COME si ottengono i byte.
    """
    da_estrarre = [r for r in records if _da_estrarre(r)]
    print(f"Voci da estrarre (documenti + contenitori): {len(da_estrarre)}")
    gruppi = {}
    for r in da_estrarre:
        gruppi.setdefault(r.get("evidenza") or "", []).append(r)
    testi = []
    for nome, gruppo in gruppi.items():
        ctx, chiudi = apri_contesto(nome)
        try:
            for record in gruppo:
                prodotti = estrai(record, leggi_byte(record, ctx))
                principale = prodotti[0]
                stato = principale["errore"] or f'{principale["metodo"]}, {len(principale["testo"] or "")} caratteri'
                figli = len(prodotti) - 1
                print(f"  {record['percorso']}: {stato}" + (f"  (+{figli} incorporati)" if figli else ""))
                testi.extend(prodotti)
        finally:
            chiudi()
    return testi


# ================================================================ MAIN
import argparse


def main():
    ap = argparse.ArgumentParser(description="Estrae il testo da un inventario (E01 o archivio FFS/UFDR).")
    ap.add_argument("--inventario", default=os.path.join(OUTPUT_DIR, "inventario.jsonl"),
                    help="JSONL delle voci (default: l'inventario E01)")
    ap.add_argument("--tipo", choices=["e01", "archivio", "ab", "ios_cifrato", "dfvfs"], default="e01",
                    help="come aprire l'evidenza")
    ap.add_argument("--archivio", help="percorso dell'evidenza (zip/tar/.ab/immagine) o cartella del backup iOS")
    ap.add_argument("--password", help="password dell'evidenza, se cifrata (.ab, backup iOS, disco)")
    a = ap.parse_args()
    inventario = carica_jsonl(a.inventario)

    tika_proc = avvia_tika()
    if tika_attivo():
        print(f"Tika attivo su {TIKA_URL}" + (" (avviato dallo script)" if tika_proc else ""))
    else:
        print(f"ATTENZIONE: Tika non attivo su {TIKA_URL} e TIKA_SERVER_JAR non impostata: "
              f"Office e contenitori verranno marcati come non estratti.")

    if a.tipo == "e01":
        apri = apri_contesto_e01                              # evidenza = percorso relativo in test_data
    elif a.tipo == "archivio":
        if not a.archivio:
            raise SystemExit("--tipo archivio richiede --archivio <percorso dello zip/tar>")
        apri = lambda _nome: apri_contesto_archivio(a.archivio)
    else:                                                    # ab / ios_cifrato / dfvfs: via common/contesti.py
        if not a.archivio:
            raise SystemExit(f"--tipo {a.tipo} richiede --archivio <percorso dell'evidenza>")
        apri = lambda _nome: apri_contesto_altri({"tipo": a.tipo, "percorso": a.archivio, "password": a.password})

    try:
        testi = estrai_da_inventario(inventario, apri)
    finally:
        ferma_tika(tika_proc)

    nome_out = "testi.jsonl" if a.tipo == "e01" else "testi_" + os.path.splitext(os.path.basename(a.inventario))[0] + ".jsonl"
    percorso_out = os.path.join(OUTPUT_DIR, nome_out)
    with open(percorso_out, "w", encoding="utf-8") as f:
        for t in testi:
            f.write(json.dumps(t, ensure_ascii=False) + "\n")
    print(f"\nScritti {len(testi)} record in {percorso_out}")

    # --- verifica con la ground truth di nps-2010-emails (solo per l'inventario E01) ---
    attese, trovate = set(), set()
    if a.tipo == "e01":
        REGEX_EMAIL = r"[\w.+-]+@[\w-]+\.[\w.]+"
        with open(os.path.join(TEST_DATA_DIR, "01_dischi", "nps-2010-emails.txt"), encoding="utf-8") as f:
            attese = set(re.findall(REGEX_EMAIL, f.read()))
        for t in testi:
            trovate |= set(re.findall(REGEX_EMAIL, t["testo"] or ""))
        print(f"\nEmail ritrovate: {len(trovate & attese)}/{len(attese)}")
        print("Mancanti:", *sorted(attese - trovate), sep="\n  ")

    # --- riepilogo di copertura ---
    elaborate = [r for r in inventario if _da_estrarre(r)]
    letti = [t for t in testi if t["testo"]]
    sezioni = {
        "voci_elaborate": len(elaborate),
        "record_prodotti": len(testi),
        "record_figli": sum(1 for t in testi if t["genitore_id"]),      # oggetti incorporati trovati (F7)
        "record_con_testo": len(letti),
        "metodi": riepilogo(testi, "metodo", "content_type", titolo="Come è stato estratto il testo"),
        "errori": riepilogo([t for t in testi if t["errore"]], "mime", "errore", titolo="Non estratti"),
        "con_avvisi": sum(1 for t in testi if t["avvisi"]),             # estratti "con riserva": da controllare
    }
    if a.tipo == "e01":
        sezioni["ground_truth_email"] = {"attese": len(attese), "trovate": len(trovate & attese),
                                         "mancanti": sorted(attese - trovate)}
    salva_riepilogo(os.path.join(OUTPUT_DIR, "riepilogo_testi.json"), "estrai_testo", ESTRATTORE, sezioni)


if __name__ == "__main__":
    main()
