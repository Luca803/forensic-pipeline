'''
Stato dell'app (modello puro, testabile senza widget). La UI NiceGUI legge/aggiorna questo stato;
le funzioni qui sotto non toccano i widget, così la logica si prova con pytest.
'''
import os
import json
import re
from dataclasses import dataclass, field


@dataclass
class StatoApp:
    percorso: str = ""
    evidenze: list = field(default_factory=list)       # list[Evidenza]
    voci: dict = field(default_factory=dict)           # evidenza_id -> list[Voce]
    selezione: dict = field(default_factory=dict)      # evidenza_id -> set(nomi estrattori)
    conteggi: dict = field(default_factory=dict)       # evidenza_id -> {nome estrattore: n_voci|None}
    caso_dir: str = ""
    passo: int = 1                                     # 1 Apri · 2 Resoconto+estrazione · 3 Risultati
    usa_vlm_media: bool = False                        # leggere le immagini anche col VLM (Qwen-VL, locale): opt-in
    con_hash: bool = False                             # calcolare gli hash dei file in analisi: opt-in (legge ogni file: lento)
    pesantezza: str = "bilanciata"                     # thread degli estrattori paralleli (media/testo): leggera|bilanciata|intensa|massima
    ocr_engine: str = "tesseract"                      # motore OCR dei media: tesseract (CPU) | easyocr (GPU)


def stato_da_scopri(evidenze, percorso=""):
    """Costruisce lo stato iniziale dal risultato di `scopri` (passo 1)."""
    return StatoApp(percorso=percorso, evidenze=list(evidenze), passo=1)


def nome_caso_univoco(percorso, base_dir):
    """Percorso di un caso NUOVO e non ancora esistente, derivato dal nome dell'evidenza caricata:
    <base_dir>/<nome>.caso, poi <nome>-2.caso, ... Evita che estrazioni diverse si accumulino nella
    stessa cartella (prima il nome era fisso 'caso1.caso' e i record si sommavano al caso esistente)."""
    grezzo = os.path.basename(str(percorso or "").rstrip("/")) or "caso"
    nome = re.sub(r"[^\w.-]+", "_", grezzo).strip("_.") or "caso"
    cand = os.path.join(base_dir, f"{nome}.caso")
    i = 2
    while os.path.exists(cand):
        cand = os.path.join(base_dir, f"{nome}-{i}.caso")
        i += 1
    return cand


def descrivi_stima(conteggi, selezione, pesantezza="bilanciata"):
    """Riga di stima dei tempi per il Resoconto, es.
    '⏱ Stima: ~1,5 ore–4,3 ore · dominata da «media» (21695 voci) · molto approssimativa';
    '' se non c'è nulla di selezionato/stimabile. `pesantezza` -> thread: abbassa (in modo
    conservativo, così la stima resta >= tempo reale) il costo di media/testo."""
    from app.motore import stima
    from app.motore.estrattori import paralleli
    lo, hi, dom = stima.stima_intervallo(conteggi, selezione,
                                         workers=paralleli.thread_da_pesantezza(pesantezza))
    if hi <= 0:
        return ""
    riga = f"⏱ Stima: ~{stima.tempo_umano(lo)}–{stima.tempo_umano(hi)}"
    if dom:
        n = (conteggi or {}).get(dom)
        riga += f" · dominata da «{dom}»" + (f" ({n} voci)" if n else "")
    return riga + " · molto approssimativa"


def opzioni_estrazione(stato):
    """Opzioni per-estrattore da passare a `Facciata.estrai` (chiave = nome estrattore).
    VLM sui media spento di default; `workers` (media e testo) dal preset di pesantezza scelto."""
    from app.motore.estrattori import paralleli
    w = paralleli.thread_da_pesantezza(getattr(stato, "pesantezza", "bilanciata"))
    return {"media": {"usa_vlm": bool(getattr(stato, "usa_vlm_media", False)), "workers": w,
                      "ocr": getattr(stato, "ocr_engine", "tesseract")},
            "testo": {"workers": w}}


def motori_ocr_ui():
    """Coppie (valore, etichetta) per il selettore del motore OCR, dai soli motori disponibili
    (Tesseract sempre; EasyOCR se installato). L'etichetta dice CPU/GPU."""
    from app.motore import _percorsi
    _percorsi.aggiungi_src()
    import ocr_motori
    out = []
    for nome in ocr_motori.motori_disponibili():
        if nome == "tesseract":
            out.append(("tesseract", "Tesseract (CPU)"))
        elif nome == "easyocr":
            gpu = getattr(ocr_motori.motore_ocr("easyocr"), "gpu", False)
            out.append(("easyocr", "EasyOCR (GPU)" if gpu else "EasyOCR (CPU)"))
        else:
            out.append((nome, nome))
    return out


