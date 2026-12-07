'''
Estrattore dei record cancellati da QUALUNQUE SQLite (freelist/freeblock/spazio non allocato),
non solo dai DB noti. Riusa `common/sqlite_cancellati.record_cancellati`.
'''
import os

from .base import Estrattore, errore_record, registra
from ..modello import Record
from .. import _percorsi

_percorsi.aggiungi_src()

_EST_SQLITE = (".db", ".sqlite", ".sqlite3", ".sqlitedb", ".storedata")

# F2: DB di pura telemetria/analytics: churn enorme di record cancellati "spazzatura", nessun dato
# utente probatorio -> il carving dei cancellati li SALTA (restano comunque nell'inventario).
_DENY_ESATTI = {
    "google_app_measurement_local.db", "google_app_measurement.db",
    "deeplinks.db", "reading.db", "pending_event_queue.db",
}
_DENY_FRAMMENTI = ("measurement", "analytics", "telemetry", "crashlytics", "firebase", "datatransport")

# F2: budget per-DB (abortisce i DB patologici; un DB normale finisce molto prima di questi tetti).
_MAX_RECORD_DB = 100_000
_TIMEOUT_DB_S = 45.0


def _db_rumore(basename):
    """True se il basename e' un DB di telemetria/analytics noto (da saltare nel carving cancellati)."""
    b = (basename or "").lower()
    return b in _DENY_ESATTI or any(fr in b for fr in _DENY_FRAMMENTI)


# firme note di contenuti binari comuni, per dire COSA è un BLOB invece di un opaco "<blob 10B>"
_MAGIE = ((b"bplist00", "plist binario Apple"), (b"\xff\xd8\xff", "JPEG"),
          (b"\x89PNG\r\n\x1a\n", "PNG"), (b"GIF8", "GIF"), (b"%PDF", "PDF"),
          (b"\x1f\x8b", "gzip"), (b"PK\x03\x04", "ZIP/Office"),
          (b"SQLite format 3\x00", "SQLite"), (b"RIFF", "RIFF (wav/webp/avi)"))


def _descrivi_blob(b):
    """Segnaposto LEGGIBILE per un BLOB: tipo (se riconosciuto) e dimensione; per i blob minuscoli
    mostra gli esadecimali (spesso sono id/interi/chiavi, più chiari del vecchio '<blob 10B>')."""
    for magic, nome in _MAGIE:
        if b.startswith(magic):
            return f"[{nome}, {len(b)} byte]"
    if len(b) <= 16:
        return f"[binario {len(b)} byte: {b.hex(' ')}]"
    return f"[binario {len(b)} byte]"


def _safe(v):
    """Rende un valore recuperato serializzabile (i BLOB -> descrizione, via i null dalle stringhe)."""
    if isinstance(v, (bytes, bytearray)):
        return _descrivi_blob(bytes(v))
    if isinstance(v, str):
        return v.replace("\x00", "")
    return v


def _pulisci(r, nomi):
    """Normalizza un record recuperato; se la tabella è nota (una sola candidata) e il numero di
    valori combacia, abbina i NOMI delle colonne ai valori -> campo `campi` {colonna: valore}."""
    r = dict(r)
    valori = [_safe(x) for x in r.get("valori") or []]
    r["valori"] = valori
    cols = nomi.get(r.get("tabella")) if r.get("tabella") else None
    if cols and len(cols) == len(valori):
        r["campi"] = dict(zip(cols, valori))
    return r


def carva_db(dati, max_record=_MAX_RECORD_DB, timeout_s=_TIMEOUT_DB_S):
    """F2 (ProcessPool): funzione PURA e picklable. Dai byte di UN DB SQLite calcola lo schema, carva i
    record cancellati (con budget per-DB) e li PULISCE (valori serializzabili). Nessuna dipendenza dal
    contesto: solo byte in ingresso, lista di dict in uscita -> eseguibile in un processo worker."""
    from sqlite_cancellati import record_cancellati, schema_da_bytes
    nomi = schema_da_bytes(dati)
    recs = record_cancellati(dati, {t: len(c) for t, c in nomi.items()},
                             max_record=max_record, timeout_s=timeout_s)
    return [_pulisci(r, nomi) for r in recs]


def _mp_context():
    """Contesto multiprocessing robusto: 'forkserver' (evita i deadlock del fork in un processo con
    thread vivi), con ripiego sul contesto di default se non disponibile."""
    import multiprocessing as mp
    try:
        return mp.get_context("forkserver")
    except (ValueError, OSError):
        return mp.get_context()


