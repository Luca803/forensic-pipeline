'''
Estrattore degli artefatti di sistema Windows (Event Log, Registro, Prefetch, LNK, Cestino,
AmCache, SRUM, JumpList, ShellBags). Collante diverso dagli estrattori a byte: usa il file system
TSK dell'adattatore (`fs_tsk`) ed esegue i parser `artefatti/*.analizza(fs)` su TUTTE le partizioni.
Firma propria `estrai(evidenza, adattatore, scelti)`: la façade lo invoca a parte (non con (voci, ctx)).
'''
import re

from .base import errore_record, registra
from ..modello import Record
from .. import _percorsi

_percorsi.aggiungi_src()
from forense_io import log_forense  # noqa: E402

_log = log_forense("estrattori.artefatti_win")

# Timestamp ISO-8601 (con o senza frazione di secondo).
_RE_ISO = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}")

# Chiavi-data usate dai parser Windows, in ordine di preferenza (la data piu' "evento"
# per prima): cosi' l'artefatto compare in timeline / filtri per data con un timestamp sensato.
_CHIAVI_DATA = (
    "iniziato", "generato", "ultima_esecuzione", "esecuzione", "scritto",
    "ultima", "ultimo_accesso", "accesso", "ultimo_uso",
    "cancellato", "modificato", "registrato", "installato", "creato", "data",
)


def _data_record(rec):
    """Sceglie una data rappresentativa dal record di un artefatto Windows (per la timeline):
    prima le chiavi-data note in ordine di priorita', poi come fallback il primo valore che
    sembra un timestamp ISO-8601. `None` se il record non ha date."""
    if not isinstance(rec, dict):
        return None
    for k in _CHIAVI_DATA:
        v = rec.get(k)
        if isinstance(v, str) and _RE_ISO.match(v):
            return v
    for v in rec.values():
        if isinstance(v, str) and _RE_ISO.match(v):
            return v
    return None


def _records(risultati):
    """I parser restituiscono una lista (un record per voce) o un dict (un report): uniformo in lista."""
    if isinstance(risultati, list):
        return risultati
    if isinstance(risultati, dict):
        return [risultati]
    return []


# F5: parser che ritornano un dict aggregato -> quali sotto-liste "esplodere" in record singoli
# (chiave della lista -> tipo_record del figlio). Gli altri parser restano un record per risultato.
# Il 'registro' NON e' qui: e' un report di sistema per-macchina, va tenuto come singolo aggregato.
_ESPLOSIONE = {
    "amcache": [("file_eseguiti", "win_amcache_file"), ("app_installate", "win_amcache_app")],
    "srum":    [("uso_rete", "win_srum_uso_rete")],
    "browser": [("cronologia", "win_browser_cronologia"), ("download", "win_browser_download")],
}


def _espandi_record(evidenza_id, nome, off, i, rec):
    """F5: se il parser `nome` ritorna un dict aggregato con sotto-liste note, emette un Record per
    sotto-elemento (con `tipo_record` dedicato e il contesto scalare del padre, es. browser/profilo)
    piu' un record-sommario leggero (liste -> conteggi). Altrimenti un solo Record `win_<nome>`.
    Ritorna sempre una lista di Record."""
    spec = _ESPLOSIONE.get(nome)
    if spec and isinstance(rec, dict) and any(isinstance(rec.get(k), list) for k, _ in spec):
        contesto = {k: v for k, v in rec.items() if not isinstance(v, list)}   # identita'/scalari del padre
        out = []
        for chiave, tipo_figlio in spec:
            for j, el in enumerate(rec.get(chiave) or []):
                if not isinstance(el, dict):
                    continue
                out.append(Record(
                    id=f"{evidenza_id}#{nome}#{off}#{i}#{chiave}#{j}",
                    evidenza_id=evidenza_id, voce_id=None,
                    tipo_record=tipo_figlio, estrattore="artefatti_win",
                    data=_data_record(el), provenienza={"parser": nome, "offset": off},
                    dati={**contesto, **el}))
        sommario = dict(contesto)
        for chiave, _tf in spec:
            if isinstance(rec.get(chiave), list):
                sommario[f"n_{chiave}"] = len(rec[chiave])
        out.append(Record(
            id=f"{evidenza_id}#{nome}#{off}#{i}",
            evidenza_id=evidenza_id, voce_id=None,
            tipo_record=f"win_{nome}", estrattore="artefatti_win",
            data=_data_record(sommario), provenienza={"parser": nome, "offset": off},
            dati=sommario))
        return out
    return [Record(
        id=f"{evidenza_id}#{nome}#{off}#{i}",
        evidenza_id=evidenza_id, voce_id=None,
        tipo_record=f"win_{nome}", estrattore="artefatti_win",
        data=_data_record(rec), provenienza={"parser": nome, "offset": off},
        dati=rec)]


class ArtefattiWinEstrattore:
    nome = "artefatti_win"

    def applicabile(self, voce):
        return False        # lavora a livello di evidenza (disco), non per-voce

    def estrai(self, evidenza, adattatore, scelti=None, password=None, annullato=None):
        import analizza as orch     # artefatti/analizza.py (orchestratore lazy)
        fs_tsk = adattatore.fs_tsk(evidenza, password)
        if not fs_tsk:
            return
        img, partizioni = fs_tsk
        nomi = scelti or list(orch.ANALIZZATORI)
        try:
            for part in partizioni:
                if annullato is not None and annullato():
                    break
                fs = part["fs"]
                off = part.get("offset", 0)
                for nome in nomi:
                    if annullato is not None and annullato():
                        break
                    try:
                        fn = orch.ottieni_analizzatore(nome) if hasattr(orch, "ottieni_analizzatore") else orch.ANALIZZATORI[nome]
                        risultati = fn(fs)
                    except Exception as e:
                        _log.warning("parser artefatti_win %s su offset=%s fallito: %s", nome, off, e)
                        yield errore_record(evidenza, None, f"artefatti_win:{nome}", e, off)
                        continue
                    for i, rec in enumerate(_records(risultati)):
                        if not rec:           # parser senza risultati per questo artefatto: niente record vuoto
                            continue
                        if isinstance(rec, dict) and "errore" in rec:
                            yield Record(
                                id=f"{evidenza.id}#{nome}#{off}#err{i}",
                                evidenza_id=evidenza.id,
                                voce_id=None,
                                tipo_record="errore",
                                estrattore=f"artefatti_win:{nome}",
                                provenienza={"parser": nome, "offset": off},
                                dati=rec,
                            )
                            continue
                        yield from _espandi_record(evidenza.id, nome, off, i, rec)
        finally:
            if img is not None:
                try:
                    img.close()
                except Exception as e:
                    _log.debug("errore chiusura immagine artefatti_win: %s", e)


registra(ArtefattiWinEstrattore())
