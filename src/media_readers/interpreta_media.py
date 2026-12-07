#!/usr/bin/env python3
"""
interpreta_media.py — Fase 1 (immagini): EXIF + pHash + OCR (Tesseract) +
lettura multimodale (Qwen2.5-VL via Ollama) con confidence ibrida.

Prototipo su CARTELLA di immagini. La logica di interpretazione e' agnostica dalla
sorgente: in seguito si collega all'inventario F10 (inventario.jsonl) e ai lettori
mobile cambiando solo come si ottengono i byte dell'immagine.

Uso:
    poetry run python3 interpreta_media.py <cartella> [--out output/media.jsonl] [--lang eng] [--no-vlm]

Richiede: pillow, imagehash, pytesseract (+ tesseract di sistema), requests;
Ollama con il modello qwen2.5vl:7b (variabile OLLAMA_VLM per cambiarlo).
"""
import os
import sys
import json
import argparse
import hashlib
import base64
import io
import re
import datetime
from pathlib import Path

import requests
import PIL
from PIL import Image, ExifTags
import imagehash
import pytesseract

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "common"))
from sorgente_byte import leggi_byte          # A11 inc.3: media su qualunque evidenza
from contesti import apri_contesto
from forense_io import FileSizeLimitError, get_max_file_bytes, log_forense, read_bounded

_log = log_forense("media_readers.interpreta_media")
# Protezione contro decompression bomb (pixel/immagine enormi in Pillow)
Image.MAX_IMAGE_PIXELS = int(os.environ.get("APP_MAX_IMAGE_PIXELS", str(89_478_485)))

# F1: decoder HEIC. pi-heif è il pacchetto SOLO-decoder (libheif + libde265, entrambi LGPL);
# NON include l'encoder x265 (GPL), che servirebbe solo per SALVARE .heic — un tool forense legge.
# Registrando l'opener, le foto .heic di iOS passano da `Image.open` come ogni altra immagine.
try:
    import pi_heif
    pi_heif.register_heif_opener()
    _HEIF_OK = True
except Exception:                 # senza pi-heif le .heic restano 'saltato' (benigno), non un errore
    _HEIF_OK = False

OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://localhost:11434")
VLM_MODEL = os.environ.get("OLLAMA_VLM", "qwen2.5vl:7b")


# ---------- EXIF (deterministico; vuoto sui PNG sintetici, utile sulle foto reali) ----------
def _gps_to_deg(val, ref):
    if not val:
        return None
    try:
        d, m, s = [float(x) for x in val]
        deg = d + m / 60 + s / 3600
        return -deg if ref in ("S", "W") else deg
    except Exception:
        return None


def estrai_exif(img):
    out = {}
    try:
        exif = img.getexif()
    except Exception:
        return out
    if not exif:
        return out
    tags = {ExifTags.TAGS.get(k, k): v for k, v in exif.items()}
    for campo in ("DateTimeOriginal", "DateTime", "Make", "Model"):
        if campo in tags:
            out[campo] = str(tags[campo]).strip("\x00 ")
    try:
        gps = exif.get_ifd(ExifTags.IFD.GPSInfo)
    except Exception:
        gps = None
    if gps:
        g = {ExifTags.GPSTAGS.get(k, k): v for k, v in gps.items()}
        lat = _gps_to_deg(g.get("GPSLatitude"), g.get("GPSLatitudeRef"))
        lon = _gps_to_deg(g.get("GPSLongitude"), g.get("GPSLongitudeRef"))
        if lat is not None and lon is not None:
            out["GPS"] = {"lat": round(lat, 6), "lon": round(lon, 6)}
    return out


# ---------- OCR deterministico (Tesseract): testo + confidence media per-parola ----------
def ocr_tesseract(img, lang="eng"):
    """Compat: delega al motore Tesseract pluggable (la logica vive ora in `ocr_motori`)."""
    import ocr_motori
    return ocr_motori.TesseractOCR().riconosci(img, lang)