# --- categorie "umane" dei record (per le pillole-filtro dei Risultati) ---
# Mappa i `tipo_record` grezzi (dai parser) a poche famiglie comprensibili. I win_* -> Sistema.
_MAPPA_CATEGORIA = {
    "messaggio": "messaggi",
    "notifica": "notifiche",
    "chiamata": "chiamate",
    "contatto": "contatti",
    "email": "email",
    "posizione": "posizioni", "posizione_significativa": "posizioni", "visita": "posizioni",
    "evento": "eventi",
    "uso_app": "uso_app", "sessione_app": "uso_app", "dispositivo": "sistema",
    "evento_biome": "attivita", "evento_knowledgec": "attivita",
    "cronologia": "web", "download": "web", "bookmark": "web",
    "account": "account", "credenziale": "account", "autofill": "account",
    "wifi": "account", "bluetooth": "account",
    "allenamento": "salute",
    "foto": "foto", "media": "foto",
    "testo": "testo",
    "evento_plaso": "timeline",
    "record_cancellato": "cancellati", "file_carvato": "cancellati",
    "errore": "errori",
}

ETICHETTE_CATEGORIA = {
    "messaggi": "💬 Messaggi", "chiamate": "📞 Chiamate", "contatti": "👤 Contatti",
    "email": "✉️ Email", "posizioni": "📍 Posizioni", "eventi": "📅 Eventi",
    "uso_app": "📱 Uso app", "attivita": "🧬 Attività (iOS)", "web": "🌐 Web", "account": "🔑 Account/Reti",
    "salute": "❤️ Salute", "foto": "🖼️ Foto/Media", "testo": "📄 Testo",
    "timeline": "🕑 Timeline (Plaso)", "notifiche": "🔔 Notifiche",
    "sistema": "🖥️ Sistema", "cancellati": "🗑️ Cancellati",
    "errori": "⚠️ Errori", "altro": "📦 Altro",
}

_ORDINE_CATEGORIA = ["messaggi", "notifiche", "chiamate", "contatti", "email", "posizioni", "eventi",
                     "uso_app", "attivita", "web", "account", "salute", "foto", "testo", "timeline",
                     "sistema", "cancellati", "altro", "errori"]


# riconoscimento "umano" dell'evidenza caricata, per l'anteprima del caso (emoji + etichetta)
_TIPI_EVIDENZA = {
    "ios": ("📱", "Backup iPhone/iPad (iTunes)"),
    "ios_cifrato": ("📱", "Backup iPhone/iPad (iTunes)"),
    "android_ab": ("🤖", "Backup Android (adb)"),
    "ffs": ("📁", "Estrazione file system (FFS)"),
    "ufdr": ("🔍", "Report Cellebrite (UFDR)"),
    "ewf": ("💽", "Immagine disco (EWF/E01)"),
    "dfvfs": ("💽", "Immagine disco (dfVFS)"),
    "pst": ("✉️", "Archivio email Outlook (PST/OST)"),
}


def descrivi_evidenza(ev):
    """(emoji, etichetta) amichevole di cosa è l'evidenza caricata, dall'adattatore; per l'anteprima
    indipendente da tabella/albero (es. '📱 Backup iPhone/iPad (iTunes) · cifrato')."""
    ev = ev or {}
    emoji, etich = _TIPI_EVIDENZA.get(ev.get("adattatore") or "",
                                      ("📦", ev.get("formato") or "Evidenza"))
    if ev.get("cifrato"):
        etich += " · cifrato"
    return emoji, etich


def evidenze_da_caso(evidenze_dict):
    """Ricostruisce gli oggetti `Evidenza` dai dict di `Caso.leggi_evidenze()`, per ripopolare
    `st.evidenze` quando si riapre un caso: così l'anteprima/apertura dei byte funziona anche
    fuori dalla sessione di estrazione. Le evidenze salvate sono per definizione già gestite."""
    from app.motore.modello import Evidenza
    return [Evidenza(id=d.get("id"), percorso=d.get("percorso"), formato=d.get("formato") or "",
                     cifrato=bool(d.get("cifrato")), adattatore=d.get("adattatore"),
                     gestito=True, meta=d.get("meta") or {}) for d in (evidenze_dict or [])]


def voci_per_evidenza(voci):
    """Indicizza una lista di `Voce` per evidenza (evidenza_id -> [Voce]), come `st.voci`."""
    per = {}
    for v in voci or []:
        per.setdefault(v.evidenza_id, []).append(v)
    return per


