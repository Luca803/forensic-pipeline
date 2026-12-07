'''
A1 - Visualizzatore della struttura: da una lista di voci (ognuna con un campo "percorso")
costruisce un albero di cartelle e file e lo stampa. È comune a tutti i lettori mobile:
i lettori cambiano (backup iTunes, .ab, UFDR, estratti FFS), la visualizzazione no.

A11 - se una voce ha il campo "utilita" (utile/scartabile/da_approfondire, vedi
classifica_utilita.py) viene mostrato un segno davanti al nome; senza quel campo
l'albero resta identico a prima.
'''

# segno mostrato davanti a ogni file in base alla sua utilità (A11)
SEGNI_UTILITA = {"utile": "✓", "da_approfondire": "?", "scartabile": "✗"}


def costruisci_albero(voci, chiave_percorso="percorso"):
    """
    Trasforma la lista piatta di voci in un dizionario annidato (cartella -> figli).
    Ogni nodo è {"_figli": {nome: nodo, ...}}; una voce-file aggiunge "_voce" sul suo nodo.
    """
    radice = {"_figli": {}}
    for v in voci:
        nodo = radice
        for parte in [p for p in v[chiave_percorso].split("/") if p]:
            nodo = nodo["_figli"].setdefault(parte, {"_figli": {}})
        nodo["_voce"] = v                      # la voce "vive" sul suo nodo foglia
    return radice


def _conta_foglie(nodo):
    """Quante voci-foglia (file) ci sono sotto questo nodo."""
    n = 1 if "_voce" in nodo and not nodo["_figli"] else 0
    for figlio in nodo["_figli"].values():
        n += _conta_foglie(figlio)
    return n


def righe_albero(voci, chiave_percorso="percorso", max_figli=20, mostra_file=True):
    """
    L'albero leggibile una riga (stringa) alla volta: generatore puro, senza stampare.
    Stessa resa di `stampa_albero` (tetto `max_figli` per cartella, riassunto "+N voci",
    segni di utilità), così può scriversi su file (es. `albero.md` dell'export) o stamparsi.
    """
    radice = costruisci_albero(voci, chiave_percorso)

    def ricorri(nodo, prefisso=""):
        figli = sorted(nodo["_figli"].items())
        for i, (nome, sotto) in enumerate(figli[:max_figli]):
            e_cartella = bool(sotto["_figli"])
            ultimo = (i == len(figli) - 1)
            ramo = "└─ " if ultimo else "├─ "
            if e_cartella:
                yield f"{prefisso}{ramo}{nome}/  ({_conta_foglie(sotto)} file)"
                yield from ricorri(sotto, prefisso + ("   " if ultimo else "│  "))
            elif mostra_file:
                v = sotto.get("_voce", {})
                dim = v.get("dimensione")
                segno = SEGNI_UTILITA.get(v.get("utilita"), " ")       # " " se la voce non è classificata
                yield f"{prefisso}{ramo}{segno} {nome}" + (f"  ({dim} byte)" if dim is not None else "")
        if len(figli) > max_figli:
            yield f"{prefisso}└─ … (+{len(figli) - max_figli} voci)"

    yield from ricorri(radice)


def stampa_albero(voci, chiave_percorso="percorso", max_figli=20, mostra_file=True):
    """Stampa l'albero in modo leggibile (resa definita da `righe_albero`)."""
    for riga in righe_albero(voci, chiave_percorso, max_figli, mostra_file):
        print(riga)