class CancellatiEstrattore(Estrattore):
    nome = "cancellati"

    def applicabile(self, voce):
        if not voce.sorgente:
            return False
        base = os.path.basename(voce.percorso or "").lower()
        if _db_rumore(base):        # F2: telemetria/analytics -> niente carving cancellati (solo rumore)
            return False
        return base.endswith(_EST_SQLITE) or voce.mime == "application/x-sqlite3"

    def estrai(self, voci, ctx, evidenza, annullato=None, max_bytes=None):
        # Percorso SERIALE (un DB per volta). Il carving SQLite è Python puro, GIL-bound: i THREAD non
        # darebbero speedup; la parallelizzazione reale è per PROCESSI, in `estrai_in_pool` (F2).
        from sorgente_byte import leggi_byte
        from sqlite_cancellati import record_cancellati, schema_da_bytes
        n = 0
        for v in voci:
            if annullato is not None and annullato():
                break
            if not self.applicabile(v):
                continue
            try:
                dati = leggi_byte({"sorgente": v.sorgente}, ctx, max_bytes=max_bytes)
                nomi = schema_da_bytes(dati)                      # {tabella: [colonne]}
                # passando lo schema (tabella -> n.colonne) il carving ATTRIBUISCE la tabella giusta;
                # il budget per-DB (F2) abortisce i DB patologici senza fermare il job.
                recs = record_cancellati(dati, {t: len(c) for t, c in nomi.items()},
                                         max_record=_MAX_RECORD_DB, timeout_s=_TIMEOUT_DB_S)
            except Exception as e:
                yield errore_record(evidenza, v, "cancellati", e, n)
                continue
            for r in recs:
                n += 1
                yield Record(id=f"{v.id}#canc{n}", evidenza_id=evidenza.id, voce_id=v.id,
                             tipo_record="record_cancellato", estrattore="cancellati",
                             provenienza={"percorso": v.percorso, "tabella": r.get("tabella")},
                             dati=_pulisci(r, nomi))

    def estrai_in_pool(self, voci, ctx, evidenza, max_bytes=None, workers=1, annullato=None):
        """F2 (ProcessPool): come `estrai` ma parallelizza il carving su piu' DB con un pool di
        PROCESSI (il carving e' Python puro: i processi bypassano il GIL, i thread no). I byte si
        leggono nel processo PADRE (il contesto non e' serializzabile); solo `carva_db` va ai worker.
        Restituisce `(voce, [Record])` per ogni DB completato (ordine di completamento). Con workers<=1,
        un solo DB o pool non creabile ricade sul percorso seriale, equivalente a `estrai`."""
        from sorgente_byte import leggi_byte

        def _record(v, puliti):
            return [Record(id=f"{v.id}#canc{i}", evidenza_id=evidenza.id, voce_id=v.id,
                           tipo_record="record_cancellato", estrattore="cancellati",
                           provenienza={"percorso": v.percorso, "tabella": d.get("tabella")},
                           dati=d)
                    for i, d in enumerate(puliti, 1)]

        def _seriale(v):
            dati = leggi_byte({"sorgente": v.sorgente}, ctx, max_bytes=max_bytes)
            return _record(v, carva_db(dati))

        pending = [v for v in voci if self.applicabile(v)]
        nworkers = max(1, min(int(workers or 1), (os.cpu_count() or 1), len(pending) or 1))

        if nworkers <= 1 or len(pending) <= 1:
            for v in pending:
                if annullato is not None and annullato():
                    return
                try:
                    yield v, _seriale(v)
                except Exception as e:
                    yield v, [errore_record(evidenza, v, "cancellati", e, 0)]
            return

        from concurrent.futures import ProcessPoolExecutor, wait, FIRST_COMPLETED
        from collections import deque
        try:
            ex = ProcessPoolExecutor(max_workers=nworkers, mp_context=_mp_context())
        except Exception:
            ex = None
        if ex is None:                                      # niente processi -> seriale
            for v in pending:
                try:
                    yield v, _seriale(v)
                except Exception as e:
                    yield v, [errore_record(evidenza, v, "cancellati", e, 0)]
            return

        futs, pronti, idx = {}, deque(), 0

        def _rifornisci():
            nonlocal idx
            while len(futs) < nworkers and idx < len(pending):
                v = pending[idx]; idx += 1
                try:
                    dati = leggi_byte({"sorgente": v.sorgente}, ctx, max_bytes=max_bytes)
                except Exception as e:                      # lettura fallita: segnala subito, non va al pool
                    pronti.append((v, [errore_record(evidenza, v, "cancellati", e, 0)]))
                    continue
                futs[ex.submit(carva_db, dati)] = v

        try:
            _rifornisci()
            while futs or pronti:
                while pronti:
                    yield pronti.popleft()
                if not futs:
                    break
                done, _ = wait(list(futs), return_when=FIRST_COMPLETED)
                for f in done:
                    v = futs.pop(f)
                    try:
                        yield v, _record(v, f.result())
                    except Exception as e:
                        yield v, [errore_record(evidenza, v, "cancellati", e, 0)]
                if annullato is not None and annullato():   # stop: non sottometto altri DB
                    break
                _rifornisci()
        finally:
            ex.shutdown(wait=False, cancel_futures=True)


registra(CancellatiEstrattore())
