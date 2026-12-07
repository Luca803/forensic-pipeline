'''
Estrattore dei database delle app mobile (chat/SMS/chiamate/contatti/posizioni/uso app/Salute/
Telegram, Wi-Fi/Bluetooth). Riusa `parsing_app.analizza`, che individua i DB noti (PARSER_DB) e i
file di config noti (PARSER_FILE) tra le voci, legge i byte via il contesto (incluso il -wal) e
restituisce i record. Un DB che fallisce emette un Record 'errore' e non ferma gli altri.
'''
from .base import Estrattore, errore_record, registra
from ..modello import Record
from .. import _percorsi

_percorsi.aggiungi_src()


def _indice_voci(voci):
    """Pre-indicizza `voci` per lookup O(1) dei percorsi media (evita O(M*N) sui DB grandi)."""
    esatto, suffissi, basi = {}, {}, {}
    for v in voci:
        p = (v.percorso or "").replace("\\", "/")
        esatto.setdefault(p, v)
        parti = [x for x in p.split("/") if x]
        for i in range(1, len(parti)):
            suffissi.setdefault("/".join(parti[i:]), v)
        basi.setdefault(p.rsplit("/", 1)[-1].lower(), []).append(v)
    return esatto, suffissi, basi


def _risolvi_voce_indicizzata(relpath, indice):
    if not relpath:
        return None
    esatto, suffissi, basi = indice
    rp = relpath.replace("\\", "/").strip("/")
    if rp in esatto:
        return esatto[rp]
    if rp in suffissi:
        return suffissi[rp]
    cand = basi.get(rp.rsplit("/", 1)[-1].lower(), [])
    return cand[0] if len(cand) == 1 else None


def _risolvi_voce(relpath, voci):
    """Mappa il percorso-media relativo di un messaggio (dal DB) alla Voce del file nell'estrazione:
    prima per suffisso del percorso, poi per nome file (gli UUID dei media WhatsApp sono unici).
    None se il file non è nell'estrazione (es. media non esportati)."""
    if not relpath:
        return None
    rp = relpath.replace("\\", "/").strip("/")
    for v in voci:
        p = (v.percorso or "").replace("\\", "/")
        if p == rp or p.endswith("/" + rp):
            return v
    base = rp.rsplit("/", 1)[-1].lower()
    cand = [v for v in voci if (v.percorso or "").replace("\\", "/").rsplit("/", 1)[-1].lower() == base]
    return cand[0] if len(cand) == 1 else None


class DbAppEstrattore(Estrattore):
    nome = "db_app"

    def applicabile(self, voce):
        import parsing_app
        return bool(voce.sorgente and parsing_app._e_noto(voce.percorso or ""))

    def estrai(self, voci, ctx, evidenza, annullato=None, max_bytes=None):
        # Seriale per scelta: parsing_app lavora già A BLOCCO su tutte le voci
        # ed è parsing SQLite in Python puro, GIL-bound -> i thread non darebbero speedup.
        import parsing_app
        dict_voci = [{"percorso": v.percorso, "sorgente": v.sorgente} for v in voci if v.sorgente]
        errori_out = []
        try:
            kw = {"cancellati": False, "errori_out": errori_out}
            import inspect
            sig = inspect.signature(parsing_app.analizza).parameters
            if "annullato" in sig:
                kw["annullato"] = annullato
            if "max_bytes" in sig:
                kw["max_bytes"] = max_bytes
            recs = parsing_app.analizza(dict_voci, ctx, **kw)
        except Exception as e:
            yield errore_record(evidenza, None, "db_app", e, 0)
            return

        indice = _indice_voci(voci)
        for i, r in enumerate(recs):
            voce_id = None
            v = _risolvi_voce_indicizzata(r.get("db"), indice)   # F7: aggancio di BASE al file-DB sorgente
            if v is not None:                                    # (tracciabilità + anteprima on-demand)
                voce_id = v.id
            if r.get("media"):              # messaggio-media: se il file media è nell'estrazione, è più
                vm = _risolvi_voce_indicizzata(r["media"], indice)   # specifico -> ha la precedenza
                if vm is not None:
                    voce_id = vm.id
            yield Record(id=f"{evidenza.id}#db_app#{i}", evidenza_id=evidenza.id, voce_id=voce_id,
                         tipo_record=r.get("artefatto", "?"), estrattore="db_app",
                         data=r.get("data") or r.get("inizio") or r.get("ultima"),
                         provenienza={"db": r.get("db")}, dati=r)

        for idx, err in enumerate(errori_out):
            perc = err.get("percorso")
            yield Record(
                id=f"{evidenza.id}#db_app#err{idx}",
                evidenza_id=evidenza.id,
                voce_id=None,
                tipo_record="errore",
                estrattore="db_app",
                provenienza={"percorso": perc},
                dati={"errore": err.get("errore"), "percorso": perc},
            )


registra(DbAppEstrattore())
