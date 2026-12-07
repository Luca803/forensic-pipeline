"""
F9b - Parser Note iOS (NoteStore.sqlite). Le note non venivano estratte (nessun parser in PARSER_DB).
Il corpo e' in ZICNOTEDATA.ZDATA = gzip(protobuf), col testo a document.note.note_text = campo 2->3->2;
il titolo/date/flag-protezione stanno in ZICCLOUDSYNCINGOBJECT (join ZICNOTEDATA.ZNOTE = Z_PK).
Le note protette da password hanno ZDATA cifrato -> testo illeggibile, ma vanno comunque censite.

Builder sintetico con lo schema reale (sottoinsieme); struttura protobuf e colonne-data (ZCREATIONDATE3,
ZMODIFICATIONDATE1) validate una-tantum sul campione reale (FFS iOS 16 Hickman, NoteStore con 14 note).
"""
import gzip
import os
import sqlite3

from app.motore import _percorsi

_percorsi.aggiungi_src()
import parsing_app  # noqa: E402


# --- encoder protobuf minimale per costruire un corpo-nota realistico -------------------------
def _varint(n):
    out = b""
    while True:
        b = n & 0x7F
        n >>= 7
        out += bytes([b | (0x80 if n else 0)])
        if not n:
            return out


def _campo_len(num, payload):               # length-delimited (wire type 2)
    return _varint((num << 3) | 2) + _varint(len(payload)) + payload


def _corpo_nota(testo):
    """gzip( top{2: document{3: note{2: testo}}} ) come nel NoteStore reale."""
    note = _campo_len(2, testo.encode("utf-8"))   # note.note_text
    doc = _campo_len(3, note)                      # document.note
    top = _campo_len(2, doc)                       # top.document
    return gzip.compress(top)


def _db(path, note):
    """note = lista di (z_pk, titolo, zdata, protetta, creata, modif)."""
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE ZICCLOUDSYNCINGOBJECT (Z_PK INTEGER PRIMARY KEY, ZTITLE1 TEXT, "
                "ZSNIPPET TEXT, ZCREATIONDATE3 REAL, ZMODIFICATIONDATE1 REAL, ZISPASSWORDPROTECTED INTEGER)")
    con.execute("CREATE TABLE ZICNOTEDATA (Z_PK INTEGER PRIMARY KEY, ZNOTE INTEGER, ZDATA BLOB)")
    for i, (zpk, titolo, zdata, prot, creata, modif) in enumerate(note, start=1):
        con.execute("INSERT INTO ZICCLOUDSYNCINGOBJECT VALUES (?,?,?,?,?,?)",
                    (zpk, titolo, None, creata, modif, prot))
        con.execute("INSERT INTO ZICNOTEDATA VALUES (?,?,?)", (i, zpk, zdata))
    con.commit(); con.close()
    return str(path)


def test_nota_leggibile_estrae_testo(tmp_path):
    p = _db(tmp_path / "NoteStore.sqlite",
            [(14, "iOS 14 Note", _corpo_nota("iOS 14 Note\n\nContenuto della nota."), 0,
              725000000.0, 725000500.0)])
    r = parsing_app.parse_note_ios(sqlite3.connect(p))[0]
    assert r["artefatto"] == "nota"
    assert r["titolo"] == "iOS 14 Note"
    assert r["testo"] == "iOS 14 Note\n\nContenuto della nota."
    assert r["protetta"] is False
    assert r["data"] == parsing_app.coredata_to_iso(725000000.0)
    assert r["modificata"] == parsing_app.coredata_to_iso(725000500.0)


def test_nota_protetta_niente_testo_ma_censita(tmp_path):
    # ZISPASSWORDPROTECTED=1: ZDATA e' cifrato (non gzip) -> testo None, ma la nota va comunque elencata
    p = _db(tmp_path / "NoteStore.sqlite",
            [(8, None, os.urandom(128), 1, 725000000.0, 725000000.0)])
    r = parsing_app.parse_note_ios(sqlite3.connect(p))[0]
    assert r["artefatto"] == "nota"
    assert r["protetta"] is True
    assert r["testo"] is None


def test_zdata_non_valido_nessun_crash(tmp_path):
    # nota non protetta ma ZDATA corrotto/non-gzip: niente eccezione, testo None, record presente
    p = _db(tmp_path / "NoteStore.sqlite", [(9, "Rotta", b"\x00\x01\x02 non gzip", 0, 1.0, 1.0)])
    recs = parsing_app.parse_note_ios(sqlite3.connect(p))
    assert len(recs) == 1 and recs[0]["testo"] is None


def test_detection_e_routing(tmp_path):
    p = _db(tmp_path / "NoteStore.sqlite",
            [(14, "Promemoria", _corpo_nota("comprare il latte"), 0, 725000000.0, 725000000.0)])
    assert parsing_app._e_noto(p)                       # riconosciuto per basename
    voce = {"percorso": p, "sorgente": {"tipo": "file", "path": p}}
    recs = parsing_app.analizza([voce], {})
    assert any(x["artefatto"] == "nota" and x["testo"] == "comprare il latte" for x in recs)


def test_db_senza_tabelle_nessun_crash(tmp_path):
    p = tmp_path / "NoteStore.sqlite"
    con = sqlite3.connect(p); con.execute("CREATE TABLE X (a)"); con.commit(); con.close()
    assert parsing_app.parse_note_ios(sqlite3.connect(str(p))) == []
