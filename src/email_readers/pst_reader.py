#!/usr/bin/env python3
'''
Tappa A9 - Lettore di archivi di posta PST/OST (Microsoft Outlook) con pypff (libpff).

Obiettivo minimo: l'ALBERO delle cartelle di posta. In piu' estrae i
messaggi (mittente, destinatari dagli header, oggetto, data, anteprima del corpo) e conta
gli allegati. Un PST "compressible encryption" (bCryptMethod=1) non ha password: pypff lo
apre da solo; con password (bCryptMethod=2, raro) non e' gestito.

I destinatari (To/Cc) si ricavano dagli header di trasporto RFC822 (stdlib `email`), piu'
affidabili delle proprieta' MAPI. Le date (delivery/submit) sono gia' datetime UTC.

Output: albero a schermo (via common/albero) + <out> JSONL (un record per messaggio).
Uso:  poetry run python3 pst_reader.py --pst <file.pst> [--out output/email.jsonl] [--corpo 500]
'''
import os
import sys
import json
import email
import argparse
import mimetypes
from email.header import decode_header, make_header
from email.utils import getaddresses

import pypff

import html
import re

_dir = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_dir, "..", "common"))
from albero import stampa_albero
from forense_io import FileSizeLimitError, get_max_file_bytes, log_forense
import tempi   # serializzazione timestamp centralizzata (precisione sub-secondo)

_log = log_forense("email_readers.pst_reader")

OUTPUT_DIR = os.path.join(_dir, "output")

_TAG_SCRIPT_STYLE_RE = re.compile(r"<(script|style)\b[^>]*>.*?</\1>", re.IGNORECASE | re.DOTALL)
_TAG_HTML_RE = re.compile(r"<[^>]+>")
_RTF_DEST_RE = re.compile(r"\{\\(?:fonttbl|colortbl|stylesheet|info|pict|object|header|footer|footnote)[^{}]*(?:\{[^{}]*\}[^{}]*)*\}", re.IGNORECASE | re.DOTALL)
_RTF_CTRL_RE = re.compile(r"\\(?:par|line|tab)\b|\\[a-zA-Z]+-?\d* ?|\\'[0-9a-fA-F]{2}|[{}]")


def _data(msg):
    """Prima data disponibile (consegna, poi invio), come ISO UTC."""
    for attr in ("delivery_time", "client_submit_time", "creation_time"):
        try:
            dt = getattr(msg, attr)
            if dt:
                return tempi.iso_utc(dt)
        except Exception:
            pass
    return None


def _norm_indirizzi(valore):
    """Normalizza una lista di indirizzi: decodifica gli encoded-word e pulisce gli spazi."""
    if not valore:
        return None
    fuori = []
    for nome, addr in getaddresses([valore]):
        try:
            nome = str(make_header(decode_header(nome))) if nome else ""
        except Exception:
            pass
        fuori.append(f"{nome} <{addr}>".strip() if addr else nome.strip())
    return "; ".join(x for x in fuori if x) or None


def _headers(msg):
    """Da/To/Cc parsati dagli header di trasporto (se presenti), indirizzi normalizzati."""
    try:
        raw = msg.transport_headers
    except Exception:
        raw = None
    if not raw:
        return {}
    em = email.message_from_string(raw)
    return {"da": _norm_indirizzi(em.get("From")), "a": _norm_indirizzi(em.get("To")),
            "cc": _norm_indirizzi(em.get("Cc"))}


def _html_a_testo(raw):
    s = raw.decode("utf-8", "replace") if isinstance(raw, (bytes, bytearray)) else str(raw)
    s = _TAG_SCRIPT_STYLE_RE.sub(" ", s)
    s = re.sub(r"<(?:br|p|div|li|tr)\b[^>]*>", "\n", s, flags=re.IGNORECASE)
    s = _TAG_HTML_RE.sub(" ", s)
    s = html.unescape(s)
    return re.sub(r"[ \t\r\f\v]+", " ", s).strip()


def _rtf_a_testo(raw):
    s = raw.decode("cp1252", "replace") if isinstance(raw, (bytes, bytearray)) else str(raw)
    s = _RTF_DEST_RE.sub(" ", s)
    s = s.replace("\\par", "\n").replace("\\line", "\n").replace("\\tab", "\t")
    s = _RTF_CTRL_RE.sub("", s)
    return re.sub(r"[ \t\r\f\v]+", " ", s).strip()