def allegati_di(dati):
    """Lista uniforme degli allegati di un record email: [{nome, dimensione, idx}].
    Tollera il formato nuovo (dict), quello vecchio (solo nomi) e l'assenza."""
    out = []
    for i, a in enumerate(((dati or {}).get("allegati")) or []):
        if isinstance(a, dict):
            idx = a.get("idx", i)
            out.append({"nome": a.get("nome") or f"allegato-{idx + 1}",
                        "dimensione": a.get("dimensione"), "idx": idx, "tipo": a.get("tipo")})
        else:                                   # vecchio formato: stringa = solo nome
            out.append({"nome": str(a) or f"allegato-{i + 1}", "dimensione": None, "idx": i, "tipo": None})
    return out


def dimensione_umana(n):
    """Byte -> '512 B' / '10,0 KB' / '1,0 MB' (virgola decimale italiana); '' se non numerico."""
    try:
        n = int(n)
    except (TypeError, ValueError):
        return ""
    if n < 1024:
        return f"{n} B"
    x = float(n)
    for unita in ("KB", "MB", "GB"):
        x /= 1024
        if x < 1024 or unita == "GB":
            return f"{x:.1f} {unita}".replace(".", ",")


def apribile(voce):
    """Vero se la voce ha un localizzatore byte (`sorgente`): i suoi byte sono rileggibili al volo."""
    return bool(voce is not None and getattr(voce, "sorgente", None))


def e_immagine(voce):
    """Vero se la voce è un'immagine (per decidere anteprima inline vs. 'salva file')."""
    if voce is None:
        return False
    if (getattr(voce, "mime", None) or "").startswith("image/"):
        return True
    return getattr(voce, "categoria", None) == "immagine"


def categoria_di(tipo_record):
    """Famiglia 'umana' di un tipo_record; i win_* (artefatti Windows) -> 'sistema'."""
    t = tipo_record or ""
    if t.startswith("win_"):
        return "sistema"
    return _MAPPA_CATEGORIA.get(t, "altro")


def categorie_da_conteggi(conteggi):
    """Da {tipo_record: n} a [{chiave, etichetta, n, tipi:[...]}] per le pillole-filtro,
    nell'ordine di `_ORDINE_CATEGORIA`; solo le categorie con almeno un record."""
    agg = {}
    for tipo, n in (conteggi or {}).items():
        a = agg.setdefault(categoria_di(tipo), {"n": 0, "tipi": set()})
        a["n"] += n
        a["tipi"].add(tipo)
    chiavi = [k for k in _ORDINE_CATEGORIA if k in agg] + [k for k in agg if k not in _ORDINE_CATEGORIA]
    return [{"chiave": k, "etichetta": ETICHETTE_CATEGORIA.get(k, k),
             "n": agg[k]["n"], "tipi": sorted(agg[k]["tipi"])} for k in chiavi]


# etichette leggibili dei singoli tipo_record, per i chip di SECONDO livello (dentro una categoria)
_ETICHETTE_TIPO = {
    "wifi": "📶 Wi-Fi", "credenziale": "🔑 Credenziali", "autofill": "✍️ Autofill",
    "account": "👤 Account", "bluetooth": "🔵 Bluetooth",
    "cronologia": "🌐 Cronologia", "download": "⬇️ Download", "bookmark": "⭐ Preferiti",
    "posizione": "📍 Posizioni", "posizione_significativa": "📍 Luoghi significativi", "visita": "📍 Visite",
    "uso_app": "📱 Uso app", "sessione_app": "📱 Sessioni app", "dispositivo": "🖥️ Dispositivo",
    "messaggio": "💬 Messaggi", "chiamata": "📞 Chiamate", "contatto": "👤 Contatti",
    "allenamento": "❤️ Allenamenti", "foto": "🖼️ Foto", "media": "🖼️ Media",
    # artefatti Windows (tutti dentro la categoria "sistema")
    "win_eventi_log": "📋 Log eventi", "win_jumplist": "📌 Jump list", "win_shellbags": "🗂️ Shellbags",
    "win_collegamenti": "🔗 Collegamenti (LNK)", "win_prefetch": "⚡ Prefetch", "win_cestino": "🗑️ Cestino",
    "win_srum": "📊 SRUM", "win_browser": "🌐 Browser", "win_amcache": "🧩 Amcache", "win_registro": "🗄️ Registro",
}


def etichetta_tipo(tipo):
    """Etichetta leggibile di un singolo tipo_record (per i chip di sotto-categoria)."""
    t = tipo or ""
    return _ETICHETTE_TIPO.get(t) or (t.replace("win_", "").replace("_", " ").capitalize() or "Altro")