# ---------- lettura multimodale (VLM via Ollama): output JSON, marcato 'derivato' ----------
PROMPT_VLM = (
    "Sei un assistente forense. Osserva l'immagine (documento, schermata o foto). "
    "Rispondi SOLO con JSON valido con le chiavi: "
    '"tipo_documento" (es. patente, carta, schermata chat, foto, altro), '
    '"testo_visibile" (tutto il testo leggibile come stringa), '
    '"campi" (oggetto con coppie campo:valore quando presenti, es. nome, data_nascita, numero), '
    '"confidenza" (numero tra 0 e 1 sulla tua sicurezza complessiva).'
)


def leggi_vlm(img_bytes):
    payload = {
        "model": VLM_MODEL,
        "prompt": PROMPT_VLM,
        "images": [base64.b64encode(img_bytes).decode()],
        "stream": False,
        "format": "json",            # Ollama forza JSON valido
        "options": {"temperature": 0},
    }
    try:
        r = requests.post(f"{OLLAMA_URL}/api/generate", json=payload, timeout=180)
        r.raise_for_status()
        dati = json.loads(r.json().get("response", "") or "{}")
    except Exception as e:
        return {"errore": f"vlm: {e}", "derivato": True}
    dati["derivato"] = True          # output non deterministico: lead, non prova
    return dati


# ---------- confidence ibrida (segnali separati, non un numero opaco) ----------
def _parole(s):
    return set(re.findall(r"[a-z0-9]+", (s or "").lower()))


def confidenza(ocr, vlm):
    ocr_conf = ocr.get("conf")
    a = _parole(ocr.get("testo"))
    b = _parole(vlm.get("testo_visibile"))
    # accordo = quanta parte del testo piu' corto e' confermata dall'altro metodo
    # (containment su parole: robusto quando un metodo legge piu' testo dell'altro)
    accordo = round(len(a & b) / min(len(a), len(b)), 3) if (a and b) else None
    tipo = (vlm.get("tipo_documento") or "").strip()
    alta = (ocr_conf or 0) >= 0.6 and (accordo or 0) >= 0.6 and bool(tipo)
    return {
        "ocr_conf": ocr_conf,
        "accordo_ocr_vlm": accordo,       # containment su parole, 0-1
        "vlm_autoriferita": vlm.get("confidenza"),
        "giudizio": "alta" if alta else "da_rivedere",
        "da_rivedere": not alta,
    }


# ---------- provenienza (strumenti + versioni, requisito F10/catena di custodia) ----------
def versioni(usa_vlm, ocr_nome="tesseract"):
    v = {
        "script": "interpreta_media.py 0.2",
        "pillow": PIL.__version__,
        "imagehash": getattr(imagehash, "__version__", "?"),
        "data_analisi": datetime.datetime.now(datetime.timezone.utc).isoformat(),
    }
    try:
        v["tesseract"] = str(pytesseract.get_tesseract_version())
    except Exception:
        v["tesseract"] = "?"
    try:
        import ocr_motori
        v["ocr"] = ocr_motori.motore_ocr(ocr_nome).versione()     # motore OCR davvero usato
    except Exception:
        v["ocr"] = ocr_nome
    if _HEIF_OK:                                      # decoder HEIC usato (provenienza/custodia)
        v["pi_heif"] = getattr(pi_heif, "__version__", "?")
    if usa_vlm:
        v["vlm"] = VLM_MODEL
    return v


def sha256(b):
    h = hashlib.sha256()
    h.update(b)
    return h.hexdigest()


EST_IMG = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff", ".heic", ".gif"}

# F1: categorie che la FIRMA (libmagic sui byte) identifica con certezza come NON-immagine.
# "sconosciuto" (octet-stream / x-empty) NON è qui: firma incerta -> si prova comunque a decodificare.
_CAT_NON_IMMAGINE = {"documento", "audio_video", "contenitore", "altro"}


