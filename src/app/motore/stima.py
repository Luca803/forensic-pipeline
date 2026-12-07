'''
Stima GROSSOLANA dei tempi di estrazione. Un unico modello di costo, usato per due cose:
- la **stima pre-estrazione** mostrata nel Resoconto (intervallo min–max per la selezione);
- l'**ETA live** e la barra d'avanzamento "pesata sul costo" (un passo `media` pesa molto più
  di un `db_app`), così la barra e il tempo rimanente riflettono il lavoro vero, non il n° di passi.

I numeri sono volutamente approssimativi: il costo per elemento varia molto (OCR, PDF via Tika…).
`media` è ancorato a una misura reale (~0,7 s/immagine, OCR senza VLM).
'''

# secondi per voce (min, max) per gli estrattori a BYTE
SEC_PER_VOCE = {
    "media": (0.5, 1.0),       # EXIF + pHash + OCR (Tesseract), senza VLM
    "testo": (0.03, 0.5),      # per lo più piccoli file di testo (ms); i PDF/Office via Tika alzano il max
    "db_app": (0.05, 0.5),     # parsing di un DB di app
    "cancellati": (0.1, 1.0),  # carving dei record eliminati da un DB
}

# secondi fissi (min, max) per gli estrattori a LIVELLO DI EVIDENZA (non per-voce)
SEC_FISSI = {
    "plaso": (120.0, 3600.0),      # super-timeline dell'intera immagine
    "artefatti_win": (10.0, 600.0),
    "telegram_desktop": (5.0, 120.0),   # decifratura di un tdata + estrazione media
}

# EFFICIENZA di parallelizzazione degli estrattori paralleli (media/testo), VOLUTAMENTE
# CONSERVATIVA: assumiamo meno accelerazione di quella ideale, così la stima resta un LIMITE
# SUPERIORE del tempo reale (stima >= reale). media (OCR = processi separati) scala quasi
# linearmente -> efficienza alta; testo scala poco (Tika HTTP sì, pypdf è GIL-bound) -> bassa.
# Gli estrattori NON elencati qui sono seriali: nessuno speedup.
EFF_PARALLELO = {"media": 0.7, "testo": 0.3}


def _mid(ab):
    return (ab[0] + ab[1]) / 2.0


def _speedup(nome, workers):
    """Accelerazione ASSUNTA per `nome` con `workers` thread: `1 + (workers-1)*efficienza`.
    Sempre in [1, workers] (<= workers: non superiamo mai il parallelismo ideale, o stimeremmo
    MENO del tempo reale). 1.0 a 1 thread o per gli estrattori seriali."""
    eff = EFF_PARALLELO.get(nome)
    if not eff or not workers or workers <= 1:
        return 1.0
    return 1.0 + (workers - 1) * eff


def costo_passo(nome, n_voci=None, workers=1):
    """Costo stimato (secondi, punto medio) di UN passo estrattore, per pesare l'avanzamento.
    `workers`: thread del preset di pesantezza; abbassa (conservativamente) il costo di media/testo."""
    if nome in SEC_PER_VOCE:
        return _mid(SEC_PER_VOCE[nome]) * (n_voci or 0) / _speedup(nome, workers)
    if nome in SEC_FISSI:
        return _mid(SEC_FISSI[nome])
    return 1.0


def stima_intervallo(conteggi, selezione, workers=1):
    """(sec_min, sec_max, dominante) per gli estrattori selezionati.
    `conteggi` = {nome: n_voci | None (estrattore a livello di evidenza)}; `selezione` = nomi scelti;
    `workers` = thread del preset (abbassa, in modo conservativo, il costo di media/testo).
    `dominante` = l'estrattore che pesa di più (quello da cui dipende la stima)."""
    lo = hi = 0.0
    dom = None
    dom_hi = -1.0
    for nome in selezione:
        n = (conteggi or {}).get(nome)
        if nome in SEC_PER_VOCE and n:
            a, b = SEC_PER_VOCE[nome]
            sp = _speedup(nome, workers)       # conservativo: la stima resta >= tempo reale
            lo += a * n / sp
            hi += b * n / sp
            contributo = b * n / sp
        elif nome in SEC_FISSI:
            a, b = SEC_FISSI[nome]
            lo += a
            hi += b
            contributo = b
        else:
            continue
        if contributo > dom_hi:
            dom_hi, dom = contributo, nome
    return lo, hi, dom


def tempo_umano(sec):
    """Secondi -> '45 s' / '12 min' / '1,5 ore' (virgola decimale italiana). Senza prefisso '~'."""
    sec = max(0.0, float(sec or 0))
    if sec < 90:
        return f"{int(round(sec))} s"
    if sec < 5400:                      # fino a 90 minuti: in minuti
        return f"{int(round(sec / 60))} min"
    return f"{sec / 3600:.1f} ore".replace(".", ",")