def sottocategorie(conteggi, tipi):
    """Sotto-tipi (tipo_record) di una categoria con etichetta e conteggio, ordinati per n desc;
    solo quelli con almeno un record. [] se c'è 0 o 1 sotto-tipo presente (niente chip di 2° livello)."""
    conteggi = conteggi or {}
    sub = [{"tipo": t, "etichetta": etichetta_tipo(t), "n": conteggi.get(t, 0)} for t in (tipi or [])]
    sub = [s for s in sub if s["n"] > 0]
    if len(sub) <= 1:
        return []
    return sorted(sub, key=lambda s: (-s["n"], s["tipo"]))


def gestite(stato):
    return [e for e in stato.evidenze if e.gestito]


def non_gestite(stato):
    return [e for e in stato.evidenze if not e.gestito]


def preset_completa(stato):
    """Preset «Completa»: seleziona TUTTI gli estrattori disponibili per ogni evidenza gestita."""
    for ev in gestite(stato):
        stato.selezione[ev.id] = set(stato.conteggi.get(ev.id, {}))


def preset_solo_struttura(stato):
    """Preset «Solo struttura»: nessun estrattore (resta solo l'albero/voci) per ogni evidenza gestita."""
    for ev in gestite(stato):
        stato.selezione[ev.id] = set()


def riassunto_estrazione(stato):
    """Frase che dice COSA verrà estratto, dall'unione delle selezioni delle evidenze gestite:
    se nessun estrattore è spuntato = solo l'albero; altrimenti struttura + elenco estrattori.
    Serve a far capire, deselezionando tutto, che si estrae comunque la struttura."""
    sel = set()
    for ev in gestite(stato):
        sel |= stato.selezione.get(ev.id, set())
    if not sel:
        return "Verrà estratto: solo la struttura (albero cartelle/file), nessun contenuto."
    return "Verrà estratto: struttura + " + ", ".join(sorted(sel))


def vista_predefinita(n_record):
    """Vista iniziale dei Risultati: «Albero» se non c'è contenuto (0 record: la Tabella sarebbe
    vuota), altrimenti «Tabella»."""
    return "Albero" if not n_record else "Tabella"


def opzioni_export(n_voci, n_rec):
    """(opzioni, default) per il selettore «cosa» dell'export, in base a cosa c'è DAVVERO nel caso:
    «struttura» se ci sono voci, «contenuto» se ci sono record, «entrambi» solo se ci sono entrambi.
    Evita di offrire scelte che non corrispondono al contenuto del caso (l'export non ri-estrae)."""
    opz = {}
    if n_voci:
        opz["struttura"] = "Solo struttura"
    if n_rec:
        opz["contenuto"] = "Solo contenuto"
    if n_voci and n_rec:
        opz["entrambi"] = "Struttura + contenuto"
    default = "entrambi" if (n_voci and n_rec) else ("struttura" if n_voci else "contenuto")
    return opz, default


_SEGNO = {"utile": "✓", "da_approfondire": "?", "scartabile": "✗"}


def voci_albero(voci):
    """Da lista di Voce a struttura annidata per `ui.tree`: [{id, label, children?}].
    L'etichetta porta il segno di utilità (✓/?/✗) della foglia."""
    radice = {}
    for v in voci:
        parti = [p for p in (v.percorso or "").split("/") if p]
        corrente, acc = radice, ""
        for i, p in enumerate(parti):
            acc = f"{acc}/{p}" if acc else p
            nodo = corrente.setdefault(p, {"id": acc, "figli": {}, "voce": None})
            if i == len(parti) - 1:
                nodo["voce"] = v
            corrente = nodo["figli"]

    def conv(d):
        out = []
        for nome, n in sorted(d.items()):
            segno = _SEGNO.get(getattr(n["voce"], "utilita", None), "") if n["voce"] else ""
            marker = "🗑️" if (n["voce"] and getattr(n["voce"], "cancellato", False)) else ""
            nodo = {"id": n["id"], "label": " ".join(p for p in (marker, segno, nome) if p)}
            figli = conv(n["figli"])
            if figli:
                nodo["children"] = figli
            out.append(nodo)
        return out

    return conv(radice)


LIMITE_ALBERO = 4000   # oltre tot voci non si rende l'albero (né si tengono le voci in memoria): il webview crolla


def albero_se_gestibile(voci, limite=LIMITE_ALBERO):
    """(albero, n_voci) per `ui.tree`. L'albero si costruisce SOLO se le voci non superano `limite`:
    un FFS completo ha decine di migliaia di file e renderizzare ~125k nodi blocca/chiude il webview.
    Oltre la soglia ritorna (None, n): la UI mostra un avviso e si naviga da Tabella/Ricerca."""
    n = len(voci)
    return (voci_albero(voci) if n <= limite else None), n


