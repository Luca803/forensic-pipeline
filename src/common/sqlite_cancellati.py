#!/usr/bin/env python3
'''
Recupero di record CANCELLATI da un database SQLite, leggendo il formato di file
a livello di pagina/cella (non tramite il motore SQL, che vede solo i record "vivi").

Quando una riga viene cancellata, SQLite (con `secure_delete` OFF, il default) NON
azzera i byte: il contenuto resta finche' la pagina/lo spazio non viene riusato. Si
recupera da tre posti:
  - pagine della FREELIST: pagine liberate per intero, spesso con le celle ancora integre;
  - FREEBLOCK: buchi lasciati da celle cancellate dentro pagine ancora in uso;
  - spazio NON ALLOCATO: il gap tra l'array dei puntatori di cella e l'area dei contenuti.

Il contenuto si decodifica col formato "record" di SQLite (header dei serial type + valori).
Per tenere alta la precisione, un record recuperato viene tenuto solo se (a) combacia con il
numero di colonne di una tabella reale del DB e (b) contiene almeno un testo leggibile.

Solo stdlib. Uso come CLI di prova:  python3 -I sqlite_cancellati.py <file.sqlite>
'''
import os
import sys
import time
import struct
import sqlite3

_COMMON_DIR = os.path.dirname(os.path.abspath(__file__))
if _COMMON_DIR not in sys.path:
    sys.path.insert(0, _COMMON_DIR)
from forense_io import open_sqlite_readonly, safe_tempdir, log_forense

_log = log_forense("sqlite_cancellati")
_PAGE_SIZES_VALIDI = {512, 1024, 2048, 4096, 8192, 16384, 32768, 65536}


class _Budget:
    """F2: tetto per-DB al carving dei cancellati. Un DB di telemetria ad alto churn puo' tenere
    occupato il carving (seriale, byte per byte) per minuti: questo lo ABORTISCE al raggiungimento
    di un limite di record recuperati, byte di regione libera scansionati o secondi, senza fermare
    il resto del job. Nessun limite => disattivato (comportamento storico)."""

    def __init__(self, max_record=None, max_byte=None, timeout_s=None):
        self.max_record = max_record
        self.max_byte = max_byte
        self.scadenza = (time.monotonic() + timeout_s) if timeout_s is not None else None
        self.n_record = 0
        self.byte = 0
        self.troncato = False

    def esaurito(self):
        if self.troncato:
            return True
        if self.max_record is not None and self.n_record >= self.max_record:
            self.troncato = True
        elif self.max_byte is not None and self.byte >= self.max_byte:
            self.troncato = True
        elif self.scadenza is not None and time.monotonic() >= self.scadenza:
            self.troncato = True
        return self.troncato


# ---------- primitive del formato ----------
def _varint(buf, off):
    """Legge un varint SQLite (big-endian, max 9 byte). Ritorna (valore, nuovo_offset)."""
    val = 0
    for i in range(9):
        if off + i >= len(buf):
            raise ValueError("varint oltre il buffer")
        b = buf[off + i]
        if i == 8:                       # il 9o byte usa tutti gli 8 bit
            val = (val << 8) | b
            return val, off + 9
        val = (val << 7) | (b & 0x7F)
        if not (b & 0x80):
            return val, off + i + 1
    return val, off + 9


def _valore(buf, off, serial):
    """Decodifica un valore dato il suo serial type. Ritorna (valore, nuovo_offset)."""
    if serial == 0:
        return None, off
    if serial == 1:
        return struct.unpack(">b", buf[off:off + 1])[0], off + 1
    if serial == 2:
        return struct.unpack(">h", buf[off:off + 2])[0], off + 2
    if serial == 3:
        v = int.from_bytes(buf[off:off + 3], "big", signed=True)
        return v, off + 3
    if serial == 4:
        return struct.unpack(">i", buf[off:off + 4])[0], off + 4
    if serial == 5:
        v = int.from_bytes(buf[off:off + 6], "big", signed=True)
        return v, off + 6
    if serial == 6:
        return struct.unpack(">q", buf[off:off + 8])[0], off + 8
    if serial == 7:
        return struct.unpack(">d", buf[off:off + 8])[0], off + 8
    if serial == 8:
        return 0, off
    if serial == 9:
        return 1, off
    if serial >= 12:
        n = (serial - 12) // 2
        raw = buf[off:off + n]
        if serial % 2 == 0:                       # BLOB
            return raw, off + n
        try:                                       # TEXT (UTF-8)
            return raw.decode("utf-8"), off + n
        except UnicodeDecodeError:
            return raw.decode("utf-8", "replace"), off + n
    raise ValueError(f"serial type non valido: {serial}")