def _corpo(msg, limite):
    """Anteprima del corpo testuale (plain_text con fallback HTML/RTF, troncato a `limite`)."""
    s = ""
    for attr, conv in (("plain_text_body", None), ("html_body", _html_a_testo), ("rtf_body", _rtf_a_testo)):
        try:
            b = getattr(msg, attr, None)
        except Exception as exc:
            _log.debug("lettura %s fallita: %s", attr, exc)
            b = None
        if not b:
            continue
        if conv is not None:
            s = conv(b)
        else:
            s = (b.decode("utf-8", "replace") if isinstance(b, (bytes, bytearray)) else str(b)).strip()
        if s:
            break
    if not s:
        return None
    return s[:limite] if (limite and len(s) > limite) else s


# estensioni "forensi" preferite dove `mimetypes` è ambiguo o manca
_EXT_MIME = {
    "application/zip": ".zip", "application/pdf": ".pdf",
    "image/jpeg": ".jpg", "image/png": ".png", "image/gif": ".gif",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": ".xlsx",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": ".pptx",
    "application/msword": ".doc", "application/vnd.ms-excel": ".xls",
    "application/x-ole-storage": ".doc", "application/CDFV2": ".doc",
    "text/plain": ".txt", "text/html": ".html",
}


def _estensione(mime):
    """Estensione di file dal mime (firma): mappa curata, poi la libreria standard; '' se ignoto."""
    return _EXT_MIME.get(mime) or mimetypes.guess_extension(mime or "") or ""


def _mime_allegato(primi_byte):
    """Mime dalla FIRMA dei primi byte (libmagic, via common/tipo_file); None se non disponibile."""
    try:
        import tipo_file
        mime, _ = tipo_file.mime_e_categoria(primi_byte)
        return mime
    except Exception:
        return None


def _allegati(msg):
    """(numero_allegati, [{nome, dimensione, tipo, idx}]) in modo difensivo: pypff a volte lancia
    OSError qui e spesso NON fornisce il nome (name=None) -> fallback 'allegato-N'. Quando il nome
    manca di estensione, la propone dalla FIRMA dei primi byte (così lo ZIP/PDF è riconoscibile).
    `idx` è l'indice con cui poi si rileggono i byte (vedi `leggi_allegato`)."""
    try:
        n = msg.number_of_attachments
    except Exception:
        return None, []
    out = []
    for i in range(n):
        nome, dim, mime = None, None, None
        try:
            a = msg.get_attachment(i)
            nome = getattr(a, "name", None)
            try:
                dim = a.get_size()
            except Exception:
                dim = None
            try:                                   # sniff dei primi byte per tipo/estensione
                mime = _mime_allegato(bytes(a.read_buffer(min(dim or 512, 512))))
            except Exception:
                mime = None
        except Exception:
            pass
        nome = nome or f"allegato-{i + 1}"
        if mime and not os.path.splitext(nome)[1]:   # nome senza estensione -> proponila dalla firma
            nome += _estensione(mime)
        out.append({"nome": nome, "dimensione": dim, "tipo": mime, "idx": i})
    return n, out


def _trova_messaggio(folder, msg_id, visti=None, depth=0, max_depth=256):
    """Cerca ricorsivamente nel PST il messaggio con quell'identificatore pypff; None se assente."""
    if depth >= max_depth:
        _log.warning("profondità massima (%d) superata cercando messaggio %s", max_depth, msg_id)
        return None
    if visti is None:
        visti = set()
    try:
        fid = folder.get_identifier()
    except Exception:
        fid = None
    if fid is not None:
        if fid in visti:
            _log.warning("ciclo cartelle rilevato in PST (identifier=%s)", fid)
            return None
        visti.add(fid)

    for i in range(folder.get_number_of_sub_messages()):
        try:
            m = folder.get_sub_message(i)
        except Exception as exc:
            _log.warning("sub-messaggio #%d non leggibile: %s", i, exc)
            continue
        if m.get_identifier() == msg_id:
            return m
    for i in range(folder.get_number_of_sub_folders()):
        try:
            sf = folder.get_sub_folder(i)
        except Exception as exc:
            _log.warning("sub-cartella #%d non leggibile: %s", i, exc)
            continue
        t = _trova_messaggio(sf, msg_id, visti, depth + 1, max_depth)
        if t is not None:
            return t
    return None


def leggi_allegato(path, msg_id, idx, max_bytes=None):
    """Byte dell'allegato `idx` del messaggio con identificatore `msg_id` in un PST/OST: riapre il
    file, naviga all'elemento e ne legge il buffer entro il limite byte. Lancia LookupError se assente."""
    limite = get_max_file_bytes() if max_bytes is None else max_bytes
    f = pypff.file()
    f.open(path)
    try:
        m = _trova_messaggio(f.get_root_folder(), int(msg_id))
        if m is None:
            raise LookupError(f"messaggio {msg_id} non trovato nel PST")
        a = m.get_attachment(int(idx))
        size = a.get_size()
        if limite and size > limite:
            raise FileSizeLimitError(f"allegato PST msg={msg_id} idx={idx}: {size} byte > limite {limite}")
        return bytes(a.read_buffer(size))
    finally:
        f.close()


