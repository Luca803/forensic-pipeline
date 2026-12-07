'''
Messaggistica desktop — sotto-progetto 1 (chat.db iMessage/SMS Mac).
Task 1: decoder attributedBody (typedstream Apple). I blob _AB_*_B64 sono AUTENTICI,
estratti da un sms.db iOS 15 reale (test_data/05_mobile/testdata.sms.sms.josh_ios15_ffs.zip,
ROWID 15 e 29); il testo atteso è la colonna `text` dello stesso record (ground truth) → il
test NON è circolare. Il caso >128 usa un builder sintetico (nessuna riga lunga nel campione).
'''
import base64
import json
import sqlite3

import pytest

from app.motore.modello import Evidenza, Voce
from app.motore.estrattori import estrattore
from app.motore import _percorsi

_percorsi.aggiungi_src()
import parsing_app  # noqa: E402

# --- blob attributedBody autentici (iOS 15, sms.db reale) ---
_AB_ASCII_B64 = ("BAtzdHJlYW10eXBlZIHoA4QBQISEhBJOU0F0dHJpYnV0ZWRTdHJpbmcAhIQITlNPYmplY3QAhZKE"
                 "hIQITlNTdHJpbmcBlIQBKwppTWVzc2FnZXMhhoQCaUkBCpKEhIQMTlNEaWN0aW9uYXJ5AJSEAWkB"
                 "koSWlh1fX2tJTU1lc3NhZ2VQYXJ0QXR0cmlidXRlTmFtZYaShISECE5TTnVtYmVyAISEB05TVmFs"
                 "dWUAlIQBKoSZmQCGhoY=")
_AB_EMOJI_B64 = ("BAtzdHJlYW10eXBlZIHoA4QBQISEhBJOU0F0dHJpYnV0ZWRTdHJpbmcAhIQITlNPYmplY3QAhZKE"
                 "hIQITlNTdHJpbmcBlIQBKwpUcnVlLiDwn5iAhoQCaUkBCJKEhIQMTlNEaWN0aW9uYXJ5AJSEAWkB"
                 "koSWlh1fX2tJTU1lc3NhZ2VQYXJ0QXR0cmlidXRlTmFtZYaShISECE5TTnVtYmVyAISEB05TVmFs"
                 "dWUAlIQBKoSZmQCGhoY=")


def _mk_ab(testo: str) -> bytes:
    """Costruisce un attributedBody fedele al formato: ...NSString + <len> + UTF-8 (per i confini)."""
    b = testo.encode("utf-8")
    n = len(b)
    if n < 0x80:
        lung = bytes([n])
    elif n <= 0xFFFF:
        lung = b"\x81" + n.to_bytes(2, "little")
    else:
        lung = b"\x82" + n.to_bytes(4, "little")
    return (b"\x04\x0bstreamtyped\x81\xe8\x03\x84\x01@\x84\x84\x84\x12NSAttributedString\x00"
            b"\x84\x84\x08NSObject\x00\x85\x92\x84\x84\x84\x08NSString\x01\x94\x84\x01\x2b"
            + lung + b + b"\x86")


def test_ab_reale_ascii():
    assert parsing_app._decodifica_attributed_body(base64.b64decode(_AB_ASCII_B64)) == "iMessages!"


def test_ab_reale_emoji():
    assert parsing_app._decodifica_attributed_body(base64.b64decode(_AB_EMOJI_B64)) == "True. 😀"


def test_ab_lungo_oltre_128():
    s = "x" * 129                                   # marcatore 0x81 + lunghezza su 2 byte LE
    assert parsing_app._decodifica_attributed_body(_mk_ab(s)) == s


def test_ab_casi_errore():
    assert parsing_app._decodifica_attributed_body(b"") is None
    assert parsing_app._decodifica_attributed_body(None) is None
    assert parsing_app._decodifica_attributed_body(b"nessun marcatore") is None
    assert parsing_app._decodifica_attributed_body(b"...NSString\x2b") is None   # troncato


# ========== Task 2: parser parse_imessage_mac + registro + conferma L2 ==========