def _firma_non_immagine(b):
    """F1: pre-filtro per FIRMA. Se i byte sono con CERTEZZA un non-immagine (es. un DB
    SQLite con estensione .jpg in una cache), ritorna il mime rilevato; altrimenti None
    (immagine, oppure firma incerta -> si tenta comunque `Image.open`, nessuna perdita di
    recall). Difensivo: se libmagic non è disponibile, non pre-filtra (ritorna None)."""
    try:
        from tipo_file import mime_e_categoria
        mime, categoria = mime_e_categoria(b[:4096])
    except Exception:
        return None
    return mime if categoria in _CAT_NON_IMMAGINE else None


def interpreta_una(b, ident, mime, usa_vlm, lang, ver, ocr_motore=None, usa_ocr=True):
    """Interpreta i byte di UNA immagine (EXIF + pHash + OCR opzionale + VLM opzionale + confidence).
    `ocr_motore`: motore OCR da usare (vedi `ocr_motori`); None -> Tesseract (default).
    Quando `usa_ocr=False`, EXIF, pHash e SHA-256 sono sempre estratti ma nessun motore OCR viene eseguito."""
    rec = {"id": ident, "percorso": ident, "sha256": sha256(b), "mime": mime, "estrattore": ver, "avvisi": []}
    if usa_ocr and ocr_motore is None:
        import ocr_motori
        ocr_motore = ocr_motori.motore_ocr("tesseract")
    limite = get_max_file_bytes()
    if limite and len(b) > limite:
        rec["errore"] = f"immagine {ident}: dimensione {len(b)} byte oltre il limite ({limite})"
        return rec
    firma = _firma_non_immagine(b)       # F1: byte non d'immagine (estensione fuorviante) -> benigno
    if firma is not None:                # niente Image.open: più veloce e nessun byte ostile ai parser
        rec["saltato"] = (f"la firma indica un non-immagine ({firma}); "
                          f"mime dichiarato: {mime or 'sconosciuto'}")
        return rec
    try:
        with Image.open(io.BytesIO(b)) as img:
            img.load()
            rec["exif"] = estrai_exif(img)
            rec["phash"] = str(imagehash.phash(img))
            rec["ocr"] = ocr_motore.riconosci(img, lang) if usa_ocr else {}
        rec["vlm"] = {} if not usa_vlm else leggi_vlm(b)
        rec["confidenza"] = confidenza(rec["ocr"], rec["vlm"])
    except Image.DecompressionBombError as e:
        _log.warning("decompression bomb bloccata su %s: %s", ident, e)
        rec["errore"] = f"decompression bomb bloccata: {e}"
    except Image.UnidentifiedImageError:
        # Non e' un'immagine decodificabile: file non-immagine con estensione d'immagine
        # (cache/thumbnail), oppure formato non supportato (es. HEIC senza plugin pillow-heif).
        # Fallimento BENIGNO: va segnalato come 'saltato', non come errore di estrazione.
        rec["saltato"] = f"formato immagine non riconosciuto o non supportato (mime {mime or 'sconosciuto'})"
    except Exception as e:
        msg = str(e)
        if "cannot find loader" in msg:   # formato identificato ma privo di decoder (es. WMF): benigno
            rec["saltato"] = f"formato immagine privo di decoder ({type(e).__name__})"
        else:
            # messaggio LEGGIBILE e tracciabile: niente repr del BytesIO, ma il percorso della voce
            _log.warning("interpretazione immagine %s fallita: %s", ident, e)
            rec["errore"] = f"{type(e).__name__}: {ident}"
    return rec


def sorgenti_da_cartella(cartella):
    """(byte, identificativo, mime) per ogni immagine in una cartella (modo diretto)."""
    limite = get_max_file_bytes()
    for p in sorted(x for x in Path(cartella).rglob("*") if x.suffix.lower() in EST_IMG):
        suf = p.suffix.lower().lstrip(".")
        mime = "image/" + ("jpeg" if suf == "jpg" else suf)
        try:
            with open(p, "rb") as fh:
                yield read_bounded(fh, max_bytes=limite), str(p), mime
        except Exception as exc:
            _log.warning("lettura immagine %s fallita: %s", p, exc)
            yield None, str(p), mime


