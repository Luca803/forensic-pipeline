'''
Store del "caso": una cartella `NOME.caso/` con dentro `caso.sqlite`. È la persistenza
dei risultati (evidenze, voci, record estratti) e la base della ricerca/filtri della UI.
Ricerca testuale via FTS5 se disponibile, altrimenti fallback a LIKE. Vedi spec §4.
'''
import os
import json
import sqlite3
import datetime
import threading

from .modello import Evidenza, Voce, Record

NOME_DB = "caso.sqlite"
_BLOCCO = 500   # righe per commit nelle scritture in streaming
_TABELLE = {"caso", "evidenze", "voci", "record", "selezioni", "copertura", "jobs", "job_checkpoints"}

# Fonte di verità unica del "cancellato" combinato L1+L2+L3 (richiede il JOIN record->voci):
# L2 = record cancellato dentro un file vivo; L3 = file recuperato per firma (carving);
# L1 = record su un file (voce) cancellato.
_CANC_SQL = "(record.tipo_record IN ('record_cancellato','file_carvato') OR voci.cancellato=1)"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS caso(nome TEXT, creato TEXT, versione_app TEXT, note TEXT);
CREATE TABLE IF NOT EXISTS evidenze(id TEXT PRIMARY KEY, percorso TEXT, formato TEXT, strato TEXT,
    cifrato INTEGER, gestito INTEGER, motivo TEXT, adattatore TEXT, meta_json TEXT);
CREATE TABLE IF NOT EXISTS voci(id TEXT PRIMARY KEY, evidenza_id TEXT, percorso TEXT, tipo TEXT,
    dimensione INTEGER, mime TEXT, categoria TEXT, utilita TEXT, motivo_utilita TEXT,
    cancellato INTEGER, cifrato INTEGER, date_json TEXT, sorgente_json TEXT, hash_json TEXT, extra_json TEXT);
CREATE TABLE IF NOT EXISTS record(rid INTEGER PRIMARY KEY, id TEXT, evidenza_id TEXT, voce_id TEXT,
    tipo_record TEXT, estrattore TEXT, derivato INTEGER, data TEXT, provenienza_json TEXT,
    dati_json TEXT, testo_cerca TEXT, lat REAL, lon REAL);
CREATE TABLE IF NOT EXISTS selezioni(voce_id TEXT, estrattore TEXT);
CREATE TABLE IF NOT EXISTS copertura(estrattore TEXT, ok INTEGER, errori INTEGER, saltati INTEGER);
CREATE TABLE IF NOT EXISTS jobs(
    job_id TEXT PRIMARY KEY,
    input_path TEXT,
    state TEXT,
    phase TEXT,
    config_json TEXT,
    current_evidence TEXT,
    current_extractor TEXT,
    current_item TEXT,
    processed_items INTEGER DEFAULT 0,
    total_items INTEGER DEFAULT 0,
    error_count INTEGER DEFAULT 0,
    last_error TEXT,
    warnings_json TEXT,
    coverage_json TEXT,
    export_id TEXT,
    elapsed_seconds REAL DEFAULT 0.0,
    owner_token TEXT,
    created_at TEXT,
    started_at TEXT,
    updated_at TEXT,
    finished_at TEXT
);
CREATE TABLE IF NOT EXISTS job_checkpoints(
    job_id TEXT NOT NULL,
    scope TEXT NOT NULL,
    evidenza_id TEXT NOT NULL DEFAULT '',
    extractor TEXT NOT NULL DEFAULT '',
    item_id TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'completed',
    updated_at TEXT,
    PRIMARY KEY (job_id, scope, evidenza_id, extractor, item_id)
);
"""

_INDICI = """
CREATE INDEX IF NOT EXISTS idx_record_ev ON record(evidenza_id);
CREATE INDEX IF NOT EXISTS idx_record_tipo ON record(tipo_record);
CREATE INDEX IF NOT EXISTS idx_record_voce ON record(voce_id);
CREATE INDEX IF NOT EXISTS idx_record_data ON record(data);
CREATE INDEX IF NOT EXISTS idx_record_geo ON record(lat, lon);
CREATE INDEX IF NOT EXISTS idx_voci_ev_canc ON voci(evidenza_id, cancellato);
CREATE INDEX IF NOT EXISTS idx_cp_lookup ON job_checkpoints(job_id, scope, evidenza_id, extractor);
"""

_INDICE_UNICO_RECORD = "CREATE UNIQUE INDEX IF NOT EXISTS idx_record_unique_id ON record(id)"

_FTS = """
CREATE VIRTUAL TABLE IF NOT EXISTS record_fts USING fts5(testo_cerca, content='record', content_rowid='rid');
CREATE TRIGGER IF NOT EXISTS record_ai AFTER INSERT ON record BEGIN
    INSERT INTO record_fts(rowid, testo_cerca) VALUES (new.rid, new.testo_cerca);