def raccogli(folder, prefisso, voci, messaggi, corpo_limite, visti=None, depth=0, max_depth=256):
    """Scorre ricorsivamente le cartelle con protezione cicli: alimenta l'albero (voci) e i messaggi."""
    if depth >= max_depth:
        _log.warning("profondità massima (%d) raggiunta su %s", max_depth, prefisso)
        return
    if visti is None:
        visti = set()
    try:
        fid = folder.get_identifier()
    except Exception:
        fid = None
    if fid is not None:
        if fid in visti:
            _log.warning("ciclo cartelle PST ignorato su %s (identifier=%s)", prefisso, fid)
            return
        visti.add(fid)

    nome = folder.get_name() or "(root)"
    cartella = f"{prefisso}/{nome}" if prefisso else nome
    voci.append({"percorso": cartella, "tipo": "cartella"})
    for i in range(folder.get_number_of_sub_messages()):
        try:
            m = folder.get_sub_message(i)
        except Exception as exc:
            _log.warning("messaggio #%d in %s non leggibile: %s", i, cartella, exc)
            continue
        oggetto = (getattr(m, "subject", None) or "").strip()
        hid = m.get_identifier()
        etichetta = (oggetto[:60] or "(senza oggetto)").replace("/", "⁄").replace("\n", " ")
        voci.append({"percorso": f"{cartella}/[{hid}] {etichetta}", "tipo": "file"})
        h = _headers(m)
        n_att, lista_att = _allegati(m)
        messaggi.append({"artefatto": "email", "cartella": cartella, "id": hid,
                         "oggetto": oggetto or None, "mittente": getattr(m, "sender_name", None),
                         "da": h.get("da"), "a": h.get("a"), "cc": h.get("cc"),
                         "data": _data(m), "n_allegati": n_att,
                         "allegati": lista_att or None, "corpo": _corpo(m, corpo_limite),
                         "derivato": True})
    for i in range(folder.get_number_of_sub_folders()):
        try:
            sf = folder.get_sub_folder(i)
        except Exception as exc:
            _log.warning("sottocartella #%d in %s non leggibile: %s", i, cartella, exc)
            continue
        raccogli(sf, cartella, voci, messaggi, corpo_limite, visti, depth + 1, max_depth)


def leggi_pst(path, corpo_limite=500):
    """Apre un PST/OST e restituisce (voci, messaggi): l'albero delle cartelle+messaggi e la lista
    dei messaggi (mittente/destinatari/data/corpo/allegati). bCryptMethod=1 non ha password.
    Punto d'ingresso programmatico per la GUI."""
    f = pypff.file()
    f.open(path)
    try:
        voci, messaggi = [], []
        raccogli(f.get_root_folder(), "", voci, messaggi, corpo_limite)
    finally:
        f.close()
    return voci, messaggi


def main():
    ap = argparse.ArgumentParser(description="Legge un PST/OST: albero cartelle + messaggi (pypff).")
    ap.add_argument("--pst", required=True, help="percorso del file .pst/.ost")
    ap.add_argument("--out", default=os.path.join(OUTPUT_DIR, "email.jsonl"))
    ap.add_argument("--corpo", type=int, default=500, help="caratteri di anteprima del corpo (0 = tutto)")
    a = ap.parse_args()

    voci, messaggi = leggi_pst(a.pst, a.corpo)

    print(f"Cartelle: {sum(1 for v in voci if v['tipo'] == 'cartella')}  |  messaggi: {len(messaggi)}\n")
    stampa_albero(voci)

    os.makedirs(OUTPUT_DIR, exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as fh:
        for m in messaggi:
            fh.write(json.dumps(m, ensure_ascii=False) + "\n")
    print(f"\nScritti {len(messaggi)} messaggi in {a.out}")

    per_cartella = {}
    for m in messaggi:
        per_cartella[m["cartella"]] = per_cartella.get(m["cartella"], 0) + 1
    print("Messaggi per cartella:",
          {k: v for k, v in sorted(per_cartella.items(), key=lambda x: -x[1]) if v})
    con_allegati = sum(1 for m in messaggi if (m["n_allegati"] or 0) > 0)
    print(f"Messaggi con allegati: {con_allegati}")
    print("\nEsempi:")
    for m in messaggi[:5]:
        print(f"  [{m['cartella']}] {m['data']}  {m['mittente']!r} -> {m['a']!r}")
        print(f"       {str(m['oggetto'])!r}: {str(m['corpo'])[:60]!r}")


if __name__ == "__main__":
    main()