def _leggi_record(buf, off, limite):
    """Prova a decodificare un record SQLite a partire da `off`. Ritorna (valori, fine) o None."""
    try:
        hlen, p = _varint(buf, off)
    except ValueError:
        return None
    header_fine = off + hlen
    if hlen < 2 or header_fine > limite or header_fine > len(buf):
        return None
    serials = []
    while p < header_fine:
        try:
            s, p = _varint(buf, p)
        except ValueError:
            return None
        if s in (10, 11):                 # serial type riservati -> non e' un record valido
            return None
        serials.append(s)
    if p != header_fine or not serials:
        return None
    valori, q = [], header_fine
    for s in serials:
        try:
            v, q = _valore(buf, q, s)
        except Exception:
            return None
        if q > limite or q > len(buf):
            return None
        valori.append(v)
    return valori, q


_CREATE = ("CREATE TABLE", "CREATE INDEX", "CREATE TRIGGER", "CREATE VIEW",
           "CREATE UNIQUE")


def _record_pulito(valori):
    """Tiene un record solo se "pulito": niente stringhe piene di \\x00 (mis-parse su spazio
    azzerato), niente righe di schema (sqlite_master), e almeno un testo stampabile reale."""
    ha_testo = False
    for v in valori:
        if isinstance(v, str):
            if len(v) > 20000:                     # campo troppo lungo per una cella carvata
                return False
            if v.count("\x00") > len(v) * 0.3:      # per lo piu' byte azzerati -> non e' testo vero
                return False
            if any(v.startswith(p) for p in _CREATE):   # definizione di schema, non dato utente
                return False
            if v.count("�") > len(v) * 0.1:    # UTF-8 non valido -> era un BLOB, non testo
                continue
            s = v.strip("\x00").strip()
            if len(s) >= 3 and sum(c.isprintable() for c in s) >= len(s) * 0.9:
                ha_testo = True
        elif isinstance(v, (bytes, bytearray)) and len(v) > 100000:
            return False
    return ha_testo


def _buon_testo(v):
    """True se `v` e' una stringa di testo stampabile reale (>= 3 char, quasi tutto stampabile)."""
    if not isinstance(v, str):
        return False
    s = v.strip("\x00").strip()
    return len(s) >= 3 and sum(c.isprintable() for c in s) >= len(s) * 0.9


def _testo_sostanziale(valori):
    """F2: True se i valori portano testo "vero" abbastanza da TENERE un record NON attribuito a
    schema (almeno due campi testuali buoni, oppure un campo >= 8 char). Taglia i falsi positivi del
    byte-slide: una singola stringa corta casuale, tipica spazzatura dei record senza tabella."""
    buoni = [v.strip("\x00").strip() for v in valori if _buon_testo(v)]
    return len(buoni) >= 2 or any(len(s) >= 8 for s in buoni)


def _confidenza(valori, tabella, candidati):
    """F2: confidenza [0,1] di un record carvato. Pesa l'attribuzione di schema (tabella unica >
    candidati multipli > nessuna) e la qualita' del testo (frazione di campi con testo stampabile)."""
    base = 0.6 if tabella else (0.4 if candidati else 0.2)
    buoni = sum(1 for v in valori if _buon_testo(v))
    return round(min(1.0, base + 0.4 * (buoni / max(1, len(valori)))), 2)


# ---------- scansione delle pagine ----------
def _schema_colonne(percorso):
    """Dal DB vivo: {nome_tabella: numero_colonne}, per attribuire i record recuperati."""
    out = {}
    con = None
    try:
        con = open_sqlite_readonly(percorso)
        for (t,) in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall():
            try:
                out[t] = len(con.execute("SELECT name FROM pragma_table_info(?)", (t,)).fetchall())
            except sqlite3.Error as e:
                _log.debug("pragma_table_info fallito su %r: %s", t, e)
    except (OSError, sqlite3.Error) as e:
        _log.warning("lettura schema fallita per %r: %s", percorso, e)
    finally:
        if con is not None:
            con.close()
    return out