END;
"""


def _configura_con(con):
    """Configura WAL + busy_timeout per accessi concorrenti sicuri."""
    con.execute("PRAGMA busy_timeout=5000")
    try:
        con.execute("PRAGMA journal_mode=WAL")
    except sqlite3.OperationalError:
        pass


def _ha_fts5(con):
    """Vero se il modulo FTS5 è compilato nel sqlite3 di sistema."""
    try:
        con.execute("CREATE VIRTUAL TABLE temp.__fts5_check USING fts5(x)")
        con.execute("DROP TABLE temp.__fts5_check")
        return True
    except sqlite3.OperationalError:
        return False


def _ha_json(con):
    """Vero se il modulo JSON1 (json_extract) è disponibile: serve ai filtri per app/interlocutore."""
    try:
        con.execute("SELECT json_extract('{}','$.x')")
        return True
    except sqlite3.OperationalError:
        return False


def _tabella_esiste(con, nome):
    r = con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (nome,)).fetchone()
    return r is not None


def _testo_cerca(r: Record):
    """Testo indicizzabile di un record: tipo + payload + provenienza."""
    pezzi = [r.tipo_record, json.dumps(r.dati, ensure_ascii=False),
             json.dumps(r.provenienza, ensure_ascii=False)]
    return " ".join(p for p in pezzi if p)


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _coord_record(dati):
    """F6: proietta lat/lon PIATTE da un record, così la ricerca può filtrare per area
    senza estrazione JSON. Le coordinate stanno sotto `exif.GPS.{lat,lon}` (media) oppure
    `gps.{lat,lon}` (posizioni/foto). Ritorna (lat, lon) float validi, o (None, None) se
    assenti, non numeriche o fuori dai limiti geografici (coordinate spurie scartate)."""
    if not isinstance(dati, dict):
        return (None, None)
    exif = dati.get("exif")
    fonti = (exif.get("GPS") if isinstance(exif, dict) else None, dati.get("gps"))
    for fonte in fonti:
        if isinstance(fonte, dict):
            lat, lon = _num(fonte.get("lat")), _num(fonte.get("lon"))
            if lat is not None and lon is not None and -90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0:
                return (lat, lon)
    return (None, None)


class Caso:
    def __init__(self, con, cartella, fts):
        self._con = con
        self.cartella = str(cartella)
        self._fts = fts
        self._json = _ha_json(con)
        self._lock = threading.RLock()
        self._chiuso = False

    # --- apertura/creazione ---
    @classmethod
    def crea(cls, cartella, nome, note=""):
        cartella = str(cartella)
        if os.path.exists(os.path.join(cartella, NOME_DB)):   # NON riusare un caso esistente: i record
            raise FileExistsError(cartella)                   # si sommerebbero a quelli vecchi (usa un altro nome)
        os.makedirs(cartella, exist_ok=True)
        # check_same_thread=False + RLock + WAL: scrittura streaming da Lavoro e letture concorrenti UI
        con = sqlite3.connect(os.path.join(cartella, NOME_DB), check_same_thread=False)
        _configura_con(con)
        con.executescript(_SCHEMA)
        con.executescript(_INDICI)
        con.execute(_INDICE_UNICO_RECORD)
        fts = _ha_fts5(con)
        if fts:
            con.executescript(_FTS)
        con.execute("INSERT INTO caso(nome, creato, versione_app, note) VALUES(?,?,?,?)",
                    (nome, datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                     "0.1", note or ""))
        con.commit()
        return cls(con, cartella, fts)

    @classmethod
    def apri(cls, cartella):
        cartella = str(cartella)
        con = sqlite3.connect(os.path.join(cartella, NOME_DB), check_same_thread=False)
        _configura_con(con)
        try:                                   # migrazione: casi creati prima di meta_json
            con.execute("ALTER TABLE evidenze ADD COLUMN meta_json TEXT"); con.commit()
        except sqlite3.OperationalError:
            pass                               # colonna già presente
        for _col in ("lat", "lon"):            # F6: casi creati prima delle coordinate piatte
            try:
                con.execute(f"ALTER TABLE record ADD COLUMN {_col} REAL"); con.commit()
            except sqlite3.OperationalError:
                pass                           # colonna già presente
        con.executescript("""
            CREATE TABLE IF NOT EXISTS jobs(
                job_id TEXT PRIMARY KEY, input_path TEXT, state TEXT, phase TEXT, config_json TEXT,
                current_evidence TEXT, current_extractor TEXT, current_item TEXT,
                processed_items INTEGER DEFAULT 0, total_items INTEGER DEFAULT 0,
                error_count INTEGER DEFAULT 0, last_error TEXT, warnings_json TEXT,
                coverage_json TEXT, export_id TEXT, elapsed_seconds REAL DEFAULT 0.0,
                owner_token TEXT, created_at TEXT, started_at TEXT, updated_at TEXT, finished_at TEXT
            );
            CREATE TABLE IF NOT EXISTS job_checkpoints(
                job_id TEXT NOT NULL, scope TEXT NOT NULL, evidenza_id TEXT NOT NULL DEFAULT '',
                extractor TEXT NOT NULL DEFAULT '', item_id TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'completed', updated_at TEXT,
                PRIMARY KEY (job_id, scope, evidenza_id, extractor, item_id)
            );
        """)
        try:
            con.executescript(_INDICI)
        except sqlite3.OperationalError:
            pass
        try:
            con.execute(_INDICE_UNICO_RECORD)
        except sqlite3.IntegrityError:
            pass
        con.commit()
        return cls(con, cartella, _tabella_esiste(con, "record_fts"))

    def leggi_caso_meta(self):
        with self._lock:
            row = self._con.execute("SELECT nome, creato, versione_app, note FROM caso LIMIT 1").fetchone()
        if not row:
            return {"nome": os.path.basename(self.cartella.rstrip("/")), "creato": None,
                    "versione_app": "0.1", "note": ""}
        return {"nome": row[0], "creato": row[1], "versione_app": row[2], "note": row[3] or ""}

    def rinomina(self, nome):
        """Aggiorna il nome del caso (unica riga della tabella `caso`)."""
        with self._lock:
            self._con.execute("UPDATE caso SET nome=?", (nome,))
            self._con.commit()

    def chiudi(self):
        with self._lock:
            if self._chiuso:
                return
            self._chiuso = True
            self._con.commit()
            self._con.close()

    # --- scritture ---
    def aggiungi_evidenza(self, ev: Evidenza):
        with self._lock:
            self._con.execute(
                "INSERT OR REPLACE INTO evidenze(id,percorso,formato,strato,cifrato,gestito,motivo,adattatore,meta_json)"
                " VALUES(?,?,?,?,?,?,?,?,?)",
                (ev.id, ev.percorso, ev.formato, ev.strato, int(ev.cifrato), int(ev.gestito), ev.motivo,
                 ev.adattatore, json.dumps(getattr(ev, "meta", {}) or {}, ensure_ascii=False)))
            self._con.commit()

    def aggiungi_voci(self, voci):
        righe = ((v.id, v.evidenza_id, v.percorso, v.tipo, v.dimensione, v.mime, v.categoria,
                  v.utilita, v.motivo_utilita, int(v.cancellato), int(v.cifrato),
                  json.dumps(v.date, ensure_ascii=False), json.dumps(v.sorgente, ensure_ascii=False),
                  json.dumps(v.hash, ensure_ascii=False), json.dumps(v.extra, ensure_ascii=False)) for v in voci)
        self._esegui_a_blocchi(
            "INSERT OR REPLACE INTO voci(id,evidenza_id,percorso,tipo,dimensione,mime,categoria,"
            "utilita,motivo_utilita,cancellato,cifrato,date_json,sorgente_json,hash_json,extra_json)"
            " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", righe)

    def aggiungi_record(self, record):
        righe = ((r.id, r.evidenza_id, r.voce_id, r.tipo_record, r.estrattore, int(r.derivato),
                  r.data, json.dumps(r.provenienza, ensure_ascii=False),
                  json.dumps(r.dati, ensure_ascii=False), _testo_cerca(r), *_coord_record(r.dati))
                 for r in record)
        self._esegui_a_blocchi(
            "INSERT OR IGNORE INTO record(id,evidenza_id,voce_id,tipo_record,estrattore,derivato,data,"
            "provenienza_json,dati_json,testo_cerca,lat,lon) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", righe)

    def aggiungi_record_con_checkpoint(self, record, checkpoints):
        """Scrive record (idempotente) e relativi checkpoint in un'unica transazione atomica."""
        r_rows = [
            (r.id, r.evidenza_id, r.voce_id, r.tipo_record, r.estrattore, int(r.derivato),
             r.data, json.dumps(r.provenienza, ensure_ascii=False),
             json.dumps(r.dati, ensure_ascii=False), _testo_cerca(r), *_coord_record(r.dati))
            for r in (record or ())
        ]
        now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        c_rows = [
            (cp[0], cp[1], cp[2] or "", cp[3] or "", cp[4] or "",
             cp[5] if len(cp) > 5 else "completed",
             cp[6] if len(cp) > 6 else now)
            for cp in (checkpoints or ())
        ]
        if not r_rows and not c_rows:
            return
        with self._lock:
            if r_rows:
                self._con.executemany(
                    "INSERT OR IGNORE INTO record(id,evidenza_id,voce_id,tipo_record,estrattore,derivato,data,"
                    "provenienza_json,dati_json,testo_cerca,lat,lon) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", r_rows)
            if c_rows:
                self._con.executemany(
                    "INSERT OR REPLACE INTO job_checkpoints"
                    "(job_id,scope,evidenza_id,extractor,item_id,status,updated_at) VALUES(?,?,?,?,?,?,?)",
                    c_rows)
            self._con.commit()

    # --- job & checkpoint ---
    def salva_job(self, job: dict):
        with self._lock:
            self._con.execute(
                "INSERT OR REPLACE INTO jobs("
                "job_id,input_path,state,phase,config_json,current_evidence,current_extractor,"
                "current_item,processed_items,total_items,error_count,last_error,warnings_json,"
                "coverage_json,export_id,elapsed_seconds,owner_token,created_at,started_at,"
                "updated_at,finished_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    job["job_id"], job.get("input_path"), job.get("state"), job.get("phase"),
                    json.dumps(job.get("config") or {}, ensure_ascii=False),
                    job.get("current_evidence"), job.get("current_extractor"), job.get("current_item"),
                    int(job.get("processed_items") or 0), int(job.get("total_items") or 0),
                    int(job.get("error_count") or 0), job.get("last_error"),
                    json.dumps(job.get("recent_warnings") or [], ensure_ascii=False),
                    json.dumps(job.get("coverage") or {}, ensure_ascii=False),
                    job.get("export_id"), float(job.get("elapsed_seconds") or 0.0),
                    job.get("owner_token"), job.get("created_at"), job.get("started_at"),
                    job.get("updated_at"), job.get("finished_at"),
                ),
            )
            self._con.commit()

    @staticmethod
    def _job_da_riga(cols, row):
        raw = dict(zip(cols, row))
        return {
            "job_id": raw["job_id"],
            "input_path": raw["input_path"] or "",
            "state": raw["state"],
            "phase": raw["phase"],
            "config": json.loads(raw["config_json"]) if raw.get("config_json") else {},
            "current_evidence": raw["current_evidence"],
            "current_extractor": raw["current_extractor"],
            "current_item": raw["current_item"],
            "processed_items": int(raw["processed_items"] or 0),
            "total_items": int(raw["total_items"] or 0),
            "error_count": int(raw["error_count"] or 0),
            "last_error": raw["last_error"],
            "recent_warnings": json.loads(raw["warnings_json"]) if raw.get("warnings_json") else [],
            "coverage": json.loads(raw["coverage_json"]) if raw.get("coverage_json") else {},
            "export_id": raw["export_id"],
            "elapsed_seconds": float(raw["elapsed_seconds"] or 0.0),
            "owner_token": raw["owner_token"],
            "created_at": raw["created_at"],
            "started_at": raw["started_at"],
            "updated_at": raw["updated_at"],
            "finished_at": raw["finished_at"],
        }

    def leggi_job(self, job_id: str):
        with self._lock:
            cur = self._con.execute("SELECT * FROM jobs WHERE job_id=?", (job_id,))
            cols = [d[0] for d in cur.description]
            row = cur.fetchone()
            cur.close()
        return self._job_da_riga(cols, row) if row else None

    def lista_jobs(self):
        with self._lock:
            cur = self._con.execute("SELECT * FROM jobs ORDER BY created_at DESC")
            cols = [d[0] for d in cur.description]
            rows = cur.fetchall()
            cur.close()
        return [self._job_da_riga(cols, r) for r in rows]

    def marca_checkpoint(self, job_id: str, scope: str, evidenza_id: str = "",
                         extractor: str = "", item_id: str = "", status: str = "completed"):
        now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        with self._lock:
            self._con.execute(
                "INSERT OR REPLACE INTO job_checkpoints"
                "(job_id,scope,evidenza_id,extractor,item_id,status,updated_at) VALUES(?,?,?,?,?,?,?)",
                (job_id, scope, evidenza_id or "", extractor or "", item_id or "", status, now),
            )
            self._con.commit()

    def ha_checkpoint(self, job_id: str, scope: str, evidenza_id: str = "",
                      extractor: str = "", item_id: str = "") -> bool:
        with self._lock:
            row = self._con.execute(
                "SELECT 1 FROM job_checkpoints "
                "WHERE job_id=? AND scope=? AND evidenza_id=? AND extractor=? AND item_id=?",
                (job_id, scope, evidenza_id or "", extractor or "", item_id or ""),
            ).fetchone()
        return row is not None

    def checkpoint_completati(self, job_id: str, scope: str, evidenza_id: str = "",
                              extractor: str = "") -> set:
        with self._lock:
            rows = self._con.execute(
                "SELECT item_id FROM job_checkpoints "
                "WHERE job_id=? AND scope=? AND evidenza_id=? AND extractor=?",
                (job_id, scope, evidenza_id or "", extractor or ""),
            ).fetchall()
        return {r[0] for r in rows}

    def copertura(self, dati: dict):
        righe = [(e, v.get("ok", 0), v.get("errori", 0), v.get("saltati", 0)) for e, v in dati.items()]
        with self._lock:
            self._con.executemany("INSERT INTO copertura(estrattore,ok,errori,saltati) VALUES(?,?,?,?)", righe)
            self._con.commit()

    def _esegui_a_blocchi(self, sql, righe):
        blocco = []
        for r in righe:
            blocco.append(r)
            if len(blocco) >= _BLOCCO:
                with self._lock:
                    self._con.executemany(sql, blocco)
                    self._con.commit()
                blocco = []
        if blocco:
            with self._lock:
                self._con.executemany(sql, blocco)
                self._con.commit()

    # --- letture ---
    _REC_COLS = ("record.id, record.evidenza_id, record.voce_id, record.tipo_record, "
                 "record.estrattore, record.data, record.provenienza_json, record.dati_json")

    def _dove(self, filtri, testo):
        """Clausole WHERE + params per la tabella `record`, condivise tra `query` e `itera_record`."""
        dove, params = [], []
        for col in ("tipo_record", "evidenza_id", "estrattore", "voce_id"):
            if filtri and col in filtri:
                dove.append(f"record.{col}=?"); params.append(filtri[col])
        if filtri and filtri.get("tipi"):                 # filtro per più tipi (una "categoria")
            tipi = list(filtri["tipi"])
            dove.append("record.tipo_record IN (%s)" % ",".join("?" for _ in tipi)); params.extend(tipi)
        if filtri and filtri.get("data_da"):              # intervallo di date: confronto sui primi 10 char
            dove.append("record.data!='' AND substr(record.data,1,10) >= ?"); params.append(filtri["data_da"][:10])
        if filtri and filtri.get("data_a"):               # (estremi inclusi, 'AAAA-MM-GG')
            dove.append("record.data!='' AND substr(record.data,1,10) <= ?"); params.append(filtri["data_a"][:10])
        if filtri and filtri.get("app"):                  # app esatta (WhatsApp, SMS, ...)
            if self._json:
                dove.append("json_extract(record.dati_json,'$.app') = ?"); params.append(filtri["app"])
            else:                                         # senza JSON1: ripiego sul testo indicizzato
                dove.append("record.testo_cerca LIKE ?"); params.append(f"%{filtri['app']}%")
        if filtri and filtri.get("interlocutore"):        # interlocutore/chat: numero, nome, mittente, ...
            term = f"%{filtri['interlocutore']}%"
            if self._json:
                chiavi = ("interlocutore", "numero", "contatto", "da", "a", "mittente", "nome")
                dove.append("(" + " OR ".join(f"json_extract(record.dati_json,'$.{k}') LIKE ?" for k in chiavi) + ")")
                params.extend([term] * len(chiavi))
            else:
                dove.append("record.testo_cerca LIKE ?"); params.append(term)
        if filtri and filtri.get("direzione"):            # direzione semantica: messaggi (da_me) + chiamate (direzione)
            dz = filtri["direzione"]
            if self._json:
                da_me = "json_extract(record.dati_json,'$.da_me')"
                direz = "json_extract(record.dati_json,'$.direzione')"
                if dz == "inviati":
                    dove.append(f"({da_me}=1 OR {direz}='uscente')")
                elif dz == "ricevuti":
                    dove.append(f"({da_me}=0 OR {direz}='entrante')")
                elif dz == "perse":
                    dove.append(f"{direz}='persa'")
            else:
                mappa = {"inviati": ['%"da_me": true%', '%"direzione": "uscente"%'],
                         "ricevuti": ['%"da_me": false%', '%"direzione": "entrante"%'],
                         "perse": ['%"direzione": "persa"%']}
                pat = mappa.get(dz, [])
                if pat:
                    dove.append("(" + " OR ".join("record.dati_json LIKE ?" for _ in pat) + ")")
                    params.extend(pat)
        if filtri and filtri.get("con_allegati_media"):
            if self._json:
                dove.append("(json_extract(record.dati_json,'$.n_allegati') > 0 "
                            "OR (json_extract(record.dati_json,'$.media') IS NOT NULL "
                            "AND json_extract(record.dati_json,'$.media') != ''))")
            else:
                dove.append("(record.dati_json LIKE '%\"allegati\": [%' OR record.dati_json LIKE '%\"media\": \"%')")
        if filtri and filtri.get("geo"):                  # F6: riquadro geografico sulle colonne native lat/lon
            g = filtri["geo"]
            dove.append("record.lat IS NOT NULL AND record.lat BETWEEN ? AND ? "
                        "AND record.lon BETWEEN ? AND ?")
            params.extend([g["lat_min"], g["lat_max"], g["lon_min"], g["lon_max"]])
        if filtri and filtri.get("solo_cancellati"):
            dove.append(_CANC_SQL)
        if testo:
            if self._fts:
                frase = '"' + testo.replace('"', '""') + '"'
                dove.append("record.rid IN (SELECT rowid FROM record_fts WHERE record_fts MATCH ?)"); params.append(frase)
            else:
                dove.append("record.testo_cerca LIKE ?"); params.append(f"%{testo}%")
        return dove, params

    def query(self, filtri=None, testo=None, limite=None, offset=0):
        sql = f"SELECT {self._REC_COLS}, {_CANC_SQL} AS cancellato FROM record LEFT JOIN voci ON record.voce_id = voci.id"
        dove, params = self._dove(filtri, testo)
        if dove:
            sql += " WHERE " + " AND ".join(dove)
        if limite is not None:
            sql += " LIMIT ?"
            params.append(int(limite))
            if offset:
                sql += " OFFSET ?"
                params.append(int(offset))
        elif offset:
            sql += " LIMIT -1 OFFSET ?"
            params.append(int(offset))
        with self._lock:
            cur = self._con.execute(sql, params)
            cols = [d[0] for d in cur.description]
            rows = cur.fetchall()
            cur.close()
        return [dict(zip(cols, row)) for row in rows]

    def conta_query(self, filtri=None, testo=None) -> int:
        sql = "SELECT COUNT(*) FROM record LEFT JOIN voci ON record.voce_id = voci.id"
        dove, params = self._dove(filtri, testo)
        if dove:
            sql += " WHERE " + " AND ".join(dove)
        with self._lock:
            return int(self._con.execute(sql, params).fetchone()[0])

    def itera_record(self, filtri=None):
        """Come `query(filtri)` ma in STREAMING a blocchi sotto lock: niente lista completa in RAM."""
        sql = f"SELECT {self._REC_COLS}, {_CANC_SQL} AS cancellato FROM record LEFT JOIN voci ON record.voce_id = voci.id"
        dove, params = self._dove(filtri, None)
        if dove:
            sql += " WHERE " + " AND ".join(dove)
        cur = None
        try:
            with self._lock:
                cur = self._con.execute(sql, params)
                cols = [d[0] for d in cur.description]
            while True:
                with self._lock:
                    rows = cur.fetchmany(_BLOCCO)
                if not rows:
                    break
                for row in rows:
                    yield dict(zip(cols, row))
        finally:
            if cur is not None:
                with self._lock:
                    try:
                        cur.close()
                    except sqlite3.Error:
                        pass

    def conta(self, tabella):
        if tabella not in _TABELLE:
            raise ValueError(f"tabella sconosciuta: {tabella}")
        with self._lock:
            return self._con.execute(f"SELECT count(*) FROM {tabella}").fetchone()[0]

    def conta_cancellati(self, evidenza_id=None):
        sql = f"SELECT COUNT(*) FROM record LEFT JOIN voci ON record.voce_id=voci.id WHERE {_CANC_SQL}"
        params = []
        if evidenza_id:
            sql += " AND record.evidenza_id=?"; params.append(evidenza_id)
        with self._lock:
            return self._con.execute(sql, params).fetchone()[0]

    def conta_tipi(self, evidenza_id=None):
        sql, params = "SELECT tipo_record, COUNT(*) FROM record", []
        if evidenza_id:
            sql += " WHERE evidenza_id=?"; params.append(evidenza_id)
        sql += " GROUP BY tipo_record"
        with self._lock:
            rows = self._con.execute(sql, params).fetchall()
        return {t: n for t, n in rows}

    def app_distinte(self, evidenza_id=None):
        if not self._json:
            return []
        sql = ("SELECT DISTINCT json_extract(dati_json,'$.app') FROM record"
               " WHERE json_extract(dati_json,'$.app') IS NOT NULL")
        params = []
        if evidenza_id:
            sql += " AND evidenza_id=?"; params.append(evidenza_id)
        sql += " ORDER BY 1"
        with self._lock:
            rows = self._con.execute(sql, params).fetchall()
        return [a for (a,) in rows if a]

    def intervallo_date(self, evidenza_id=None):
        sql = "SELECT MIN(data), MAX(data) FROM record WHERE data IS NOT NULL AND data!=''"
        params = []
        if evidenza_id:
            sql += " AND evidenza_id=?"; params.append(evidenza_id)
        with self._lock:
            r = self._con.execute(sql, params).fetchone()
        return (r[0], r[1]) if r else (None, None)

    def leggi_evidenze(self):
        with self._lock:
            rows = self._con.execute(
                "SELECT id, formato, percorso, cifrato, adattatore, meta_json FROM evidenze"
            ).fetchall()
        out = []
        for a, b, c, d, e, m in rows:
            out.append({"id": a, "formato": b, "percorso": c, "cifrato": bool(d), "adattatore": e,
                        "meta": json.loads(m) if m else {}})
        return out

    def leggi_evidenze_modelli(self):
        with self._lock:
            rows = self._con.execute(
                "SELECT id, percorso, formato, strato, cifrato, gestito, motivo, adattatore, meta_json FROM evidenze"
            ).fetchall()
        out = []
        for eid, perc, fmt, strato, cif, gest, mot, ad, meta_s in rows:
            meta = json.loads(meta_s) if meta_s else {}
            sdk_info = meta.get("_sdk") or {}
            out.append(Evidenza(
                id=eid, percorso=perc, formato=fmt, strato=strato or "",
                riconosciuto_da=sdk_info.get("riconosciuto_da", ""),
                tipo_voce=sdk_info.get("tipo_voce", "file"),
                segmenti=sdk_info.get("segmenti", []),
                mime=sdk_info.get("mime"),
                descrizione=sdk_info.get("descrizione"),
                cifrato=bool(cif), gestito=bool(gest), motivo=mot,
                adattatore=ad, meta=meta,
            ))
        return out

    _VOCE_COLS = ("id,evidenza_id,percorso,tipo,dimensione,mime,categoria,utilita,motivo_utilita,"
                  "cancellato,cifrato,date_json,sorgente_json,hash_json,extra_json")

    @staticmethod
    def _voce_da_riga(r):
        return Voce(
            id=r[0], evidenza_id=r[1], percorso=r[2], tipo=r[3], dimensione=r[4], mime=r[5],
            categoria=r[6], utilita=r[7], motivo_utilita=r[8], cancellato=bool(r[9]), cifrato=bool(r[10]),
            date=json.loads(r[11]) if r[11] else {},
            sorgente=json.loads(r[12]) if r[12] and r[12] != "null" else None,
            hash=json.loads(r[13]) if r[13] and r[13] != "null" else None,
            extra=json.loads(r[14]) if r[14] else {})

    def leggi_voci(self):
        with self._lock:
            rows = self._con.execute(f"SELECT {self._VOCE_COLS} FROM voci").fetchall()
        return [self._voce_da_riga(r) for r in rows]

    def leggi_voci_filtrate(self, evidenza_id=None, categoria=None, solo_cancellati=False,
                            solo_utili=False, limite=100, offset=0):
        dove, params = [], []
        if evidenza_id:
            dove.append("evidenza_id=?"); params.append(evidenza_id)
        if categoria:
            dove.append("categoria=?"); params.append(categoria)
        if solo_cancellati:
            dove.append("cancellato=1")
        if solo_utili:
            dove.append("(utilita IS NULL OR utilita != 'scartabile')")
        where_sql = (" WHERE " + " AND ".join(dove)) if dove else ""
        sql_tot = f"SELECT COUNT(*) FROM voci{where_sql}"
        sql = f"SELECT {self._VOCE_COLS} FROM voci{where_sql} ORDER BY rowid"
        q_params = list(params)
        if limite is not None:
            sql += " LIMIT ?"
            q_params.append(int(limite))
            if offset:
                sql += " OFFSET ?"
                q_params.append(int(offset))
        elif offset:
            sql += " LIMIT -1 OFFSET ?"
            q_params.append(int(offset))
        with self._lock:
            totale = int(self._con.execute(sql_tot, params).fetchone()[0])
            rows = self._con.execute(sql, q_params).fetchall()
        return [self._voce_da_riga(r) for r in rows], totale

    def leggi_voce(self, voce_id):
        with self._lock:
            r = self._con.execute(f"SELECT {self._VOCE_COLS} FROM voci WHERE id=?", (voce_id,)).fetchone()
        return self._voce_da_riga(r) if r else None

    def itera_voci(self, solo_file=True, solo_utili=False):
        sql = f"SELECT {self._VOCE_COLS} FROM voci"
        dove = []
        if solo_file:
            dove.append("tipo IN ('file','link')")
        if solo_utili:
            dove.append("(utilita IS NULL OR utilita != 'scartabile')")
        if dove:
            sql += " WHERE " + " AND ".join(dove)
        cur = None
        try:
            with self._lock:
                cur = self._con.execute(sql)
            while True:
                with self._lock:
                    rows = cur.fetchmany(_BLOCCO)
                if not rows:
                    break
                for r in rows:
                    yield self._voce_da_riga(r)
        finally:
            if cur is not None:
                with self._lock:
                    try:
                        cur.close()
                    except sqlite3.Error:
                        pass
