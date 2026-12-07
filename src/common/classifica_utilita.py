'''
A11 - Classificazione "utilità" di una voce: utile / scartabile / da_approfondire.

Funzione pura, condivisa da tutti i lettori (E01, mobile, dischi). Data una voce
(il dict che il lettore già costruisce) restituisce (utilita, motivo_utilita).
Decide SOLO da formato e metadati, mai dal campione: nel codice ci sono solo
convenzioni reali dei sistemi ($... di NTFS, ._ di macOS, nomi noti di database),
nessun nome dei file di test.

Tre categorie:
  utile            -> contenuto direttamente leggibile (documenti, immagini, media, archivi)
  da_approfondire  -> informativo ma richiede un passo in più
                      (cifrato, eventi/log, cancellato da recuperare, database da parsare, tipo ignoto)
  scartabile       -> non porta informazione (metadati FS, vuoti, rumore, hash noti)

Cartelle e link ricevono utilita=None (sono struttura, non contenuto).

Input: un dict con i campi che il lettore possiede (tutti opzionali):
  percorso / nome, dimensione, tipo ("file"/"cartella"/"link") o tipo_voce (E01),
  categoria (se nota, es. dagli E01), destinazione (E01: testo/eventi/escluso/cifrato),
  motivo, cancellato (bool), cifrato (bool).
'''

import os
from collections import Counter

# estensione -> categoria, per i lettori che NON leggono i byte (mobile/dischi: si usa l'estensione).
# È un'ipotesi (l'estensione può mentire); il tipo "vero" via libmagic arriverà con la generalizzazione.
CATEGORIA_PER_ESTENSIONE = {
    ".pdf": "documento", ".txt": "documento", ".rtf": "documento", ".csv": "documento",
    ".doc": "documento", ".docx": "documento", ".xls": "documento", ".xlsx": "documento",
    ".ppt": "documento", ".pptx": "documento", ".pages": "documento", ".numbers": "documento",
    ".key": "documento", ".odt": "documento", ".html": "documento", ".xml": "documento",
    ".jpg": "immagine", ".jpeg": "immagine", ".png": "immagine", ".gif": "immagine",
    ".heic": "immagine", ".webp": "immagine", ".bmp": "immagine", ".tif": "immagine", ".tiff": "immagine",
    ".mp3": "audio_video", ".m4a": "audio_video", ".wav": "audio_video", ".aac": "audio_video",
    ".amr": "audio_video", ".mp4": "audio_video", ".mov": "audio_video", ".3gp": "audio_video",
    ".mkv": "audio_video", ".avi": "audio_video",
    ".zip": "contenitore", ".gz": "contenitore", ".tar": "contenitore", ".7z": "contenitore", ".rar": "contenitore",
}

# estensioni dei database delle app (contenuto strutturato: chat, sms, cronologie -> parsing)
ESTENSIONI_DATABASE = {".sqlite", ".sqlite3", ".db"}

# nomi noti di database di interesse forense (convenzioni iOS/Android, non campioni)
NOMI_DATABASE = {
    "sms.db", "chatstorage.sqlite", "mmssms.db", "msgstore.db", "addressbook.sqlitedb",
    "contacts2.db", "calllog.db", "call_history.db", "history.db", "places.sqlite", "knowledgec.db",
}

CATEGORIE_UTILI = {"documento", "immagine", "audio_video", "contenitore"}


def _nome(voce):
    """Nome del file: 'nome' se c'è, altrimenti l'ultima parte di 'percorso'."""
    if voce.get("nome"):
        return voce["nome"]
    return (voce.get("percorso") or "").rstrip("/").split("/")[-1]


def classifica_utilita(voce):
    """Restituisce (utilita, motivo_utilita). Vedi l'intestazione del modulo."""
    # cartelle e link: struttura, non contenuto (tipo per mobile/dischi, tipo_voce per E01)
    if voce.get("tipo") in ("cartella", "link") or voce.get("tipo_voce") == "cartella":
        return None, None

    nome = _nome(voce)
    nome_l = nome.lower()
    est = os.path.splitext(nome_l)[1]
    dimensione = voce.get("dimensione")
    categoria = voce.get("categoria")
    destinazione = voce.get("destinazione")

    # 1) stati espliciti: prevalgono su tutto
    if voce.get("cifrato") or destinazione == "cifrato":
        return "da_approfondire", "cifrato: serve la chiave"
    if voce.get("cancellato"):
        return "da_approfondire", "file cancellato: contenuto da recuperare"

    # 2) decisioni già prese dal lettore (E01)
    if destinazione == "escluso":
        return "scartabile", voce.get("motivo") or "escluso dallo smistamento"
    if destinazione == "eventi":
        return "da_approfondire", "fonte di eventi (timeline)"

    # 3) rumore riconoscibile (convenzioni reali dei sistemi)
    if dimensione == 0:
        return "scartabile", "file vuoto"
    if nome.startswith("._"):
        return "scartabile", "file AppleDouble di macOS"
    if nome == ".DS_Store":
        return "scartabile", "file di sistema macOS"
    if nome.startswith("$"):
        return "scartabile", "metadato del file system"

    # 4) database delle app: informativi, da parsare
    if nome_l in NOMI_DATABASE or est in ESTENSIONI_DATABASE:
        return "da_approfondire", "database di app: da parsare"

    # 5) categoria: nota (E01) o dedotta dall'estensione (mobile/dischi)
    if categoria is None:
        categoria = CATEGORIA_PER_ESTENSIONE.get(est)
    if categoria in CATEGORIE_UTILI:
        return "utile", None
    if categoria == "sconosciuto":
        return "da_approfondire", "tipo non riconosciuto"

    # 6) default: cio' che il lettore non ha smistato (destinazione "testo") NON e' "contenuto utile
    #    confermato" ma materiale da determinare. "utile" resta alle categorie di contenuto reali
    #    (gestite al punto 5). Evita di etichettare "utile" quasi ogni file generico di un disco.
    return "da_approfondire", "tipo da determinare"


def applica_utilita(voci):
    """Aggiunge 'utilita' e 'motivo_utilita' a ogni voce della lista (in place). Restituisce la lista."""
    for v in voci:
        v["utilita"], v["motivo_utilita"] = classifica_utilita(v)
    return voci


def conteggio_utilita(voci):
    """Conta le voci per categoria di utilità (per il riepilogo a video / JSON)."""
    return dict(Counter(v.get("utilita") for v in voci))