def toggle_selezione(stato, evidenza_id, estrattore):
    """Aggiunge/toglie un estrattore dalla selezione dell'evidenza. Ritorna True se ora è selezionato."""
    s = stato.selezione.setdefault(evidenza_id, set())
    if estrattore in s:
        s.discard(estrattore)
        return False
    s.add(estrattore)
    return True


def avanzamento(lavoro):
    """Percentuale 0..100 del Lavoro, per la barra di avanzamento."""
    return int(round((getattr(lavoro, "progresso", 0) or 0) * 100))


def e_cartella_caso(cartella):
    """Vero se `cartella` è una cartella-caso valida, cioè contiene il DB del caso (caso.sqlite).
    Serve ad «Apri caso» per aprire solo casi reali: puntare a una cartella qualunque, con Caso.apri,
    creerebbe un caso.sqlite vuoto senza tabelle."""
    from app.motore.caso import NOME_DB
    return bool(cartella) and os.path.isfile(os.path.join(cartella, NOME_DB))


def finalizza_annullo(caso, caso_dir, tieni):
    """Chiude il caso di un'estrazione ANNULLATA e decide che farne dei dati parziali.
    I record sono già stati scritti in streaming durante l'estrazione, quindi 'tenere' non
    rielabora nulla: se `tieni` riapre il caso (sola navigazione) e lo ritorna; altrimenti
    cancella la cartella del caso (comportamento storico) e ritorna None."""
    import shutil
    from app.motore.caso import Caso
    try:
        caso.chiudi()
    except Exception:
        pass
    if tieni:
        return Caso.apri(caso_dir)
    shutil.rmtree(caso_dir, ignore_errors=True)
    return None


def _carica(s):
    """Parsa un campo JSON del caso in dict/list; {} se vuoto o non valido."""
    if isinstance(s, (dict, list)):
        return s
    try:
        return json.loads(s) if s else {}
    except Exception:
        return {}


def _breve(testo, n=60):
    testo = str(testo or "").replace("\n", " ")
    return testo[:n] + ("…" if len(testo) > n else "")


def _data_breve(s):
    """Normalizza una data ISO a 'AAAA-MM-GG HH:MM' (o solo la data), per una resa coerente
    tra i vari parser. Se non riconosce il formato, restituisce il valore originale."""
    s = str(s or "")
    if not s:
        return ""
    t = s.replace("T", " ")
    m = re.match(r"(\d{4}-\d{2}-\d{2})( \d{2}:\d{2})?", t)
    return (m.group(1) + (m.group(2) or "")) if m else s


def data_it(s):
    """Data ISO 'AAAA-MM-GG[ HH:MM]' -> resa italiana 'GG/MM/AAAA[ HH:MM]'; invariata se non combacia.
    Solo visualizzazione: internamente (colonna `data`, filtri, ordinamento) le date restano ISO."""
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})(.*)$", str(s or ""))
    return f"{m.group(3)}/{m.group(2)}/{m.group(1)}{m.group(4)}" if m else str(s or "")


def iso_da_it(s):
    """Data italiana 'GG/MM/AAAA' -> ISO 'AAAA-MM-GG' (per passarla ai filtri su `data`);
    '' o formato non valido -> ''."""
    m = re.match(r"\s*(\d{1,2})/(\d{1,2})/(\d{4})\s*$", str(s or ""))
    if not m:
        return ""
    g, mm, a = m.groups()
    return f"{a}-{int(mm):02d}-{int(g):02d}"


def _durata(secondi):
    """Secondi -> '2 min 05 s' / '45 s' / '' (vuoto se non numerico)."""
    try:
        s = int(secondi)
    except (TypeError, ValueError):
        return ""
    if s <= 0:
        return "0 s"
    m, sec = divmod(s, 60)
    return f"{m} min {sec:02d} s" if m else f"{sec} s"


# da dove è stato recuperato un record cancellato (chiavi di sqlite_cancellati) -> frase chiara
_FONTE_CANC = {"freelist": "pagina liberata (freelist)", "non_allocato": "spazio non allocato",
               "freeblock": "cella cancellata (freeblock)"}


# icona del tipo di media (messaggi WhatsApp/chat con allegato) per la riga di descrizione
_ICONA_MEDIA = {"immagine": "📷", "video": "🎞️", "audio": "🎤", "file": "📎"}
_ICONA_FAMIGLIA = {"immagine": "🖼️", "documento": "📄", "archivio": "🗜️", "database": "🗃️", "testo": "📄"}


