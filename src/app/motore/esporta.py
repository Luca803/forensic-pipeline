'''
Export del caso in un bundle neutro e documentato: `documenti.jsonl` (un documento per riga
`{id, tipo, testo, percorso, metadati}`) + `albero.md` + `manifest.json`. Modulo PURO: rilegge
il caso in streaming (itera_voci/itera_record) e non importa la UI. Il valore aggiunto è `testo`:
da un record/una voce a un documento con testo leggibile e INTERO (non il troncamento della UI),
con fallback per i tipi non previsti (nessun dato perso). Vedi spec 2026-11-03-export-caso-jsonl.
'''
import hashlib
import os
import re
import json
import datetime


def _carica(s):
    """Parsa un campo JSON in dict; {} se vuoto, nullo o malformato (export tollerante)."""
    if isinstance(s, dict):
        return s
    try:
        v = json.loads(s) if s else {}
    except Exception:
        return {}
    return v if isinstance(v, dict) else {}


def _data(s):
    """Data ISO -> 'AAAA-MM-GG[ HH:MM]' per il testo leggibile; invariata se non combacia; '' se vuota."""
    s = str(s or "")
    if not s:
        return ""
    m = re.match(r"(\d{4}-\d{2}-\d{2})( \d{2}:\d{2})?", s.replace("T", " "))
    return (m.group(1) + (m.group(2) or "")) if m else s


def _dim_umana(n):
    """Byte -> '512 B' / '2,0 KB' / '1,3 MB' (virgola italiana); '' se non numerico."""
    try:
        n = int(n)
    except (TypeError, ValueError):
        return ""
    if n < 1024:
        return f"{n} B"
    x = float(n)
    for u in ("KB", "MB", "GB"):
        x /= 1024
        if x < 1024 or u == "GB":
            return f"{x:.1f} {u}".replace(".", ",")


_ETICH_UTIL = {"utile": "Utile", "scartabile": "Scartabile", "da_approfondire": "Da approfondire"}


def _testo_struttura(voce):
    """Frase leggibile che descrive un file dell'albero (nome, cartella, dimensione, mime,
    se cancellato, utilità) — così anche l'inventario è recuperabile da un indice testuale."""
    p = (voce.percorso or "").replace("\\", "/").rstrip("/")
    nome = p.rsplit("/", 1)[-1] or "(senza nome)"
    cartella = p.rsplit("/", 1)[0] if "/" in p else ""
    testo = f"File «{nome}»" + (f" in «{cartella}»" if cartella else "") + "."
    dett = [x for x in (_dim_umana(voce.dimensione), voce.mime) if x]
    if dett:
        testo += " " + ", ".join(dett) + "."
    coda = (["Cancellato"] if voce.cancellato else []) + \
           ([_ETICH_UTIL[voce.utilita]] if voce.utilita in _ETICH_UTIL else [])
    if coda:
        testo += " " + ". ".join(coda) + "."
    return testo