def _chatdb(tmp_path):
    """chat.db sintetico (sottoinsieme schema Apple Messages) con i casi del Review Focus."""
    p = str(tmp_path / "chat.db")
    con = sqlite3.connect(p)
    con.executescript("""
      CREATE TABLE handle(ROWID INTEGER PRIMARY KEY, id TEXT);
      CREATE TABLE chat(ROWID INTEGER PRIMARY KEY, chat_identifier TEXT, display_name TEXT, style INTEGER);
      CREATE TABLE message(ROWID INTEGER PRIMARY KEY, date INTEGER, is_from_me INTEGER, handle_id INTEGER,
                           text TEXT, attributedBody BLOB, service TEXT,
                           cache_has_attachments INTEGER DEFAULT 0, associated_message_type INTEGER DEFAULT 0);
      CREATE TABLE chat_message_join(chat_id INTEGER, message_id INTEGER);
      CREATE TABLE attachment(ROWID INTEGER PRIMARY KEY, filename TEXT, mime_type TEXT);
      CREATE TABLE message_attachment_join(message_id INTEGER, attachment_id INTEGER);
    """)
    con.execute("INSERT INTO handle VALUES (1,'+391112223334')")
    con.execute("INSERT INTO chat VALUES (1,'chat123','Famiglia',43)")   # gruppo
    con.execute("INSERT INTO chat VALUES (2,'+391112223334',NULL,45)")   # 1:1
    # ROWID 1: testo normale (col text)
    con.execute("INSERT INTO message(ROWID,date,is_from_me,handle_id,text,service) VALUES (1,700000000000000000,0,1,'con text','iMessage')")
    # ROWID 2: solo attributedBody (text NULL) -> caso dominante macOS moderno
    con.execute("INSERT INTO message(ROWID,date,is_from_me,handle_id,attributedBody,service) VALUES (2,700000000000000001,1,1,?,'iMessage')", (_mk_ab('solo ab'),))
    # ROWID 3: text E attributedBody -> vince text
    con.execute("INSERT INTO message(ROWID,date,is_from_me,handle_id,text,attributedBody,service) VALUES (3,700000000000000002,0,1,'vince text',?,'SMS')", (_mk_ab('NON questo'),))
    # ROWID 4: tapback (deve essere escluso)
    con.execute("INSERT INTO message(ROWID,date,is_from_me,handle_id,text,associated_message_type) VALUES (4,700000000000000003,0,1,'reazione',2000)")
    # ROWID 5: messaggio con allegato, didascalia vuota
    con.execute("INSERT INTO message(ROWID,date,is_from_me,handle_id,service,cache_has_attachments) VALUES (5,700000000000000004,1,1,'iMessage',1)")
    con.execute("INSERT INTO attachment VALUES (1,'~/Library/Messages/Attachments/ab/foto.jpg','image/jpeg')")
    con.execute("INSERT INTO message_attachment_join VALUES (5,1)")
    for mid, cid in [(1, 1), (2, 1), (3, 2), (5, 1)]:   # msg 1,2,5 -> gruppo Famiglia; msg 3 -> 1:1
        con.execute("INSERT INTO chat_message_join VALUES (?,?)", (cid, mid))
    con.commit()
    return con, p


def test_parse_imessage_mac(tmp_path):
    con, _ = _chatdb(tmp_path)
    recs = parsing_app.parse_imessage_mac(con)
    testi = [r.get("testo") for r in recs]
    assert "con text" in testi and "solo ab" in testi and "vince text" in testi
    assert "NON questo" not in testi and "reazione" not in testi   # entrambi: vince text; tapback escluso
    gruppo = next(r for r in recs if r["testo"] == "con text")
    assert gruppo["conversazione"] == "Famiglia" and gruppo["gruppo"] is True
    media = [r for r in recs if r.get("media")]
    assert len(media) == 1 and media[0]["media_tipo"] == "immagine"
    assert all(r["artefatto"] == "messaggio" for r in recs)


def test_chatdb_nel_registro():
    assert parsing_app._e_noto("chat.db") and parsing_app.PARSER_DB["chat.db"] is parsing_app.parse_imessage_mac


def test_parse_imessage_mac_schema_estraneo(tmp_path):
    con = sqlite3.connect(str(tmp_path / "chat.db"))   # altra app: niente tabella message
    con.execute("CREATE TABLE altro(x TEXT)"); con.commit()
    with pytest.raises(sqlite3.Error):
        parsing_app.parse_imessage_mac(con)            # analizza() lo isola (try/except per-DB)