def _nome_file(percorso):
    return str(percorso or "").replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]


# timeline Plaso resa leggibile: i "tipi di tempo" (timestamp_desc) e le famiglie di dato
# (data_type) grezzi di Plaso tradotti in italiano, così un evento diventa comprensibile
_TEMPO_PLASO = {
    "Content Modification Time": "Modifica contenuto", "mtime": "Modifica contenuto",
    "Metadata Modification Time": "Modifica metadati", "ctime": "Modifica metadati",
    "Last Access Time": "Ultimo accesso", "Last Access": "Ultimo accesso", "atime": "Ultimo accesso",
    "Creation Time": "Creazione", "crtime": "Creazione",
    "Last Written Time": "Ultima scrittura", "Last Written": "Ultima scrittura",
    "Start Time": "Inizio", "End Time": "Fine",
    "First Connection Time": "Prima connessione", "Last Connection Time": "Ultima connessione",
}


def _tempo_plaso_it(s):
    return _TEMPO_PLASO.get((s or "").strip(), s or "Evento")


# prefisso del data_type di Plaso -> famiglia di artefatto in parole semplici
_FAMIGLIA_PLASO = [
    ("fs:", "file system (tempi del file)"),
    ("windows:registry", "registro di Windows"),
    ("windows:evtx", "log eventi di Windows"), ("windows:event", "log eventi di Windows"),
    ("windows:prefetch", "prefetch (programmi eseguiti)"),
    ("windows:lnk", "collegamento LNK"), ("windows:shell_item", "shellbag (cartelle aperte)"),
    ("windows:tasks", "attività pianificata"),
    ("olecf:", "documento OLE/Office"), ("pe:", "eseguibile Windows (PE)"),
    ("firefox:", "browser Firefox"), ("chrome:", "browser Chrome"), ("safari:", "browser Safari"),
    ("syslog", "log di sistema (syslog)"),
]


def _famiglia_plaso_it(dt):
    d = (dt or "").lower()
    for pref, etich in _FAMIGLIA_PLASO:
        if d.startswith(pref):
            return f"{etich} ({dt})"
    return dt or ""


def riassunto(tipo, dati, prov=None):
    """Una riga LEGGIBILE che descrive il record in base al tipo (per la colonna 'descrizione').
    `prov` (provenienza) serve ai cancellati per mostrare il file .db da cui sono stati carvati."""
    d = dati or {}
    if tipo == "messaggio":
        freccia = "→" if d.get("da_me") else "←"
        corpo = _breve(d.get("testo"))
        if d.get("media"):                  # messaggio-media: icona del tipo + nome file (+ didascalia)
            icona = _ICONA_MEDIA.get(d.get("media_tipo"), "📎")
            corpo = f"{icona} {_nome_file(d.get('media'))}" + (f" — {corpo}" if corpo else "")
        return f"{d.get('app', 'msg')} {freccia} {d.get('interlocutore', '?')}: {corpo}"
    if tipo == "chiamata":
        chi = d.get("contatto") or d.get("numero") or "?"
        dur = _durata(d.get("durata_s"))
        return f"{d.get('direzione', 'chiamata')} {chi}" + (f" · {dur}" if dur else "")
    if tipo == "contatto":
        return d.get("nome") or d.get("numero") or "contatto"
    if tipo == "email":
        segno = "📎 " if (d.get("n_allegati") or 0) else ""   # allegati riconoscibili a colpo d'occhio
        return f"{segno}{d.get('mittente') or d.get('da', '?')}: {d.get('oggetto') or '(senza oggetto)'}"
    if tipo == "posizione":
        g = d.get("gps") or {}
        lat = g.get("lat", d.get("lat", d.get("latitudine", "?")))
        lon = g.get("lon", d.get("lon", d.get("longitudine", "?")))
        return f"GPS {lat}, {lon}"
    if tipo in ("sessione_app", "uso_app"):
        return f"{d.get('app', '?')} {d.get('inizio', '')}"
    if tipo == "evento_biome":
        cat = d.get("categoria_biome") or "Biome"
        testa = "🗑️ " if d.get("stato") == "cancellato" else ""
        corpo = d.get("testo") or d.get("app") or d.get("stato") or ""
        return f"{testa}Biome {cat}" + (f" · {_breve(corpo, 70)}" if corpo else "")
    if tipo == "evento_knowledgec":
        cosa = d.get("app") or (str(d.get("valore")) if d.get("valore") is not None else "")
        dur = _durata(d.get("durata_s"))
        return f"{d.get('stream', '?')}" + (f" · {cosa}" if cosa else "") + (f" · {dur}" if dur else "")
    if tipo == "testo":
        return _breve(d.get("testo") or d.get("percorso"), 90)
    if tipo == "evento_plaso":
        tempo = _tempo_plaso_it(d.get("tipo_tempo"))              # es. "Modifica contenuto"
        oggetto = d.get("origine") or _breve(d.get("descrizione"), 90)   # il file/oggetto riconoscibile
        parser = d.get("parser")
        return f"{tempo} · {oggetto}" + (f" ({parser})" if parser else "")
    if tipo == "record_cancellato":
        db_src = _nome_file((prov or {}).get("percorso"))     # il .db da cui è stato carvato
        campi = d.get("campi")
        if isinstance(campi, dict) and campi:     # tabella nota: mostra i primi campi col loro nome
            vis = [f"{k}={_breve(v, 24)}" for k, v in list(campi.items())[:3] if v not in (None, "")]
            corpo = f"{d.get('tabella')}: " + " · ".join(vis)
        else:
            valori = ", ".join(str(x) for x in (d.get("valori") or [])[:4])
            corpo = f"{d.get('tabella') or 'tabella ignota'}: {_breve(valori, 60)}"
        return f"{db_src} — {corpo}" if db_src else corpo
    if tipo == "file_carvato":
        icona = _ICONA_FAMIGLIA.get(d.get("tipo"), "📦")
        return f"{icona} {d.get('estensione', '?')} recuperato ({dimensione_umana(d.get('dimensione'))})"
    if tipo == "errore":
        return _breve(d.get("errore"), 90)
    if not d:                                    # record senza payload (es. parser di sistema a vuoto)
        return "(nessun dato estratto)"
    for k in ("messaggio", "nome", "titolo", "percorso", "descrizione", "valore", "programma", "url"):
        if d.get(k):
            return _breve(d[k], 90)
    return _breve(", ".join(f"{k}={v}" for k, v in list(d.items())[:3]), 90)