def _testo_contenuto(tipo, dati, prov):
    """Testo INDICIZZABILE di un record: riga di contesto + corpo INTERO, per tipo; fallback
    (unione dei campi di `dati`) per i tipi non previsti, così nessun dato va perso."""
    d = dati or {}
    data = _data(d.get("data"))
    if tipo == "messaggio":
        freccia = "→" if d.get("da_me") else "←"
        testa = f"{d.get('app') or 'msg'} {freccia} {d.get('interlocutore') or '?'}"
        if data:
            testa += f" ({data})"
        corpo = d.get("testo")
        if d.get("media") and not corpo:
            corpo = f"[{d.get('media_tipo') or 'media'}] {d.get('media')}"
        return testa + (f": {corpo}" if corpo else "")
    if tipo == "chiamata":
        chi = d.get("contatto") or d.get("numero") or "?"
        s = f"{d.get('direzione') or 'chiamata'} {chi}"
        if data:
            s += f" ({data})"
        if d.get("durata_s"):
            s += f" · durata {d.get('durata_s')} s"
        return s
    if tipo == "email":
        testa = (f"Email da {d.get('mittente') or d.get('da') or '?'} "
                 f"a {d.get('a') or '?'} — {d.get('oggetto') or '(senza oggetto)'}")
        if data:
            testa += f" ({data})"
        corpo = d.get("corpo") or d.get("testo") or ""
        return testa + (f"\n\n{corpo}" if corpo else "")
    if tipo == "contatto":
        # i parser danno nome/organizzazione/recapiti (lista di telefoni/email), non numero/email singoli
        pezzi = [d.get("nome"), d.get("organizzazione")] + list(d.get("recapiti") or [])
        pezzi += [d.get("numero"), d.get("email")]      # tollera anche schemi più semplici
        return " · ".join(str(x) for x in pezzi if x) or "contatto"
    if tipo == "posizione":
        g = d.get("gps") or {}                          # le coordinate sono annidate in dati["gps"]
        lat = g.get("lat", d.get("lat", d.get("latitudine", "?")))
        lon = g.get("lon", d.get("lon", d.get("longitudine", "?")))
        return f"GPS {lat},{lon}" + (f" ({data})" if data else "")
    if tipo == "testo":
        return d.get("testo") or d.get("percorso") or ""
    if tipo == "evento_plaso":
        s = f"{d.get('tipo_tempo') or 'evento'} · {d.get('origine') or d.get('descrizione') or ''}".rstrip(" ·")
        if data:
            s += f" ({data})"
        if d.get("parser"):
            s += f" [{d.get('parser')}]"
        return s
    if tipo == "record_cancellato":
        tab = d.get("tabella") or "tabella ignota"
        campi = d.get("campi")
        if isinstance(campi, dict) and campi:
            corpo = " · ".join(f"{k}={v}" for k, v in campi.items() if v not in (None, ""))
        else:
            corpo = ", ".join(str(x) for x in (d.get("valori") or []))
        return f"Record cancellato da {tab}: {corpo}"
    # fallback: tipo non previsto -> unione leggibile dei campi (nessun dato perso)
    corpo = " · ".join(f"{k}={v}" for k, v in d.items() if v not in (None, "", [], {}))
    return f"{tipo}: {corpo}" if corpo else (tipo or "record")


def documento_da_voce(voce, etichetta_ev):
    """Documento di STRUTTURA (un file) per il JSONL: {id, tipo:'file', testo, percorso, metadati}."""
    return {
        "id": voce.id,
        "tipo": "file",
        "testo": _testo_struttura(voce),
        "percorso": voce.percorso,
        "metadati": {
            "evidenza": etichetta_ev, "evidenza_id": voce.evidenza_id,
            "dimensione": voce.dimensione, "mime": voce.mime, "categoria": voce.categoria,
            "utilita": voce.utilita, "motivo_utilita": voce.motivo_utilita,
            "cancellato": voce.cancellato, "cifrato": voce.cifrato,
            "date": voce.date, "hash": voce.hash,
        },
    }


def documento_da_record(riga, etichetta_ev):
    """Documento di CONTENUTO (un record) per il JSONL: {id, tipo:<tipo_record>, testo, percorso,
    metadati}. Parse tollerante di dati/provenienza; `percorso` dalla provenienza; nei metadati i
    campi chiave (app/interlocutore/mittente) solo se presenti."""
    dati = _carica(riga.get("dati_json"))
    prov = _carica(riga.get("provenienza_json"))
    tipo = riga.get("tipo_record")
    meta = {
        "evidenza": etichetta_ev, "evidenza_id": riga.get("evidenza_id"),
        "estrattore": riga.get("estrattore"), "tipo_record": tipo,
        "data": riga.get("data"), "voce_id": riga.get("voce_id"), "provenienza": prov,
        "cancellato": bool(riga.get("cancellato")),   # L1 file o L2 record: così il RAG li distingue
    }
    for k in ("app", "interlocutore", "mittente"):
        if dati.get(k):
            meta[k] = dati[k]
    return {
        "id": riga.get("id"),
        "tipo": tipo,
        "testo": _testo_contenuto(tipo, dati, prov),
        "percorso": prov.get("percorso") or prov.get("cartella") or prov.get("db") or prov.get("tabella") or "",
        "metadati": meta,
    }


def etichette_evidenze(caso):
    """{evidenza_id: etichetta} dalle evidenze del caso (etichetta = formato, con ' · cifrato' se tale)."""
    out = {}
    for e in caso.leggi_evidenze():
        etich = e.get("formato") or "Evidenza"
        if e.get("cifrato"):
            etich += " · cifrato"
        out[e["id"]] = etich
    return out


# Oltre tot voci-file, `albero.md` non si costruisce (costruisci_albero tiene l'albero intero in RAM):
# si scrive una nota di omissione. Il JSONL resta SEMPRE completo (è scritto in streaming).
LIMITE_ALBERO_EXPORT = 50000