def _schema_colonne_nomi(percorso):
    """Dal DB vivo: {nome_tabella: [nomi_colonne]} (sola lettura), per dare un NOME ai valori recuperati."""
    out = {}
    con = None
    try:
        con = open_sqlite_readonly(percorso)
        for (t,) in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall():
            try:
                cols = [r[0] for r in con.execute("SELECT name FROM pragma_table_info(?)", (t,)).fetchall()]
                if cols:
                    out[t] = cols
            except sqlite3.Error as e:
                _log.debug("pragma_table_info fallito su %r: %s", t, e)
    except (OSError, sqlite3.Error) as e:
        _log.warning("lettura schema nomi fallita per %r: %s", percorso, e)
    finally:
        if con is not None:
            con.close()
    return out


def schema_da_bytes(dati):
    """{tabella: [nomi_colonne]} leggendo lo schema col motore SQLite. Il carving dei cancellati
    lavora sui byte grezzi, ma per ATTRIBUIRE la tabella e dare un nome ai valori serve lo schema:
    i byte vengono scritti in un file temporaneo isolato (0700) e aperti in sola lettura."""
    if not dati or dati[:16] != b"SQLite format 3\x00":
        return {}
    with safe_tempdir(prefix="sq_schema_") as tmpdir:
        percorso = os.path.join(tmpdir, "schema.sqlite")
        with open(percorso, "wb") as f:
            f.write(dati)
        return _schema_colonne_nomi(percorso)