def test_chatdb_l2_recupera_messaggio_eliminato(tmp_path):
    """L2 (riuso): la macchina generica `cancellati` carva una riga `message` eliminata da un chat.db."""
    db = tmp_path / "chat.db"
    con = sqlite3.connect(db)
    con.execute("PRAGMA secure_delete=OFF")
    con.execute("CREATE TABLE message(ROWID INTEGER PRIMARY KEY, text TEXT)")
    con.executemany("INSERT INTO message(text) VALUES (?)",
                    [(f"messaggio eliminato numero {i} con testo lungo da riempire la pagina",) for i in range(1000)])
    con.commit()
    con.execute("DELETE FROM message WHERE ROWID < 950")   # libera pagine intere
    con.commit()
    con.close()
    ev = Evidenza(id="E1", percorso=str(tmp_path), formato="?", adattatore="?")
    voce = Voce(id="E1:chat.db", evidenza_id="E1", percorso=str(db), tipo="file",
                sorgente={"tipo": "file", "path": str(db)})
    recs = list(estrattore("cancellati").estrai([voce], {}, ev))
    testo = " ".join(json.dumps(r.dati, ensure_ascii=False) for r in recs)
    assert "messaggio eliminato numero" in testo   # almeno una riga message eliminata recuperata


# ========== Task 3: upgrade parse_sms_ios col decoder condiviso ==========

def test_sms_ios_recupera_attributedbody(tmp_path):
    con = sqlite3.connect(str(tmp_path / "sms.db"))
    con.executescript("""
      CREATE TABLE handle(ROWID INTEGER PRIMARY KEY, id TEXT);
      CREATE TABLE message(ROWID INTEGER PRIMARY KEY, date INTEGER, is_from_me INTEGER,
                           handle_id INTEGER, text TEXT, attributedBody BLOB);
    """)
    con.execute("INSERT INTO handle VALUES (1,'+39333')")
    con.execute("INSERT INTO message(ROWID,date,is_from_me,handle_id,text) VALUES (1,700000000000000000,0,1,'con text')")
    con.execute("INSERT INTO message(ROWID,date,is_from_me,handle_id,attributedBody) VALUES (2,700000000000000001,1,1,?)", (_mk_ab('solo ab ios'),))
    con.commit()
    testi = [r["testo"] for r in parsing_app.parse_sms_ios(con)]
    assert "con text" in testi and "solo ab ios" in testi


# ========== Review finale: partizionamento allegati (Important 1) ==========

def test_imessage_partizionamento_su_allegato_reale(tmp_path):
    """q1/q2 devono partizionare sull'ESISTENZA di un allegato valido, non sul flag
    cache_has_attachments: nessun testo perso (allegato non scaricato) né messaggio duplicato."""
    con = sqlite3.connect(str(tmp_path / "chat.db"))
    con.executescript("""
      CREATE TABLE handle(ROWID INTEGER PRIMARY KEY, id TEXT);
      CREATE TABLE chat(ROWID INTEGER PRIMARY KEY, chat_identifier TEXT, display_name TEXT, style INTEGER);
      CREATE TABLE message(ROWID INTEGER PRIMARY KEY, date INTEGER, is_from_me INTEGER, handle_id INTEGER,
                           text TEXT, attributedBody BLOB, service TEXT,
                           cache_has_attachments INTEGER DEFAULT 0, associated_message_type INTEGER DEFAULT 0);
      CREATE TABLE chat_message_join(chat_id INTEGER, message_id INTEGER);
      CREATE TABLE attachment(ROWID INTEGER PRIMARY KEY, filename TEXT, mime_type TEXT);
      CREATE TABLE message_attachment_join(message_id INTEGER, attachment_id INTEGER);
    """)
    con.execute("INSERT INTO handle VALUES (1,'+39')")
    # msg A: flag=1 ma allegato NON scaricato (filename NULL) -> il testo NON deve sparire
    con.execute("INSERT INTO message(ROWID,date,is_from_me,handle_id,text,cache_has_attachments) VALUES (1,700000000000000000,0,1,'testo orfano',1)")
    con.execute("INSERT INTO attachment VALUES (1,NULL,'image/jpeg')")
    con.execute("INSERT INTO message_attachment_join VALUES (1,1)")
    # msg B: flag=0 ma allegato VALIDO -> deve comparire UNA sola volta (record media)
    con.execute("INSERT INTO message(ROWID,date,is_from_me,handle_id,text,cache_has_attachments) VALUES (2,700000000000000001,0,1,'con foto',0)")
    con.execute("INSERT INTO attachment VALUES (2,'~/Library/Messages/Attachments/x/foto.jpg','image/jpeg')")
    con.execute("INSERT INTO message_attachment_join VALUES (2,2)")
    con.commit()
    recs = parsing_app.parse_imessage_mac(con)
    testi = [r.get("testo") for r in recs]
    assert "testo orfano" in testi                                   # non perso (allegato non scaricato)
    assert sum(1 for r in recs if r.get("testo") == "con foto") == 1  # non duplicato
    assert any(r.get("media") for r in recs if r.get("testo") == "con foto")  # esce come record media