def _scrivi_albero(caso, percorso_out, etichette, solo_utili):
    """`albero.md`: una sezione per evidenza con l'albero leggibile dei suoi file. Riusa `righe_albero`
    di common/albero.py, che vuole voci-dict -> adatto ogni Voce a {percorso, dimensione, utilita}."""
    from . import _percorsi
    _percorsi.aggiungi_src()
    from albero import righe_albero
    per_ev, totale, troncato = {}, 0, False
    for v in caso.itera_voci(solo_file=True, solo_utili=solo_utili):
        if totale >= LIMITE_ALBERO_EXPORT:
            troncato = True
            break
        per_ev.setdefault(v.evidenza_id, []).append(
            {"percorso": v.percorso, "dimensione": v.dimensione, "utilita": v.utilita})
        totale += 1
    with open(percorso_out, "w", encoding="utf-8") as f:
        f.write("# Albero del caso\n")
        if troncato:
            f.write(f"\n> Oltre {LIMITE_ALBERO_EXPORT} voci: albero omesso qui, vedi `documenti.jsonl`.\n")
            return
        eids = list(dict.fromkeys(list(etichette) + list(per_ev)))   # evidenze note + eventuali solo-voci
        for eid in eids:
            f.write(f"\n## {etichette.get(eid, eid)}\n\n")
            voci = per_ev.get(eid, [])
            if not voci:
                f.write("(nessun file)\n")
                continue
            for riga in righe_albero(voci):
                f.write(riga + "\n")


def _sha256_file(percorso):
    h = hashlib.sha256()
    with open(percorso, "rb") as f:
        for blk in iter(lambda: f.read(65536), b""):
            h.update(blk)
    return h.hexdigest()


def esporta_caso(caso, out_dir, *, struttura=True, contenuto=True, solo_utili=False, filtri=None):
    """Scrive il bundle in `out_dir`: `documenti.jsonl` (struttura e/o contenuto, in streaming),
    `albero.md`, `manifest.json`. Ritorna il manifest (con i conteggi). I tre file sono sovrascritti;
    gli altri file nella cartella non vengono toccati."""
    os.makedirs(out_dir, exist_ok=True)
    etichette = etichette_evidenze(caso)

    def _etich(eid):
        return etichette.get(eid, eid or "")

    jsonl_path = os.path.join(out_dir, "documenti.jsonl")
    n_str, n_cont, per_tipo = 0, 0, {}
    with open(jsonl_path, "w", encoding="utf-8") as f:
        if struttura:
            for v in caso.itera_voci(solo_file=True, solo_utili=solo_utili):
                f.write(json.dumps(documento_da_voce(v, _etich(v.evidenza_id)), ensure_ascii=False) + "\n")
                n_str += 1
        if contenuto:
            for r in caso.itera_record(filtri):
                doc = documento_da_record(r, _etich(r.get("evidenza_id")))
                f.write(json.dumps(doc, ensure_ascii=False) + "\n")
                n_cont += 1
                per_tipo[doc["tipo"]] = per_tipo.get(doc["tipo"], 0) + 1

    albero_out = os.path.join(out_dir, "albero.md")
    if struttura:
        _scrivi_albero(caso, albero_out, etichette, solo_utili)
    else:                                   # export di solo contenuto: l'albero non è incluso (coerenza col manifest)
        with open(albero_out, "w", encoding="utf-8") as f:
            f.write("# Albero del caso\n\n> Struttura non inclusa in questo export (solo contenuto).\n")

    manifest = {
        "caso": os.path.basename(str(caso.cartella).rstrip("/")),
        "creato_export": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "versione_export": "1",
        "evidenze": [{"id": e["id"], "formato": e.get("formato"), "adattatore": e.get("adattatore"),
                      "cifrato": e.get("cifrato"), "meta": e.get("meta") or {}}
                     for e in caso.leggi_evidenze()],
        "incluso": {"struttura": struttura, "contenuto": contenuto,
                    "solo_utili": solo_utili, "filtri": filtri or {}},
        "conteggi": {"documenti_struttura": n_str, "documenti_contenuto": n_cont,
                     "contenuto_per_tipo": per_tipo},
        "file": ["documenti.jsonl", "albero.md", "manifest.json"],
        "sha256": {
            "documenti.jsonl": _sha256_file(jsonl_path),
            "albero.md": _sha256_file(albero_out),
        },
    }
    with open(os.path.join(out_dir, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
    return manifest