def _pagine_freelist(dati, page_size):
    """Insieme dei numeri di pagina (1-based) sulla freelist (trunk + leaf)."""
    libere = set()
    trunk = int.from_bytes(dati[32:36], "big")
    visti = set()
    while trunk and trunk not in visti and (trunk - 1) * page_size + 8 <= len(dati):
        visti.add(trunk)
        libere.add(trunk)
        base = (trunk - 1) * page_size
        prossimo = int.from_bytes(dati[base:base + 4], "big")
        n = int.from_bytes(dati[base + 4:base + 8], "big")
        disp = min(page_size, len(dati) - base)
        for i in range(min(n, max(0, (disp - 8) // 4))):
            pg = int.from_bytes(dati[base + 8 + i * 4:base + 12 + i * 4], "big")
            if pg:
                libere.add(pg)
        trunk = prossimo
    return libere


def _carve(regione, limite_locale, schema, esclusi_ncol, budget=None):
    """Scorre una regione libera e ne estrae i record plausibili (scivolando byte per byte).
    `budget` (opzionale): abortisce in anticipo i DB patologici (vedi `_Budget`)."""
    trovati, off = [], 0
    L = len(regione)
    if budget is not None:
        budget.byte += L
    while off < L:
        if budget is not None and (off & 0xFFFF) == 0 and budget.esaurito():
            break
        r = _leggi_record(regione, off, min(limite_locale, L))
        if r and len(r[0]) not in esclusi_ncol and _record_pulito(r[0]):
            valori, fine = r
            tabelle = [t for t, n in schema.items() if n == len(valori)] if schema else []
            tabella = tabelle[0] if len(tabelle) == 1 else None
            candidati = tabelle if len(tabelle) > 1 else None
            # F2: tieni solo i record ATTRIBUITI a una tabella, o con testo sostanziale; gli altri
            # (nessuna tabella + testo debole) sono i falsi positivi del byte-slide -> scartati.
            if tabella or candidati or _testo_sostanziale(valori):
                trovati.append({"tabella": tabella, "candidati": candidati,
                                "n_colonne": len(valori), "valori": valori,
                                "confidenza": _confidenza(valori, tabella, candidati)})
                if budget is not None:
                    budget.n_record += 1
            off = fine
            if budget is not None and budget.esaurito():
                break
        else:
            off += 1
    return trovati


def record_cancellati(dati, schema=None, max_record=None, max_byte=None, timeout_s=None):
    """Punto d'ingresso: dai byte di un file SQLite, ritorna i record recuperati da
    freelist, freeblock e spazio non allocato. `schema` = {tabella: n_colonne} (opzionale).
    F2 (budget per-DB, opzionale, disattivo di default): `max_record`/`max_byte`/`timeout_s`
    abortiscono i DB patologici ad alto churn senza fermare il job."""
    if not dati or len(dati) < 100 or dati[:16] != b"SQLite format 3\x00":
        return []
    budget = (_Budget(max_record, max_byte, timeout_s)
              if (max_record is not None or max_byte is not None or timeout_s is not None) else None)
    page_size = int.from_bytes(dati[16:18], "big")
    if page_size == 1:
        page_size = 65536
    if page_size not in _PAGE_SIZES_VALIDI:
        _log.warning("page_size SQLite non valido: %r", page_size)
        return []
    reserved = dati[20]
    usable = page_size - reserved
    if usable <= 0:
        _log.warning("spazio utilizzabile SQLite non valido: page_size=%d reserved=%d", page_size, reserved)
        return []
    n_pagine = len(dati) // page_size
    schema = schema or {}
    # le tabelle con 1 sola colonna generano troppi falsi positivi: le escludiamo dai match "certi"
    esclusi = {0, 1}
    libere = _pagine_freelist(dati, page_size)
    out = []

    for i in range(1, n_pagine + 1):
        if budget is not None and budget.esaurito():   # F2: budget per-DB esaurito -> stop
            break
        base = (i - 1) * page_size
        page = dati[base:base + page_size]
        hdr = 100 if i == 1 else 0
        if len(page) < hdr + 8:
            continue

        if i in libere:                       # pagina libera per intero: carve su tutto il corpo
            for rec in _carve(page[hdr:usable], usable, schema, esclusi, budget):
                rec["fonte"] = "freelist"
                out.append(rec)
            continue

        if page[hdr] != 0x0D:                 # solo foglie di tabella (dove stanno le righe)
            continue
        first_fb = int.from_bytes(page[hdr + 1:hdr + 3], "big")
        n_cells = int.from_bytes(page[hdr + 3:hdr + 5], "big")
        content_start = int.from_bytes(page[hdr + 5:hdr + 7], "big") or 65536
        ptr_fine = hdr + 8 + 2 * n_cells

        # 1) spazio non allocato (gap tra array dei puntatori e inizio contenuti)
        c_end = min(content_start, usable, len(page))
        if c_end > ptr_fine:
            for rec in _carve(page[ptr_fine:c_end], usable, schema, esclusi, budget):
                rec["fonte"] = "non_allocato"
                out.append(rec)

        # 2) catena dei freeblock (buchi da celle cancellate)
        fb, visti = first_fb, set()
        while fb and fb not in visti and fb + 4 <= min(usable, len(page)):
            visti.add(fb)
            prossimo = int.from_bytes(page[fb:fb + 2], "big")
            size = int.from_bytes(page[fb + 2:fb + 4], "big")
            if size < 4 or fb + size > min(page_size, len(page)):
                break
            # i primi 4 byte sono il descrittore del freeblock: il record recuperabile sta dopo
            for rec in _carve(page[fb + 4:fb + size], usable, schema, esclusi, budget):
                rec["fonte"] = "freeblock"
                out.append(rec)
            fb = prossimo
    if budget is not None and budget.troncato:
        _log.warning("carving cancellati troncato dal budget per-DB: %d record, ~%d byte scansionati",
                     len(out), budget.byte)
    return out


# ---------- CLI di prova ----------
def main():
    if len(sys.argv) != 2:
        print("uso: python3 -I sqlite_cancellati.py <file.sqlite>")
        return
    percorso = sys.argv[1]
    with open(percorso, "rb") as f:
        dati = f.read()
    schema = _schema_colonne(percorso)
    rec = record_cancellati(dati, schema)
    print(f"File: {percorso}  ({len(dati)} byte)")
    print(f"Record cancellati recuperati: {len(rec)}")
    per_fonte, per_tab = {}, {}
    for r in rec:
        per_fonte[r["fonte"]] = per_fonte.get(r["fonte"], 0) + 1
        k = r["tabella"] or "(non attribuito)"
        per_tab[k] = per_tab.get(k, 0) + 1
    print("  per fonte:", per_fonte)
    print("  per tabella:", per_tab)
    print("  esempi (solo campi testo):")
    for r in rec[:12]:
        testi = [v for v in r["valori"] if isinstance(v, str) and v.strip()]
        print(f"    [{r['fonte']}] {r['tabella'] or r['candidati'] or '?'}: {testi[:4]}")


if __name__ == "__main__":
    main()