def dettaglio(tipo, dati, prov=None, estrattore=None, cancellato=False):
    """(titolo, [(etichetta, valore)]) per la finestra di dettaglio, in base al tipo.
    `estrattore` (nome, dalla riga) serve per contestualizzare i record 'errore'.
    `cancellato`: anteprime un avviso se l'elemento proviene da un file/record cancellato."""
    d = dati or {}
    if tipo == "messaggio":
        titolo = f"Messaggio {d.get('app', '')}".strip()
        campi = [("Interlocutore", d.get("interlocutore")),
                 ("Direzione", "inviato" if d.get("da_me") else "ricevuto"),
                 ("Data", data_it(_data_breve(d.get("data")))), ("Testo", d.get("testo"))]
        if d.get("media"):                  # messaggio con allegato multimediale
            campi.append(("Media", d.get("media")))
    elif tipo == "chiamata":
        titolo = "Chiamata"
        campi = [("Direzione", d.get("direzione")), ("Numero", d.get("numero")),
                 ("Contatto", d.get("contatto")), ("Durata", _durata(d.get("durata_s"))),
                 ("Data", data_it(_data_breve(d.get("data"))))]
    elif tipo == "email":
        titolo = "Email"
        campi = [("Da", d.get("da") or d.get("mittente")), ("A", d.get("a")), ("Cc", d.get("cc")),
                 ("Oggetto", d.get("oggetto")), ("Data", data_it(_data_breve(d.get("data")))),
                 ("Corpo", d.get("corpo"))]
    elif tipo == "testo":
        titolo = "Testo estratto"
        campi = [("Percorso", d.get("percorso")), ("Metodo", d.get("metodo")), ("Testo", d.get("testo"))]
    elif tipo == "evento_knowledgec":
        titolo = f"Evento KnowledgeC — {d.get('stream') or '?'}"
        campi = [("Stream", d.get("stream")), ("App", d.get("app")), ("Valore", d.get("valore")),
                 ("Inizio", data_it(_data_breve(d.get("data")))), ("Fine", data_it(_data_breve(d.get("fine")))),
                 ("Durata", _durata(d.get("durata_s"))),
                 ("Nota", "Evento della timeline CoreDuet (knowledgeC.db): uso app, notifiche, blocco "
                          "schermo, now-playing, Bluetooth, Siri… I /app/usage sono mostrati come «Sessioni app».")]
    elif tipo == "evento_biome":
        titolo = f"Attività Biome — {d.get('categoria_biome') or '?'}"
        campi = [("Categoria", d.get("categoria_biome")), ("Stato", d.get("stato")),
                 ("Data", data_it(_data_breve(d.get("data")))), ("App", d.get("app")),
                 ("Contenuto", d.get("testo")),
                 ("Nota", "Evento dello stream Biome iOS (attività del dispositivo: uso app, posizioni, "
                          "Siri…). Il contenuto è estratto best-effort dal protobuf; un record «cancellato» "
                          "può avere il testo azzerato — restano categoria, data e lo stato.")]
    elif tipo == "evento_plaso":
        titolo = "Evento — timeline Plaso"
        campi = [("Data", data_it(_data_breve(d.get("data")))),
                 ("Tipo di tempo", _tempo_plaso_it(d.get("tipo_tempo"))),   # tradotto
                 ("File/oggetto", d.get("origine")), ("Parser", d.get("parser")),
                 ("Tipo di dato", _famiglia_plaso_it(d.get("data_type"))),  # famiglia in parole semplici
                 ("Messaggio Plaso", d.get("descrizione")),                 # grezzo, conservato
                 ("Nota", "Una riga della super-timeline: a questa data l'oggetto indicato ha avuto "
                          "quell'evento temporale (creazione/modifica/accesso…). Prodotta da Plaso "
                          "incrociando molte fonti dell'immagine.")]
    elif tipo == "record_cancellato":
        tab = d.get("tabella")
        titolo = f"Record cancellato — tabella {tab}" if tab else "Record cancellato (tabella non identificata)"
        nominati = d.get("campi")
        if isinstance(nominati, dict) and nominati:       # tabella nota: valori con il nome della colonna
            corpo = list(nominati.items())
        else:                                             # tabella ignota: valori posizionali + ipotesi
            corpo = [("Valori", d.get("valori"))]
            if d.get("candidati"):
                corpo.append(("Tabelle possibili", ", ".join(d["candidati"])))
        fonte = d.get("fonte_recupero") or d.get("fonte")
        campi = [("Tabella", tab), *corpo, ("N. colonne", d.get("n_colonne")),
                 ("Recuperato da", _FONTE_CANC.get(fonte, fonte))]
    elif tipo == "file_carvato":
        titolo = "File recuperato (carving L3)"
        campi = [("⚠️ Attenzione", "Recuperato per firma (carving): può essere incompleto o un FALSO "
                                   "POSITIVO; i file frammentati non sono recuperabili"),
                 ("Tipo file", d.get("tipo")), ("Estensione", d.get("estensione")),
                 ("Dimensione", dimensione_umana(d.get("dimensione"))),
                 ("Firma", d.get("firma")), ("Hash (SHA-1)", d.get("hash")),
                 ("Partizione", (prov or {}).get("partizione")), ("File salvato", d.get("file"))]
    elif tipo == "errore":
        titolo = "⚠️ Errore di estrazione"
        msg = str(d.get("errore") or "")
        nome_err, _, testo_err = msg.partition(": ")
        campi = [("Estrattore", estrattore), ("File", (prov or {}).get("percorso")),
                 ("Tipo errore", nome_err or None), ("Messaggio", testo_err or msg),
                 ("Nota", "Elemento isolato: l'estrazione del resto è proseguita.")]
        prov = None                                       # il file è già mostrato qui sopra
    else:
        titolo = (tipo or "Record").replace("_", " ").capitalize()
        campi = [(str(k).capitalize(), v) for k, v in d.items()]
    if cancellato:                                        # in testa: l'elemento è un dato cancellato (L1/L2)
        campi = [("⚠️ Attenzione", "Proviene da un file/record CANCELLATO")] + campi
    if prov:
        campi.append(("Provenienza", ", ".join(f"{k}={v}" for k, v in prov.items() if v)))
    return titolo, [(e, v) for e, v in campi if v not in (None, "", [])]


def righe_tabella(record_query):
    """Righe per `ui.table`: colonne leggibili (tipo, estrattore, data, descrizione) + i dati completi
    (_dati, _prov) per aprire la finestra di dettaglio al clic."""
    righe = []
    for r in record_query:
        dati = _carica(r.get("dati_json"))
        prov = _carica(r.get("provenienza_json"))
        canc = bool(r.get("cancellato"))                                 # L1 (file cancellato) o L2 (record_cancellato)
        desc = riassunto(r.get("tipo_record"), dati, prov)
        righe.append({"id": r.get("id"),                                 # chiave di riga UNIVOCA (row_key)
                      "tipo": r.get("tipo_record"), "estrattore": r.get("estrattore"),
                      "data": _data_breve(r.get("data")),
                      "descrizione": ("🗑️ " + desc) if canc else desc,   # marcatura a colpo d'occhio
                      "_dati": dati, "_prov": prov, "_cancellato": canc,
                      "_eid": r.get("evidenza_id"), "_vid": r.get("voce_id")})   # per l'anteprima media
    return righe