def sorgenti_da_inventario(percorso_inv, tipo, percorso_evidenza, password):
    """(byte, identificativo, mime) per ogni immagine di un'evidenza, letta via sorgente_byte.
    byte = None se la lettura fallisce (verrà segnalato nel record, non fatto sparire)."""
    with open(percorso_inv, encoding="utf-8") as fh:
        voci = [json.loads(l) for l in fh if l.strip()]
    immagini = [v for v in voci if v.get("categoria") == "immagine" and v.get("sorgente")]
    ctx, chiudi = apri_contesto({"tipo": tipo, "percorso": percorso_evidenza, "password": password})
    try:
        for v in immagini:
            ident = v.get("id") or v.get("percorso")
            try:
                yield leggi_byte(v, ctx), ident, v.get("mime") or "image/*"
            except (FileSizeLimitError, Exception) as exc:
                _log.warning("lettura byte media %s fallita: %s", ident, exc)
                yield None, ident, v.get("mime")
    finally:
        chiudi()


def main():
    ap = argparse.ArgumentParser(description="Interpreta immagini (EXIF+pHash+OCR+VLM): da cartella o da inventario di un'evidenza.")
    ap.add_argument("cartella", nargs="?", help="cartella di immagini (modo diretto)")
    ap.add_argument("--inventario", help="JSONL di un'evidenza: interpreta le immagini via sorgente_byte")
    ap.add_argument("--tipo", choices=["archivio", "ab", "ios_cifrato", "dfvfs"], help="tipo di evidenza (con --inventario)")
    ap.add_argument("--archivio", help="percorso dell'evidenza (con --inventario)")
    ap.add_argument("--password", help="password dell'evidenza, se cifrata")
    ap.add_argument("--out", default="output/media.jsonl")
    ap.add_argument("--lang", default="eng")
    ap.add_argument("--no-vlm", action="store_true", help="salta il VLM (solo EXIF/pHash/OCR)")
    ap.add_argument("--ocr", default="tesseract", help="motore OCR: tesseract (CPU) | easyocr (GPU)")
    a = ap.parse_args()

    import ocr_motori
    motore_sel = ocr_motori.motore_ocr(a.ocr)
    ver = versioni(not a.no_vlm, a.ocr)
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)

    if a.inventario:
        if not (a.tipo and a.archivio):
            sys.exit("--inventario richiede anche --tipo e --archivio")
        sorgenti = sorgenti_da_inventario(a.inventario, a.tipo, a.archivio, a.password)
    elif a.cartella:
        sorgenti = sorgenti_da_cartella(a.cartella)
    else:
        sys.exit("indica una cartella di immagini oppure --inventario (+ --tipo/--archivio)")

    n = da_rivedere = 0
    with open(a.out, "w", encoding="utf-8") as fout:
        for b, ident, mime in sorgenti:
            if b is None:
                rec = {"id": ident, "percorso": ident, "mime": mime, "estrattore": ver, "errore": "lettura byte fallita"}
            else:
                rec = interpreta_una(b, ident, mime, not a.no_vlm, a.lang, ver, ocr_motore=motore_sel)
                if rec.get("confidenza", {}).get("da_rivedere"):
                    da_rivedere += 1
            fout.write(json.dumps(rec, ensure_ascii=False) + "\n")
            n += 1
            print(f"[{n}] {str(ident)[-40:]}  "
                  f"ocr_conf={rec.get('ocr', {}).get('conf')}  "
                  f"vlm={rec.get('vlm', {}).get('tipo_documento', '-')}  "
                  f"giudizio={rec.get('confidenza', {}).get('giudizio', '-')}")
    print(f"\nFatto: {n} immagini -> {a.out}  ({da_rivedere} da rivedere)")


if __name__ == "__main__":
    main()
