#!/usr/bin/env python3
'''
Asse C (mobile) - Parsing dei DATABASE DELLE APP da un'evidenza mobile: chat, SMS, chiamate.

È il corrispettivo mobile dell'asse C desktop (Event Log/Registro/...): lì gli artefatti sono
file di sistema di Windows, qui sono i database SQLite delle app. Legge i byte del database con
lo STESSO contratto `leggi_byte`, quindi funziona su QUALUNQUE evidenza mobile che sappiamo
aprire (estratti FFS zip/tar, UFDR, backup iOS cifrato, backup Android .ab).

Gestisce i DATABASE SQLite delle app e anche alcuni FILE DI CONFIGURAZIONE di sistema (XML/conf),
sempre leggendo i byte con lo stesso contratto `leggi_byte`.

Database gestiti (per nome):
  iOS      sms.db, ChatStorage.sqlite (WhatsApp), AddressBook.sqlitedb, CallHistory.storedata,
           Photos.sqlite, Accounts3.sqlite, Calendar.sqlitedb, Bookmarks.db, DataUsage.sqlite,
           Cache.sqlite / Local.sqlite (routined: posizioni e localita' significative, solo FFS),
           knowledgeC.db (uso delle app: sessioni con durata, solo FFS),
           healthdb_secure.sqlite (Salute: allenamenti + rotte GPS, solo FFS)
  Android  mmssms.db (SMS), msgstore.db (WhatsApp), contacts2.db (rubrica), calllog.db (chiamate),
           History (Chrome/Chromium: cronologia + download), accounts_de.db (account),
           Login Data (credenziali), Web Data (autofill),
           app_usage (Digital Wellbeing: sessioni d'uso app + accensioni/spegnimenti, solo FFS),
           cache4.db (Telegram: testo messaggi dal BLOB TLObject, solo FFS)
File di config gestiti (non-SQLite):
  Android  WifiConfigStore.xml (reti Wi-Fi + password), bt_config.conf (dispositivi Bluetooth)

Note: si parsa il DB "principale" e i record non consolidati del `-wal` affiancato (agganciato
in automatico). Con --cancellati si recuperano anche i record ELIMINATI (freelist/freeblock,
via common/sqlite_cancellati). Output derivato (lead), data in UTC. Solo stdlib + il contratto.

Uso:
    # da un estratto FFS/UFDR (zip/tar): scansiona l'archivio e trova i DB noti
    poetry run python3 parsing_app.py --tipo archivio --archivio <zip/tar>
    # con recupero dei record cancellati:
    poetry run python3 parsing_app.py --tipo archivio --archivio <zip/tar> --cancellati
    # da un backup iOS cifrato o .ab: serve l'inventario (che ha la 'sorgente' di ogni file)
    poetry run python3 parsing_app.py --inventario <jsonl> --tipo ios_cifrato --archivio <dir> --password <pw>
'''
import os
import sys
import re
import json
import shutil
import argparse
import tempfile
import sqlite3
import struct
import gzip
import zlib
import datetime
import configparser
import plistlib
import xml.etree.ElementTree as ET

_sys_dir = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_sys_dir, "..", "common"))
from contesti import apri_contesto
from forense_io import log_forense
from sorgente_byte import leggi_byte
from sqlite_cancellati import record_cancellati
import tempi

_log = log_forense("parsing_app")

CURRENT_DIR = _sys_dir
OUTPUT_DIR = os.path.join(CURRENT_DIR, "output")

EPOCH_2001 = 978307200          # secondi tra il 1970 e il 2001-01-01 (Apple/Core Data)


# ---------- conversioni di data ----------
def iso_unix(sec):
    return tempi.da_unix(sec)


def mac_to_iso(v):
    """iOS sms.db: Mac absolute time, in NANOSECONDI (iOS 11+) o secondi, dal 2001."""
    return tempi.da_mac_absolute(v) if v else None


def coredata_to_iso(v):
    """WhatsApp iOS ZMESSAGEDATE: secondi (Core Data) dal 2001."""
    return tempi.da_coredata(v) if v else None


def ms_to_iso(v):
    """Android: millisecondi dal 1970."""
    return tempi.da_unix_ms(v) if v else None


def webkit_to_iso(v):
    """Chrome/WebKit (e molti browser Chromium): MICROSECONDI dal 1601-01-01 UTC."""
    return tempi.da_webkit(v) if v else None


def filetime_to_iso(v):
    """Windows FILETIME: unita' di 100 ns dal 1601-01-01 UTC (es. wpndatabase ArrivalTime)."""
    return tempi.da_filetime(v) if v else None


def parse_wpndatabase(con):
    """Notifiche di Windows (WNS / Action Center), da `wpndatabase.db`.

    Join Notification + NotificationHandler: l'app di origine e` `PrimaryId` (AUMID); dal `Payload`
    toast XML (quando `PayloadType='xml'`) estrae i `<text>` -> titolo = primo, corpo = i successivi
    (convenzione ToastGeneric; parsa tutti i `<text>`, non assume posizioni oltre "primo = titolo");
    `launch` = deep-link del toast. Emette un record per notifica anche senza testo (tile/badge).
    Robusto a payload non-XML o malformati (nessun crash).
    """
    q = ('SELECT n."Order", n."Type", n."Payload", n."PayloadType", n."ArrivalTime", nh."PrimaryId" '
         'FROM Notification n '
         'LEFT JOIN NotificationHandler nh ON n."HandlerId" = nh."RecordId" '
         'ORDER BY n."ArrivalTime"')
    out = []
    for _ordine, tipo, payload, ptype, arrival, primary in con.execute(q):
        titolo = testo = launch = None
        if payload and (ptype or "").lower() == "xml":
            try:
                xml = (payload.decode("utf-8", "replace")
                       if isinstance(payload, (bytes, bytearray)) else str(payload))
                root = ET.fromstring(xml)
                testi = [t for t in ((e.text or "").strip() for e in root.iter("text")) if t]
                if testi:
                    titolo = testi[0]
                    testo = "\n".join(testi[1:]) or None
                launch = root.get("launch")
            except Exception:
                pass
        out.append({"artefatto": "notifica", "app": primary, "titolo": titolo, "testo": testo,
                    "data": filetime_to_iso(arrival), "tipo": tipo, "launch": launch})
    return out


def parse_macos_notifiche(con):
    """Notifiche di macOS (Notification Center, schema moderno `db2/db`). `app` = `app.identifier`;
    da `record.data` (binary plist) estrae `titl`/`subt`/`body` del dizionario `req`; data =
    `delivered_date` (CFAbsoluteTime, dal 2001). Robusto a plist malformati (record emesso comunque).
    """
    q = ("SELECT (SELECT identifier FROM app WHERE app.app_id = record.app_id) AS app, "
         "record.data, record.delivered_date, record.presented FROM record")
    out = []
    for app, data, delivered, presented in con.execute(q):
        titolo = sottotitolo = testo = None
        if data:
            try:
                d = plistlib.loads(bytes(data))
                req = d.get("req") if isinstance(d.get("req"), dict) else d
                titolo, sottotitolo, testo = req.get("titl"), req.get("subt"), req.get("body")
            except Exception:
                pass
        out.append({"artefatto": "notifica", "app": app, "titolo": titolo, "sottotitolo": sottotitolo,
                    "testo": testo, "data": coredata_to_iso(delivered), "presentata": bool(presented)})
    return out


PARSER_PERCORSO = {                                 # match per SUFFISSO di percorso (basename generico)
    "com.apple.notificationcenter/db2/db": parse_macos_notifiche,   # Notification Center macOS
    "group.com.apple.usernoted/db2/db": parse_macos_notifiche,      # macOS Sequoia (Group Containers)
}


def _parser_percorso(percorso):
    """Parser SQLite riconosciuto per SUFFISSO di percorso, quando il basename e' troppo generico
    (es. il file `db` del Notification Center macOS). None se nessun suffisso combacia."""
    p = (percorso or "").replace("\\", "/").lower()
    for suf, parser in PARSER_PERCORSO.items():
        if p.endswith(suf):
            return parser
    return None


def _str_archivio(v):
    """Stringa utile da un valore risolto di keyed-archive (scarta il sentinella '$null')."""
    return v if isinstance(v, str) and v != "$null" else None


def _nsdate_to_iso(v):
    """NSDate in un keyed-archive: un float (secondi dal 2001) o un dict con chiave 'NS.time'."""
    if isinstance(v, dict):
        v = v.get("NS.time")
    return coredata_to_iso(v) if isinstance(v, (int, float)) else None


def parse_delivered_notifications(blob, percorso=""):
    """Notifiche iOS consegnate (`UserNotifications/<bundle>/DeliveredNotifications.plist`).

    Il plist e' un NSKeyedArchiver: scorre i `$objects`, trova i dict-notifica (chiave
    `AppNotificationMessage`) e risolve le UID verso le stringhe in `$objects`. Estrae
    testo/mittente/titolo/data; `app` = nome della cartella che contiene il plist (il bundle id).
    Robusto a plist non validi (ritorna []).
    """
    out = []
    try:
        arch = plistlib.loads(blob)
    except Exception:
        return out
    objects = arch.get("$objects", []) if isinstance(arch, dict) else []

    def ris(v):
        if isinstance(v, plistlib.UID):
            v = objects[v.data] if 0 <= v.data < len(objects) else None
        return v

    app = os.path.basename(os.path.dirname((percorso or "").rstrip("/"))) or None
    for o in objects:
        if not (isinstance(o, dict) and "AppNotificationMessage" in o):
            continue
        out.append({
            "artefatto": "notifica", "app": app,
            "titolo": _str_archivio(ris(o.get("AppNotificationTitle"))),
            "mittente": _str_archivio(ris(o.get("CommunicationContextDisplayName"))),
            "testo": _str_archivio(ris(o.get("AppNotificationMessage"))),
            "data": _nsdate_to_iso(ris(o.get("AppNotificationCreationDate"))),
        })
    return out


def _protobuf(blob):
    """Decoder protobuf minimale (wire format, SENZA schema): {campo: [valori]}. varint -> int,
    length-delimited -> bytes, 64/32-bit -> int. Robusto: a dati troncati/non validi si ferma."""
    out = {}
    i, n = 0, len(blob)

    def varint(j):
        r = s = 0
        for _ in range(10):
            if j >= n:
                raise ValueError("varint troncato")
            b = blob[j]
            j += 1
            r |= (b & 0x7F) << s
            if not b & 0x80:
                return r, j
            s += 7
        raise ValueError("varint oltre 10 byte")

    try:
        while i < n:
            tag, i = varint(i)
            campo, wt = tag >> 3, tag & 7
            if wt == 0:
                v, i = varint(i)
            elif wt == 2:
                ln, i = varint(i)
                if i + ln > n:
                    break
                v = blob[i:i + ln]
                i += ln
            elif wt == 1:
                v = int.from_bytes(blob[i:i + 8], "little")
                i += 8
            elif wt == 5:
                v = int.from_bytes(blob[i:i + 4], "little")
                i += 4
            else:
                break
            out.setdefault(campo, []).append(v)
    except Exception:
        pass
    return out


def _str_campo(d, num):
    """Prima occorrenza del campo `num` come stringa (da bytes), o None."""
    vals = d.get(num)
    if vals and isinstance(vals[0], (bytes, bytearray)):
        return vals[0].decode("utf-8", "replace")
    return None


def parse_notification_history(blob, percorso=""):
    """Notifiche Android (Notification History, Android 11+): protobuf `NotificationHistoryProto`
    (schema AOSP). Per notifica (campo 3) estrae package (campo 1, o campo 2 `package_index` risolto
    1-based contro lo `string_pool`), title (10), text (11), posted_time_ms (9). Robusto a dati non validi.
    """
    top = _protobuf(blob)
    pool = []
    if top.get(1) and isinstance(top[1][0], (bytes, bytearray)):
        sp = _protobuf(top[1][0])
        pool = [b.decode("utf-8", "replace") for b in sp.get(2, []) if isinstance(b, (bytes, bytearray))]
    out = []
    for nb in top.get(3, []):
        if not isinstance(nb, (bytes, bytearray)):
            continue
        n = _protobuf(nb)
        app = _str_campo(n, 1)
        if app is None:
            idx = (n.get(2) or [None])[0]
            if isinstance(idx, int) and 1 <= idx <= len(pool):
                app = pool[idx - 1]
        out.append({"artefatto": "notifica", "app": app, "titolo": _str_campo(n, 10),
                    "testo": _str_campo(n, 11), "data": ms_to_iso((n.get(9) or [None])[0])})
    return out


# ---------- Biome (iOS): stream di attività SEGB v1 ----------
def _stringhe_protobuf(blob, _depth=2):
    """Stringhe leggibili (UTF-8 stampabile) dentro un payload protobuf, anche annidate (best-effort):
    i length-delimited che decodificano come testo stampabile; gli altri si tentano come sotto-messaggi."""
    out = []
    for vals in _protobuf(blob).values():
        for v in vals:
            if not isinstance(v, (bytes, bytearray)):
                continue
            try:
                s = v.decode("utf-8")
            except UnicodeDecodeError:
                s = None
            if s is not None and len(s) >= 2 and s.isprintable():
                out.append(s)
            elif _depth > 0 and len(v) >= 2:          # forse un sotto-messaggio: scendi di un livello
                out.extend(_stringhe_protobuf(v, _depth - 1))
    return out


def _categoria_biome(percorso):
    """Categoria dello stream = il segmento prima di 'local' (AppIntent, FindMyLocationChange, ...)."""
    parti = [p for p in (percorso or "").replace("\\", "/").split("/") if p]
    if "local" in parti:
        i = parti.index("local")
        return parti[i - 1] if i > 0 else None
    return None


def _e_bundle_id(s):
    """Euristica: reverse-DNS tipo 'com.toyopagroup.picaboo' (>=2 punti, segmenti alfanumerici, con lettere)."""
    return (s.count(".") >= 2 and all(p.isalnum() for p in s.split(".")) and any(c.isalpha() for c in s))


_STATO_BIOME = {1: "scritto", 3: "cancellato", 4: "vuoto"}


def parse_biome_stream(blob, percorso=""):
    """Stream Biome iOS (SEGB v1): timeline di eventi di attività (uso app, posizioni, Siri, notifiche...).
    Framing SEGB v1 (rif. ccl-segb, MIT): header 56B con magic 'SEGB' a offset 52, `end_of_data` uint32
    a offset 0; record `<iiddIi` (len, stato, 2 timestamp Cocoa, CRC32, unk) + payload, allineati a 8.
    Il payload è protobuf con schema PER-CATEGORIA non decodificato: se ne estraggono solo le stringhe
    leggibili + l'eventuale bundle id. I cancellati (stato 3) possono avere il payload azzerato: resta il
    FATTO (categoria + data + stato). Solo v1 (iOS 16); iOS 17+ usa SEGB v2 (framing diverso). Robusto."""
    if len(blob) < 56 or blob[52:56] != b"SEGB":
        return []
    try:
        eod = struct.unpack_from("<I", blob, 0)[0]
    except struct.error:
        return []
    cat, out, off, n = _categoria_biome(percorso), [], 56, len(blob)
    while off < eod and off + 32 <= n:
        rlen, stato, t1, _t2, _crc, _unk = struct.unpack_from("<iiddIi", blob, off)
        if rlen < 0 or off + 32 + rlen > n:
            break
        payload = blob[off + 32: off + 32 + rlen]
        stringhe = _stringhe_protobuf(payload) if payload.strip(b"\x00") else []
        out.append({"artefatto": "evento_biome", "categoria_biome": cat,
                    "stato": _STATO_BIOME.get(stato, str(stato)), "data": coredata_to_iso(t1),
                    "app": next((s for s in stringhe if _e_bundle_id(s)), None),
                    "testo": " · ".join(dict.fromkeys(stringhe)) or None})
        off += 32 + rlen
        if off % 8:                                   # allineamento a 8 (offset assoluti nel file)
            off += 8 - (off % 8)
    return out


PARSER_FILE_PERCORSO = {                       # parser BYTE riconosciuto per CARTELLA (nome file variabile)
    "notification_history/history": parse_notification_history,   # Notifiche Android (protobuf)
}


def _parser_file_percorso(percorso):
    """Parser byte riconosciuto dalla cartella che contiene il file (il nome file e' un timestamp)."""
    p = (percorso or "").replace("\\", "/").lower()
    d = p.rsplit("/", 1)[0]
    for suf, parser in PARSER_FILE_PERCORSO.items():
        if d.endswith(suf):
            return parser
    if "/biome/streams/" in p and p.rsplit("/", 1)[-1].isdigit():   # Biome: categoria variabile → match a pattern
        return parse_biome_stream
    return None


def _decodifica_attributed_body(blob):
    """Estrae il testo da un `message.attributedBody` (typedstream Apple `streamtyped`): su macOS
    Big Sur+ e iOS 12+ il testo del messaggio non sta in `message.text` ma in questo BLOB.
    La stringa segue la classe `NSString` ed è introdotta dal marcatore C-string `+` (0x2b); la
    lunghezza è su 1 byte (0..127), oppure 0x81+2 byte LE, oppure 0x82+4 byte LE. None se assente/
    non decodificabile. Puro stdlib, nessuna dipendenza."""
    if not blob or b"NSString" not in blob:
        return None
    i = blob.index(b"NSString") + len(b"NSString")
    j = blob.find(b"\x2b", i)                     # '+' = marcatore C-string che precede il testo
    if j < 0 or j + 1 >= len(blob):
        return None
    k = j + 1
    lb = blob[k]
    if lb == 0x81:                                # lunghezza su 2 byte little-endian
        length = int.from_bytes(blob[k + 1:k + 3], "little"); k += 3
    elif lb == 0x82:                              # lunghezza su 4 byte little-endian
        length = int.from_bytes(blob[k + 1:k + 5], "little"); k += 5
    else:                                         # lunghezza 0..127 su 1 byte
        length = lb; k += 1
    if length <= 0 or k + length > len(blob):
        return None
    return blob[k:k + length].decode("utf-8", "replace") or None


# Android call log: colonna `type` della tabella `calls`
TIPO_CHIAMATA = {1: "entrante", 2: "uscente", 3: "persa", 4: "segreteria",
                 5: "rifiutata", 6: "bloccata", 7: "risposta_altrove"}


# ---------- parser per singolo database ----------
def parse_sms_ios(con):
    # Niente filtro `text IS NOT NULL`: da iOS 12+ il testo può stare SOLO in attributedBody.
    q = """SELECT m.date, m.is_from_me, h.id, m.text, m.attributedBody
           FROM message m LEFT JOIN handle h ON m.handle_id = h.ROWID ORDER BY m.date"""
    out = []
    for d, fm, hid, t, ab in con.execute(q):
        testo = t if t else _decodifica_attributed_body(ab)
        if not testo:
            continue
        out.append({"artefatto": "messaggio", "app": "SMS/iMessage", "data": mac_to_iso(d),
                    "da_me": bool(fm), "interlocutore": hid, "testo": testo})
    return out


def _tipo_media(path):
    """Classifica un allegato/media dal'estensione: immagine | video | audio | file."""
    ext = os.path.splitext(path or "")[1].lower().lstrip(".")
    if ext in ("jpg", "jpeg", "png", "gif", "webp", "heic", "bmp", "tiff"):
        return "immagine"
    if ext in ("mp4", "mov", "3gp", "avi", "mkv", "webm", "m4v"):
        return "video"
    if ext in ("opus", "m4a", "mp3", "aac", "ogg", "oga", "wav", "amr", "caf"):
        return "audio"
    return "file"


def parse_whatsapp_ios(con):
    """WhatsApp iOS (ChatStorage.sqlite): messaggi di testo + messaggi-media. Il percorso del file
    multimediale sta in ZWAMEDIAITEM.ZMEDIALOCALPATH (relativo al container dell'app)."""
    cols = {r[0] for r in con.execute("SELECT name FROM pragma_table_info('ZWAMESSAGE')")}
    tabelle = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    ha_to = "ZTOJID" in cols
    ha_cs = ("ZWACHATSESSION" in tabelle and "ZCHATSESSION" in cols and
             "ZCONTACTJID" in {r[0] for r in con.execute("SELECT name FROM pragma_table_info('ZWACHATSESSION')")})

    if ha_to and ha_cs:
        jid_sel = "COALESCE(NULLIF(m.ZFROMJID,''), NULLIF(m.ZTOJID,''), cs.ZCONTACTJID)"
        join_cs = " LEFT JOIN ZWACHATSESSION cs ON m.ZCHATSESSION = cs.Z_PK"
    elif ha_to:
        jid_sel = "COALESCE(NULLIF(m.ZFROMJID,''), NULLIF(m.ZTOJID,''))"
        join_cs = ""
    else:
        jid_sel = "m.ZFROMJID"
        join_cs = ""

    q = f"""SELECT m.ZMESSAGEDATE, m.ZISFROMME, {jid_sel}, m.ZTEXT
            FROM ZWAMESSAGE m{join_cs}
            WHERE m.ZTEXT IS NOT NULL AND m.ZTEXT <> '' AND m.ZMEDIAITEM IS NULL
            ORDER BY m.ZMESSAGEDATE"""
    out = [{"artefatto": "messaggio", "app": "WhatsApp", "data": coredata_to_iso(d), "da_me": bool(fm),
            "interlocutore": jid, "testo": t} for d, fm, jid, t in con.execute(q)]
    try:
        qm = f"""SELECT m.ZMESSAGEDATE, m.ZISFROMME, {jid_sel}, mi.ZMEDIALOCALPATH, m.ZTEXT
                 FROM ZWAMESSAGE m{join_cs}
                 JOIN ZWAMEDIAITEM mi ON mi.ZMESSAGE = m.Z_PK
                 WHERE mi.ZMEDIALOCALPATH IS NOT NULL AND mi.ZMEDIALOCALPATH <> ''
                 ORDER BY m.ZMESSAGEDATE"""
        for d, fm, jid, path, txt in con.execute(qm):
            out.append({"artefatto": "messaggio", "app": "WhatsApp", "data": coredata_to_iso(d),
                        "da_me": bool(fm), "interlocutore": jid, "testo": txt or "",
                        "media": path, "media_tipo": _tipo_media(path)})
    except sqlite3.Error:                  # schema senza ZWAMEDIAITEM: resta il solo testo
        pass
    return out


def parse_imessage_mac(con):
    """iMessage/SMS su macOS (chat.db). Stesso schema Apple Messages di sms.db iOS, ma da macOS 11+
    il testo sta in `attributedBody` (via `_decodifica_attributed_body`). Due query partizionate
    (messaggi senza allegato / messaggi con allegato) per non duplicare i messaggi-media; esclude i
    tapback (`associated_message_type != 0`). `chat.style` 43 = gruppo, 45 = 1:1."""
    out = []
    q1 = """SELECT m.date, m.is_from_me, h.id, m.text, m.attributedBody, m.service,
                   c.chat_identifier, c.display_name, c.style
            FROM message m
            LEFT JOIN handle h ON m.handle_id = h.ROWID
            LEFT JOIN chat_message_join cmj ON cmj.message_id = m.ROWID
            LEFT JOIN chat c ON c.ROWID = cmj.chat_id
            WHERE m.associated_message_type = 0
              AND NOT EXISTS (SELECT 1 FROM message_attachment_join maj
                              JOIN attachment a ON a.ROWID = maj.attachment_id
                              WHERE maj.message_id = m.ROWID
                                AND a.filename IS NOT NULL AND a.filename <> '')
            ORDER BY m.date"""
    for d, fm, hid, text, ab, serv, cid, dname, style in con.execute(q1):
        testo = text if text else _decodifica_attributed_body(ab)
        if not testo:
            continue
        out.append({"artefatto": "messaggio", "app": "iMessage/SMS (Mac)", "servizio": serv,
                    "data": mac_to_iso(d), "da_me": bool(fm), "interlocutore": hid, "testo": testo,
                    "conversazione": dname or cid, "gruppo": bool(style == 43)})
    q2 = """SELECT m.date, m.is_from_me, h.id, m.text, m.attributedBody, m.service, a.filename,
                   c.chat_identifier, c.display_name, c.style
            FROM message m
            JOIN message_attachment_join maj ON maj.message_id = m.ROWID
            JOIN attachment a ON a.ROWID = maj.attachment_id
            LEFT JOIN handle h ON m.handle_id = h.ROWID
            LEFT JOIN chat_message_join cmj ON cmj.message_id = m.ROWID
            LEFT JOIN chat c ON c.ROWID = cmj.chat_id
            WHERE m.associated_message_type = 0 AND a.filename IS NOT NULL AND a.filename <> ''
            ORDER BY m.date"""
    for d, fm, hid, text, ab, serv, fname, cid, dname, style in con.execute(q2):
        testo = text if text else _decodifica_attributed_body(ab)
        out.append({"artefatto": "messaggio", "app": "iMessage/SMS (Mac)", "servizio": serv,
                    "data": mac_to_iso(d), "da_me": bool(fm), "interlocutore": hid, "testo": testo or "",
                    "conversazione": dname or cid, "gruppo": bool(style == 43),
                    "media": fname, "media_tipo": _tipo_media(fname)})
    return out


def parse_sms_android(con):
    q = "SELECT date, type, address, body FROM sms WHERE body IS NOT NULL AND body <> '' ORDER BY date"
    return [{"artefatto": "messaggio", "app": "SMS", "data": ms_to_iso(d), "da_me": (tipo == 2),
             "interlocutore": addr, "testo": b} for d, tipo, addr, b in con.execute(q)]


def parse_contatti_ios(con):
    """Rubrica iOS: ABPerson (nome) + ABMultiValue (telefoni/email)."""
    recapiti = {}
    for rid, val in con.execute("SELECT record_id, value FROM ABMultiValue WHERE value IS NOT NULL"):
        recapiti.setdefault(rid, []).append(val)
    out = []
    for rid, first, last, org in con.execute("SELECT ROWID, First, Last, Organization FROM ABPerson"):
        nome = " ".join(x for x in (first, last) if x) or org or "(senza nome)"
        out.append({"artefatto": "contatto", "nome": nome, "organizzazione": org,
                    "recapiti": recapiti.get(rid, [])})
    return out


def parse_chiamate_ios(con):
    """Registro chiamate iOS (CallHistory.storedata, ZCALLRECORD)."""
    out = []
    q = "SELECT ZADDRESS, ZDATE, ZDURATION, ZORIGINATED FROM ZCALLRECORD ORDER BY ZDATE"
    for addr, data, dur, orig in con.execute(q):
        numero = addr.decode("utf-8", "replace") if isinstance(addr, (bytes, bytearray)) else addr
        out.append({"artefatto": "chiamata", "data": coredata_to_iso(data), "numero": numero,
                    "durata_s": int(dur or 0), "direzione": "uscente" if orig else "entrante"})
    return out


def parse_foto_ios(con):
    """Foto iOS (Photos.sqlite, ZASSET): nome originale, data, GPS (se presente)."""
    q = """SELECT a.ZDATECREATED, a.ZLATITUDE, a.ZLONGITUDE, aa.ZORIGINALFILENAME
           FROM ZASSET a LEFT JOIN ZADDITIONALASSETATTRIBUTES aa ON a.ZADDITIONALATTRIBUTES = aa.Z_PK
           ORDER BY a.ZDATECREATED"""
    out = []
    for data, lat, lon, nome in con.execute(q):
        gps = ({"lat": round(lat, 6), "lon": round(lon, 6)}
               if (lat not in (None, -180.0) and lon not in (None, -180.0)) else None)
        out.append({"artefatto": "foto", "nome": nome, "data": coredata_to_iso(data), "gps": gps})
    return out


def parse_account_ios(con):
    """Account configurati (Accounts3.sqlite): utente + tipo di account."""
    q = """SELECT a.ZUSERNAME, t.ZACCOUNTTYPEDESCRIPTION
           FROM ZACCOUNT a LEFT JOIN ZACCOUNTTYPE t ON a.ZACCOUNTTYPE = t.Z_PK
           WHERE a.ZUSERNAME IS NOT NULL"""
    return [{"artefatto": "account", "utente": u, "tipo": tipo} for u, tipo in con.execute(q)]


def parse_calendario_ios(con):
    """Eventi del calendario (Calendar.sqlitedb): titolo, inizio, fine."""
    q = "SELECT summary, start_date, end_date FROM CalendarItem WHERE summary IS NOT NULL ORDER BY start_date"
    return [{"artefatto": "evento", "titolo": s, "inizio": coredata_to_iso(sd), "fine": coredata_to_iso(ed)}
            for s, sd, ed in con.execute(q)]


def parse_safari_bookmark_ios(con):
    """Segnalibri di Safari (Bookmarks.db): titolo + URL (solo le voci con URL)."""
    q = "SELECT title, url FROM bookmarks WHERE url IS NOT NULL AND url <> ''"
    return [{"artefatto": "bookmark", "titolo": t, "url": u} for t, u in con.execute(q)]


def parse_datausage_ios(con):
    """Uso dati/app (DataUsage.sqlite, ZPROCESS): processo con primo e ultimo utilizzo."""
    q = "SELECT ZPROCNAME, ZFIRSTTIMESTAMP, ZTIMESTAMP FROM ZPROCESS ORDER BY ZTIMESTAMP DESC"
    return [{"artefatto": "uso_app", "processo": p, "primo_uso": coredata_to_iso(fi), "ultimo_uso": coredata_to_iso(la)}
            for p, fi, la in con.execute(q)]


def parse_routined_cache(con):
    """Posizioni di sistema iOS (routined/Cache.sqlite) - artefatto 'solo FFS', non nel backup.
    ZRTCLLOCATIONMO = traccia GPS grezza (un punto per osservazione); ZRTVISITMO = soste rilevate
    (entrata/uscita in un luogo). Date in Mac absolute: secondi dal 2001 -> coredata_to_iso."""
    out = []
    q = """SELECT ZTIMESTAMP, ZLATITUDE, ZLONGITUDE, ZALTITUDE, ZSPEED, ZHORIZONTALACCURACY
           FROM ZRTCLLOCATIONMO WHERE ZLATITUDE IS NOT NULL ORDER BY ZTIMESTAMP"""
    for ts, lat, lon, alt, spd, acc in con.execute(q):
        out.append({"artefatto": "posizione", "data": coredata_to_iso(ts),
                    "gps": {"lat": round(lat, 6), "lon": round(lon, 6)},
                    "altitudine_m": round(alt, 1) if alt is not None else None,
                    "velocita_ms": round(spd, 2) if (spd is not None and spd >= 0) else None,
                    "accuratezza_m": round(acc, 1) if acc is not None else None})
    try:                                    # soste rilevate (puo' mancare su schemi piu' vecchi)
        qv = """SELECT ZENTRYDATE, ZEXITDATE, ZLOCATIONLATITUDE, ZLOCATIONLONGITUDE, ZCONFIDENCE
                FROM ZRTVISITMO WHERE ZLOCATIONLATITUDE IS NOT NULL ORDER BY ZENTRYDATE"""
        for ent, exi, lat, lon, conf in con.execute(qv):
            out.append({"artefatto": "visita", "fonte": "rilevata",
                        "entrata": coredata_to_iso(ent), "uscita": coredata_to_iso(exi),
                        "gps": {"lat": round(lat, 6), "lon": round(lon, 6)}, "confidenza": conf})
    except sqlite3.OperationalError:
        pass
    return out


def parse_routined_local(con):
    """Localita' significative iOS (routined/Local.sqlite) - artefatto 'solo FFS'.
    ZRTLEARNEDLOCATIONOFINTERESTMO = luoghi ricorrenti appresi (casa/lavoro/...), con n. di punti
    e confidenza; ZRTLEARNEDLOCATIONOFINTERESTVISITMO = visite a quei luoghi (entrata/uscita)."""
    out = []
    q = """SELECT ZLOCATIONLATITUDE, ZLOCATIONLONGITUDE, ZPLACETYPE, ZPLACECUSTOMLABEL,
                  ZPLACECREATIONDATE, ZDATAPOINTCOUNT, ZCONFIDENCE
           FROM ZRTLEARNEDLOCATIONOFINTERESTMO WHERE ZLOCATIONLATITUDE IS NOT NULL
           ORDER BY ZDATAPOINTCOUNT DESC"""
    for lat, lon, ptype, label, creata, punti, conf in con.execute(q):
        out.append({"artefatto": "posizione_significativa",
                    "gps": {"lat": round(lat, 6), "lon": round(lon, 6)},
                    "etichetta": label, "tipo_luogo": ptype, "data": coredata_to_iso(creata),
                    "n_punti": punti, "confidenza": conf})
    try:
        qv = """SELECT ZENTRYDATE, ZEXITDATE, ZLOCATIONLATITUDE, ZLOCATIONLONGITUDE
                FROM ZRTLEARNEDLOCATIONOFINTERESTVISITMO
                WHERE ZLOCATIONLATITUDE IS NOT NULL ORDER BY ZENTRYDATE"""
        for ent, exi, lat, lon in con.execute(qv):
            out.append({"artefatto": "visita", "fonte": "luogo_noto",
                        "entrata": coredata_to_iso(ent), "uscita": coredata_to_iso(exi),
                        "gps": {"lat": round(lat, 6), "lon": round(lon, 6)}})
    except sqlite3.OperationalError:
        pass
    return out


def parse_knowledgec(con):
    """KnowledgeC.db (iOS/macOS CoreDuet): `ZOBJECT` è una timeline di eventi d'uso del dispositivo.
    `/app/usage` -> `sessione_app` (uso app, bundle in ZVALUESTRING, come prima); ogni ALTRO stream
    (/notification/usage, /device/isLocked, /media/nowPlaying, /app/activity, /bluetooth/isConnected,
    /siri/intentEvent, ...) -> `evento_knowledgec` generico {stream, app/valore, inizio, fine, durata}.
    ZSTARTDATE/ZENDDATE = secondi Core Data (dal 2001); i record più recenti arrivano dal -wal. Robusto
    a schema assente. Metadati per-stream (ZSTRUCTUREDMETADATA, bplist) non decodificati: coda lunga."""
    try:
        cur = con.execute("SELECT ZSTREAMNAME, ZVALUESTRING, ZVALUEINTEGER, ZVALUEDOUBLE, "
                          "ZSTARTDATE, ZENDDATE FROM ZOBJECT ORDER BY ZSTARTDATE")
    except sqlite3.OperationalError:
        return []
    out = []
    for stream, vs, vi, vd, s, e in cur:
        dur = round(e - s) if (e is not None and s is not None) else None
        if stream == "/app/usage" and vs:
            out.append({"artefatto": "sessione_app", "sistema": "iOS", "app": vs,
                        "inizio": coredata_to_iso(s), "fine": coredata_to_iso(e), "durata_s": dur})
        else:
            out.append({"artefatto": "evento_knowledgec", "stream": stream, "app": vs,
                        "valore": vi if vi is not None else vd,
                        "data": coredata_to_iso(s), "fine": coredata_to_iso(e), "durata_s": dur})
    return out


# tipi di allenamento HealthKit (HKWorkoutActivityType) piu' comuni; fallback = tipo_<n>
ATTIVITA_HK = {13: "bici", 16: "ellittica", 24: "escursione", 35: "canottaggio", 37: "corsa",
               46: "nuoto", 52: "camminata", 63: "yoga", 70: "allenamento_funzionale"}
LUOGO_WORKOUT = {1: "sconosciuto", 2: "al_chiuso", 3: "all_aperto"}


def parse_health_ios(con):
    """Salute (Apple Health, Library/Health/healthdb_secure.sqlite) - artefatto 'solo FFS'.
    workout_activities = allenamenti (tipo, inizio/fine/durata, al chiuso/aperto); workouts = distanza
    (unita' canonica, su questo campione corrisponde a km); location_series_data = i punti GPS delle
    ROTTE degli allenamenti all'aperto. Date in Mac absolute (secondi Core Data dal 2001)."""
    out = []
    q = """SELECT wa.activity_type, wa.location_type, wa.start_date, wa.end_date, wa.duration, w.total_distance
           FROM workout_activities wa LEFT JOIN workouts w ON wa.owner_id = w.data_id
           ORDER BY wa.start_date"""
    for at, lt, sd, ed, dur, dist in con.execute(q):
        out.append({"artefatto": "allenamento", "tipo": ATTIVITA_HK.get(at, f"tipo_{at}"),
                    "luogo": LUOGO_WORKOUT.get(lt, lt), "inizio": coredata_to_iso(sd),
                    "fine": coredata_to_iso(ed), "durata_min": round(dur / 60) if dur else None,
                    "distanza_km": round(dist, 2) if dist else None})
    try:
        qg = """SELECT timestamp, latitude, longitude, altitude, speed, horizontal_accuracy
                FROM location_series_data WHERE latitude IS NOT NULL ORDER BY timestamp"""
        for ts, lat, lon, alt, spd, acc in con.execute(qg):
            out.append({"artefatto": "posizione", "fonte": "allenamento", "data": coredata_to_iso(ts),
                        "gps": {"lat": round(lat, 6), "lon": round(lon, 6)},
                        "altitudine_m": round(alt, 1) if alt is not None else None,
                        "velocita_ms": round(spd, 2) if (spd is not None and spd >= 0) else None,
                        "accuratezza_m": round(acc, 1) if acc is not None else None})
    except sqlite3.OperationalError:
        pass
    return out


def _testo_nota_ios(zdata):
    """Testo di una nota iOS. ZICNOTEDATA.ZDATA = gzip(protobuf); il testo e' a
    document.note.note_text = campo 2 -> 3 -> 2. Ritorna None se vuoto, cifrato (nota protetta,
    ZDATA non e' gzip valido) o non decodificabile."""
    if not zdata:
        return None
    b = bytes(zdata)
    try:
        corpo = gzip.decompress(b) if b[:2] == b"\x1f\x8b" else zlib.decompress(b)
    except Exception:
        return None                             # ZDATA cifrato/corrotto: nessun testo
    doc = _protobuf(corpo).get(2)
    note = _protobuf(doc[0]).get(3) if doc else None
    testo = _str_campo(_protobuf(note[0]), 2) if note else None
    return testo or None


def parse_note_ios(con):
    """Note iOS (NoteStore.sqlite). Titolo/date/flag-protezione in ZICCLOUDSYNCINGOBJECT, corpo in
    ZICNOTEDATA.ZDATA (gzip+protobuf), join ZICNOTEDATA.ZNOTE = ZICCLOUDSYNCINGOBJECT.Z_PK. Le note
    protette da password hanno ZDATA cifrato -> testo None, ma vengono comunque censite (protetta=True).
    Date in Mac absolute (secondi dal 2001): ZCREATIONDATE3 = creazione, ZMODIFICATIONDATE1 = modifica."""
    q = """SELECT o.ZTITLE1, o.ZSNIPPET, o.ZCREATIONDATE3, o.ZMODIFICATIONDATE1,
                  o.ZISPASSWORDPROTECTED, d.ZDATA
           FROM ZICCLOUDSYNCINGOBJECT o JOIN ZICNOTEDATA d ON d.ZNOTE = o.Z_PK
           ORDER BY o.ZMODIFICATIONDATE1"""
    out = []
    try:
        righe = con.execute(q).fetchall()
    except sqlite3.OperationalError:            # schema diverso / tabelle assenti
        return out
    for titolo, snippet, creata, modif, protetta, zdata in righe:
        out.append({"artefatto": "nota", "titolo": titolo,
                    "testo": None if protetta else _testo_nota_ios(zdata),
                    "anteprima": snippet, "protetta": bool(protetta),
                    "data": coredata_to_iso(creata), "modificata": coredata_to_iso(modif)})
    return out


def parse_whatsapp_android(con):
    """WhatsApp Android (msgstore.db, schema moderno): messaggi di testo + messaggi-media.
    message.text_data = testo; message.timestamp = ms dal 1970; from_me = direzione.
    L'interlocutore (o il gruppo) si ricava: message.chat_row_id -> chat.jid_row_id -> jid.raw_string.
    Il percorso del file multimediale sta in message_media.file_path."""
    tabelle = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    ha_mm = "message_media" in tabelle
    filtro_no_media = (
        " AND NOT EXISTS (SELECT 1 FROM message_media mm "
        "WHERE mm.message_row_id = m._id AND mm.file_path IS NOT NULL AND mm.file_path <> '')"
        if ha_mm else ""
    )
    q = f"""SELECT m.timestamp, m.from_me, j.raw_string, m.text_data
            FROM message m
            JOIN chat c ON m.chat_row_id = c._id
            JOIN jid j ON c.jid_row_id = j._id
            WHERE m.text_data IS NOT NULL AND m.text_data <> ''{filtro_no_media}
            ORDER BY m.timestamp"""
    out = [{"artefatto": "messaggio", "app": "WhatsApp", "data": ms_to_iso(ts), "da_me": bool(fm),
            "interlocutore": jid, "testo": t} for ts, fm, jid, t in con.execute(q)]
    if ha_mm:
        try:
            qm = """SELECT m.timestamp, m.from_me, j.raw_string,
                           MIN(mm.file_path) AS primo_path,
                           GROUP_CONCAT(mm.file_path, '; ') AS tutti_path,
                           m.text_data
                    FROM message m
                    JOIN chat c ON m.chat_row_id = c._id
                    JOIN jid j ON c.jid_row_id = j._id
                    JOIN message_media mm ON mm.message_row_id = m._id
                    WHERE mm.file_path IS NOT NULL AND mm.file_path <> ''
                    GROUP BY m._id
                    ORDER BY m.timestamp"""
            for ts, fm, jid, path, tutti_path, txt in con.execute(qm):
                rec = {"artefatto": "messaggio", "app": "WhatsApp", "data": ms_to_iso(ts),
                       "da_me": bool(fm), "interlocutore": jid, "testo": txt or "",
                       "media": path, "media_tipo": _tipo_media(path)}
                if tutti_path and tutti_path != path:
                    rec["media_tutti"] = tutti_path.split("; ")
                out.append(rec)
        except sqlite3.Error as exc:
            _log.debug("query message_media WhatsApp Android fallita: %s", exc)
    return out


def parse_contatti_android(con):
    """Rubrica Android (contacts2.db): nome da raw_contacts, recapiti da data/mimetypes.
    data.data1 contiene il numero (mimetype phone_v2) o l'email (email_v2)."""
    TEL, MAIL = "vnd.android.cursor.item/phone_v2", "vnd.android.cursor.item/email_v2"
    recapiti = {}
    q = """SELECT d.raw_contact_id, mt.mimetype, d.data1
           FROM data d JOIN mimetypes mt ON d.mimetype_id = mt._id
           WHERE d.data1 IS NOT NULL AND d.data1 <> '' AND mt.mimetype IN (?, ?)"""
    for rid, _mt, val in con.execute(q, (TEL, MAIL)):
        recapiti.setdefault(rid, []).append(val)
    out, visti = [], set()
    for rid, nome in con.execute("SELECT _id, display_name FROM raw_contacts WHERE display_name IS NOT NULL"):
        rec = recapiti.get(rid, [])
        chiave = (nome, tuple(sorted(rec)))        # dedup: stesso contatto sincronizzato su più account
        if chiave in visti:
            continue
        visti.add(chiave)
        out.append({"artefatto": "contatto", "nome": nome, "organizzazione": None, "recapiti": rec})
    return out


def parse_chiamate_android(con):
    """Registro chiamate Android (calllog.db, tabella calls): numero, data, durata, tipo."""
    q = "SELECT date, number, duration, type, name FROM calls ORDER BY date"
    return [{"artefatto": "chiamata", "data": ms_to_iso(d), "numero": num,
             "durata_s": int(dur or 0), "direzione": TIPO_CHIAMATA.get(tipo, str(tipo)),
             "contatto": nome} for d, num, dur, tipo, nome in con.execute(q)]


def parse_chrome_android(con):
    """Cronologia e download di Chrome e di ogni browser Chromium (Edge/Brave/Opera...): il file
    si chiama sempre `History`. Tempi in WebKit (µs dal 1601). Il browser preciso è nel path (campo `db`)."""
    out = []
    q = "SELECT url, title, visit_count, last_visit_time FROM urls WHERE url IS NOT NULL ORDER BY last_visit_time DESC"
    for url, titolo, visite, ts in con.execute(q):
        out.append({"artefatto": "cronologia", "app": "Chromium", "data": webkit_to_iso(ts),
                    "url": url, "titolo": titolo, "visite": visite})
    try:                                           # i download possono non esserci (tabella vuota)
        qd = """SELECT start_time, COALESCE(NULLIF(target_path,''), NULLIF(current_path,'')),
                       tab_url, total_bytes, mime_type
                FROM downloads ORDER BY start_time DESC"""
        for ts, path, url, byte, mime in con.execute(qd):
            out.append({"artefatto": "download", "app": "Chromium", "data": webkit_to_iso(ts),
                        "file": path, "url": url, "byte": byte, "mime": mime})
    except sqlite3.OperationalError:
        pass
    return out


def parse_account_android(con):
    """Account configurati (accounts_de.db, tabella accounts): identificativo + autenticatore.
    `type` è il pacchetto dell'authenticator (es. com.google, com.whatsapp). La password vera
    sta nel keystore; qui c'è solo la data dell'ultima immissione."""
    q = "SELECT name, type, last_password_entry_time_millis_epoch FROM accounts WHERE name IS NOT NULL"
    return [{"artefatto": "account", "utente": nome, "tipo": tipo, "ultimo_cambio_pw": ms_to_iso(ts)}
            for nome, tipo, ts in con.execute(q)]


def parse_chrome_login(con):
    """Login salvati di Chrome/Chromium (Login Data, tabella logins): URL + username.
    La `password_value` è cifrata con il keystore del device → NON estratta (solo l'utente)."""
    q = """SELECT COALESCE(NULLIF(signon_realm, ''), origin_url), username_value,
                  date_created, date_last_used, times_used
           FROM logins WHERE username_value IS NOT NULL AND username_value <> ''"""
    return [{"artefatto": "credenziale", "app": "Chromium", "url": url, "utente": utente,
             "creata": webkit_to_iso(dc), "ultimo_uso": webkit_to_iso(du), "usi": usi}
            for url, utente, dc, du, usi in con.execute(q)]


def parse_chrome_autofill(con):
    """Valori di autofill dei moduli web (Web Data, tabella autofill): campo + valore digitato.
    `date_last_used` in Chromium Web Data e' in secondi Unix dal 1970."""
    q = ("SELECT name, value, count, date_last_used FROM autofill "
         "WHERE value IS NOT NULL AND value <> '' ORDER BY count DESC")
    return [{"artefatto": "autofill", "app": "Chromium", "campo": nome, "valore": val,
             "usi": cnt, "ultimo_uso": iso_unix(du) if du else None} for nome, val, cnt, du in con.execute(q)]


def parse_wellbeing_android(con):
    """Uso delle app Android (Digital Wellbeing: .../apps.wellbeing/databases/app_usage).
    La tabella `events` registra gli eventi di UsageStats: type 1 = app in primo piano,
    2/23 = uscita/stop, 26/27 = accensione/spegnimento; `timestamp` in ms dal 1970.
    Le sessioni d'uso si ricostruiscono accoppiando 1 -> 2/23 per ogni pacchetto."""
    # 'app_usage' e' un basename generico: parsiamo solo se e' davvero il DB di Wellbeing
    tabelle = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if not {"events", "packages"} <= tabelle:
        return []
    nome = {pid: pk for pid, pk in con.execute("SELECT _id, package_name FROM packages")}
    out, aperte = [], {}                        # aperte: package_id -> inizio sessione in corso
    FG, BG = {1}, {2, 23}                        # foreground / uscita (UsageEvents.Event)
    for ts, tipo, pid in con.execute("SELECT timestamp, type, package_id FROM events ORDER BY timestamp"):
        if tipo in FG:
            aperte[pid] = ts
        elif tipo in BG and pid in aperte:
            inizio = aperte.pop(pid)
            out.append({"artefatto": "sessione_app", "sistema": "Android",
                        "app": nome.get(pid, f"pkg#{pid}"), "inizio": ms_to_iso(inizio),
                        "fine": ms_to_iso(ts), "durata_s": round((ts - inizio) / 1000)})
        elif tipo in (26, 27):
            out.append({"artefatto": "dispositivo", "sistema": "Android",
                        "evento": "acceso" if tipo == 26 else "spento", "data": ms_to_iso(ts)})
    return out


# token "tecnici" (mime/estensioni/path): se una stringa li contiene non e' testo di messaggio
_TG_TECNICI = ("application/", "image/", "video/", "audio/", "x-tgsticker", "animatedsticker",
               "org.telegram", ".tgs", ".jpg", ".jpeg", ".png", ".webp", ".mp4", ".gif",
               ".ogg", ".oga", ".webm", ".webp")


def _tl_stringhe(blob):
    """Estrae le stringhe in codifica TL (Telegram) da un blob serializzato TLObject.
    Codifica: 1 byte di lunghezza (<254) oppure 254 + 3 byte; dati seguiti da padding a 4 byte."""
    out, off, n = [], 0, len(blob)
    while off < n:
        b = blob[off]
        if b < 254:
            lung, start = b, off + 1
        elif b == 254 and off + 4 <= n:
            lung = blob[off + 1] | (blob[off + 2] << 8) | (blob[off + 3] << 16)
            start = off + 4
        else:
            off += 1
            continue
        fine = start + lung
        if fine > n:
            off += 1
            continue
        try:
            s = blob[start:fine].decode("utf-8")
        except UnicodeDecodeError:
            off += 1
            continue
        if len(s) >= 2 and sum(c.isprintable() or c in "\n\t" for c in s) >= len(s) * 0.9:
            out.append(s)
            off = fine + (-(fine - off)) % 4
        else:
            off += 1
    return out


def _tg_testo(stringhe):
    """Sceglie il testo 'umano' del messaggio tra le stringhe TL (scarta mime/path/nomi file)."""
    cand = [s for s in stringhe
            if not s.startswith("/") and not any(t in s.lower() for t in _TG_TECNICI)]
    return max(cand, key=len) if cand else ""


def parse_telegram_android(con):
    """Telegram Android (cache4.db): il testo del messaggio e' dentro il BLOB serializzato
    TLObject (messages_v2.data) -> si recupera scorrendo le stringhe in codifica TL.
    users.name (colonna, formato 'nome;username;...') da' l'interlocutore; date = secondi unix."""
    tabelle = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "messages_v2" not in tabelle:
        return []
    nomi = {}
    for uid, nome in con.execute("SELECT uid, name FROM users"):
        nomi[uid] = ((nome or "").split(";")[0]) or str(uid)
    out = []
    q = "SELECT mid, uid, date, out, data FROM messages_v2 ORDER BY date"
    for mid, uid, date, out_flag, data in con.execute(q):
        ss = _tl_stringhe(data) if data else []
        media = any(s.startswith("/") or any(t in s.lower() for t in _TG_TECNICI) for s in ss)
        testo = _tg_testo(ss)
        if media and len(testo) < 8:          # sticker/foto: scarta l'eventuale "alt" cortissimo
            testo = ""
        rec = {"artefatto": "messaggio", "app": "Telegram", "data": iso_unix(date) if date else None,
               "da_me": bool(out_flag), "interlocutore": nomi.get(uid, str(uid)), "testo": testo}
        if not testo:
            rec["tipo"] = "media/servizio"
        out.append(rec)
    return out


def parse_gmm_myplaces_android(con):
    """Posizioni Google Maps su Android (gmm_myplaces.db, tabella `sync_item`): luoghi noti/visitati.
    `latitude`/`longitude` sono interi in formato E7 (gradi x 1e7), `timestamp` in epoch-ms. Emette lo
    stesso schema geo degli estrattori iOS cosi' il resto della pipeline (e le colonne piatte lat/lon
    della F6) lo tratta senza modifiche. Le righe senza coordinate (0,0) sono scartate."""
    q = ("SELECT latitude, longitude, timestamp, key_string FROM sync_item "
         "WHERE latitude IS NOT NULL AND longitude IS NOT NULL AND (latitude <> 0 OR longitude <> 0)")
    out = []
    try:
        righe = con.execute(q).fetchall()
    except sqlite3.OperationalError:            # schema diverso / tabella assente
        return out
    for lat_e7, lon_e7, ts_ms, chiave in righe:
        out.append({"artefatto": "posizione", "fonte": "google_maps",
                    "gps": {"lat": round(lat_e7 / 1e7, 6), "lon": round(lon_e7 / 1e7, 6)},
                    "data": ms_to_iso(ts_ms), "etichetta": chiave})
    return out


# ---------- parser per file NON-SQLite (config di sistema): ricevono i byte, non un cursore ----------
def parse_wifi(dati, percorso=None):
    """Reti Wi-Fi salvate (WifiConfigStore.xml): SSID + eventuale password (PreSharedKey, in chiaro)."""
    out = []
    try:
        root = ET.fromstring(dati)
    except ET.ParseError:
        return out
    for wc in root.iter("WifiConfiguration"):
        campi = {c.get("name"): (c.text or "") for c in wc if c.get("name")}
        ssid = (campi.get("SSID") or "").strip('"')
        if not ssid:
            continue
        psk = (campi.get("PreSharedKey") or "").strip('"') or None
        out.append({"artefatto": "wifi", "ssid": ssid, "password": psk,
                    "sicurezza": "WPA/PSK" if psk else "aperta/altro"})
    return out


_MAC = re.compile(r"^([0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}$")


def parse_bluetooth(dati, percorso=None):
    """Dispositivi Bluetooth accoppiati (bt_config.conf): per ogni sezione-MAC, nome + classe + tipo."""
    cp = configparser.ConfigParser(strict=False, interpolation=None)
    cp.optionxform = str                               # non abbassare le chiavi (Name, DevClass...)
    try:
        cp.read_string(dati.decode("utf-8", "replace"))
    except configparser.Error:
        return []
    out = []
    for sez in cp.sections():
        if not _MAC.match(sez):                        # salta [Info]/[Adapter]/[Metrics]...
            continue
        out.append({"artefatto": "bluetooth", "dispositivo": cp[sez].get("Name"), "mac": sez.lower(),
                    "classe": cp[sez].get("DevClass"), "tipo": cp[sez].get("DevType")})
    return out


PARSER_FILE = {                                         # file non-SQLite: il parser riceve i byte (+percorso)
    "wificonfigstore.xml": parse_wifi,
    "bt_config.conf": parse_bluetooth,
    "deliverednotifications.plist": parse_delivered_notifications,   # Notifiche iOS consegnate
}


PARSER_DB = {
    "wpndatabase.db": parse_wpndatabase,         # Notifiche Windows (WNS / Action Center)
    "sms.db": parse_sms_ios,
    "chat.db": parse_imessage_mac,               # Apple Messages su macOS (iMessage/SMS desktop)
    "chatstorage.sqlite": parse_whatsapp_ios,
    "mmssms.db": parse_sms_android,
    "addressbook.sqlitedb": parse_contatti_ios,
    "callhistory.storedata": parse_chiamate_ios,
    "photos.sqlite": parse_foto_ios,
    "accounts3.sqlite": parse_account_ios,
    "calendar.sqlitedb": parse_calendario_ios,
    "bookmarks.db": parse_safari_bookmark_ios,
    "datausage.sqlite": parse_datausage_ios,
    "cache.sqlite": parse_routined_cache,        # posizioni di sistema (routined) - solo FFS
    "local.sqlite": parse_routined_local,        # localita' significative (routined) - solo FFS
    "knowledgec.db": parse_knowledgec,           # uso delle app (CoreDuet) - solo FFS
    "healthdb_secure.sqlite": parse_health_ios,  # Salute: allenamenti + rotte GPS - solo FFS
    "notestore.sqlite": parse_note_ios,          # Note iOS (titolo + corpo gzip+protobuf)
    # --- Android ---
    "msgstore.db": parse_whatsapp_android,       # WhatsApp (schema moderno: message/chat/jid)
    "contacts2.db": parse_contatti_android,      # rubrica
    "calllog.db": parse_chiamate_android,        # registro chiamate (DB separato su Android 10+)
    "history": parse_chrome_android,             # Chrome/Chromium (basename "History", senza estensione)
    "accounts_de.db": parse_account_android,     # account configurati (AccountManager)
    "login data": parse_chrome_login,            # credenziali salvate (Chromium)
    "web data": parse_chrome_autofill,           # autofill dei moduli (Chromium)
    "app_usage": parse_wellbeing_android,        # uso delle app (Digital Wellbeing) - solo FFS
    "cache4.db": parse_telegram_android,         # Telegram: messaggi (testo nel BLOB TLObject)
    "gmm_myplaces.db": parse_gmm_myplaces_android,  # posizioni Google Maps (luoghi noti/visitati)
}


def apri_db(dati, siblings=None):
    """Scrive il DB (e i suoi -wal/-shm, se presenti) in una cartella temporanea `0700` e apre il DB.
    Includere il -wal fa vedere a sqlite anche i record NON consolidati. Restituisce (con, [percorsi])."""
    tmpdir = tempfile.mkdtemp(prefix="appdb_")
    os.chmod(tmpdir, 0o700)
    try:
        db_path = os.path.join(tmpdir, "db.sqlite")
        with open(db_path, "wb") as f:
            f.write(dati)
        for suf, b in (siblings or {}).items():
            p = db_path + suf           # es. db.sqlite-wal / db.sqlite-shm
            with open(p, "wb") as f:
                f.write(b)
        return sqlite3.connect(db_path), [tmpdir]
    except Exception:
        shutil.rmtree(tmpdir, ignore_errors=True)
        raise


def _voce_sibling(v, suffisso):
    """Clona la 'sorgente' di una voce aggiungendo un suffisso al nome (per -wal/-shm)."""
    s = v.get("sorgente")
    if not s:
        return None
    s2 = dict(s)
    if "membro" in s2:
        s2["membro"] = s2["membro"] + suffisso
    elif "relative_path" in s2:
        s2["relative_path"] = s2["relative_path"] + suffisso
    else:
        return None
    return {"percorso": v.get("percorso", "") + suffisso, "sorgente": s2}


# ---------- individuazione dei DB noti ----------
def _e_noto(percorso):
    """Un file è 'noto' se c'è un parser per il suo basename (PARSER_DB/PARSER_FILE) o per il suo
    PERCORSO (PARSER_PERCORSO: basename generici, es. il `db` del Notification Center macOS)."""
    nome = os.path.basename(percorso or "").lower()
    return (nome in PARSER_DB or nome in PARSER_FILE
            or _parser_percorso(percorso) is not None or _parser_file_percorso(percorso) is not None)


def voci_da_inventario(percorso_inv):
    with open(percorso_inv, encoding="utf-8") as f:
        voci = [json.loads(l) for l in f]
    return [v for v in voci if v.get("sorgente") and _e_noto(v.get("percorso", ""))]


def voci_da_archivio(ctx):
    """Se l'evidenza è un archivio (zip/tar) già aperto, trova i DB noti scorrendo i membri."""
    voci = []
    if "zip" in ctx:
        nomi = ctx["zip"].namelist()
        fare = lambda n: {"percorso": n.rstrip("/"), "sorgente": {"tipo": "zip", "membro": n}}
    elif "tar" in ctx:
        nomi = ctx["tar"].getnames()
        fare = lambda n: {"percorso": n, "sorgente": {"tipo": "tar", "membro": n}}
    else:
        return voci
    for n in nomi:
        if _e_noto(n):
            voci.append(fare(n))
    return voci


def _json_safe(v):
    """Rende un valore recuperato serializzabile in JSON (i BLOB diventano un segnaposto)."""
    if isinstance(v, (bytes, bytearray)):
        return f"<blob {len(v)}B>"
    if isinstance(v, str):
        return v.replace("\x00", "")
    return v


def _record_cancellati_voce(dati, con, percorso):
    """Carva i record cancellati dai byte del DB, usando lo schema del DB vivo per attribuirli."""
    schema = {}
    try:
        for (t,) in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall():
            schema[t] = len(con.execute("SELECT name FROM pragma_table_info(?)", (t,)).fetchall())
    except sqlite3.Error as e:
        _log.debug("lettura schema per carving cancellati fallita (%s): %s", percorso, e)
    out = []
    for r in record_cancellati(dati, schema):
        out.append({"artefatto": "record_cancellato", "db": percorso, "derivato": True,
                    "cancellato": True, "tabella": r["tabella"] or r.get("candidati"),
                    "fonte_recupero": r["fonte"], "valori": [_json_safe(x) for x in r["valori"]]})
    return out


def _chiave_tel(s):
    """Chiave di join per un recapito telefonico: ultime 9 cifre (ignora prefisso/formattazione).
    None se non ci sono abbastanza cifre (evita match spuri su stringhe corte)."""
    cifre = re.sub(r"\D", "", str(s or ""))
    return cifre[-9:] if len(cifre) >= 7 else None


def arricchisci_contatti(records):
    """F9a: popola `contatto` sui record messaggio/chiamata PRIVI, usando una rubrica
    {numero|email -> nome} costruita dai record `contatto`. Join su ultime ~9 cifre o email esatta.
    Non sovrascrive un `contatto` gia' presente (es. dal join nativo del calllog Android).
    Muta i record in place e restituisce la lista."""
    rubrica_tel, rubrica_mail = {}, {}
    for m in records:
        if m.get("artefatto") == "contatto" and m.get("nome"):
            for r in (m.get("recapiti") or []):
                if "@" in str(r):
                    rubrica_mail.setdefault(str(r).strip().lower(), m["nome"])
                else:
                    k = _chiave_tel(r)
                    if k:
                        rubrica_tel.setdefault(k, m["nome"])
    if not (rubrica_tel or rubrica_mail):
        return records
    for m in records:
        if m.get("artefatto") not in ("messaggio", "chiamata") or m.get("contatto"):
            continue
        ident = m.get("numero") or m.get("interlocutore")
        if not ident:
            continue
        s = str(ident).strip().lower()
        nome = rubrica_mail.get(s) if "@" in s else None
        if nome is None:
            k = _chiave_tel(ident)
            nome = rubrica_tel.get(k) if k else None
        if nome:
            m["contatto"] = nome
    return records


def analizza(voci, ctx, cancellati=False, errori_out=None, annullato=None, max_bytes=None):
    """Per ogni DB noto: legge i byte via leggi_byte, parsa, raccoglie i record.
    Indicizza `voci` per percorso normalizzato così risolve -wal/-shm su TUTTI gli adattatori
    (E01, dfVFS, iOS in chiaro, archivi). Con `errori_out` (lista) registra i fallimenti."""
    per_path = {}
    for vv in voci:
        pp = (vv.get("percorso") or "").replace("\\", "/").lower()
        if pp:
            per_path.setdefault(pp, vv)

    out = []
    for v in voci:
        if annullato is not None and annullato():
            break
        nome = os.path.basename(v.get("percorso", "")).lower()
        fn_file = PARSER_FILE.get(nome) or _parser_file_percorso(v.get("percorso", ""))
        if fn_file:                         # file non-SQLite (config/plist/protobuf): si parsano i byte
            try:
                recs = fn_file(leggi_byte(v, ctx, max_bytes=max_bytes), v.get("percorso", ""))
                for m in recs:
                    m["db"] = v.get("percorso")
                    m["derivato"] = True
                print(f"  {v.get('percorso')}: {len(recs)} record")
                out.extend(recs)
            except Exception as e:
                _log.warning("parsing %s fallito: %s: %s", v.get("percorso"), type(e).__name__, e)
                print(f"  {v.get('percorso')}: ERRORE {type(e).__name__}: {e}")
                if errori_out is not None:
                    errori_out.append({"percorso": v.get("percorso"), "errore": f"{type(e).__name__}: {e}"})
            continue
        parser = PARSER_DB.get(nome) or _parser_percorso(v.get("percorso", ""))
        if not parser:
            continue
        siblings = {}                       # -wal/-shm affiancati: recuperano i record non consolidati
        p_norm = (v.get("percorso") or "").replace("\\", "/").lower()
        for suf in ("-wal", "-shm"):
            sv = per_path.get(p_norm + suf) or _voce_sibling(v, suf)
            if sv:
                try:
                    siblings[suf] = leggi_byte(sv, ctx, max_bytes=max_bytes)
                except Exception:
                    pass
        con, percorsi = None, []
        try:
            dati = leggi_byte(v, ctx, max_bytes=max_bytes)
            con, percorsi = apri_db(dati, siblings)
            msgs = parser(con)
            for m in msgs:
                m["db"] = v.get("percorso")
                m["derivato"] = True
            print(f"  {v.get('percorso')}: {len(msgs)} record" + (" (+wal)" if "-wal" in siblings else ""))
            out.extend(msgs)
            if cancellati:                  # record eliminati: freelist/freeblock/spazio non allocato
                rec = _record_cancellati_voce(dati, con, v.get("percorso"))
                if rec:
                    print(f"    + {len(rec)} record cancellati recuperati")
                    out.extend(rec)
        except Exception as e:
            _log.warning("parsing DB %s fallito: %s: %s", v.get("percorso"), type(e).__name__, e)
            print(f"  {v.get('percorso')}: ERRORE {type(e).__name__}: {e}")
            if errori_out is not None:
                errori_out.append({"percorso": v.get("percorso"), "errore": f"{type(e).__name__}: {e}"})
        finally:
            if con:
                con.close()
            for p in percorsi:
                if os.path.isdir(p):
                    shutil.rmtree(p, ignore_errors=True)
                elif os.path.exists(p):
                    os.unlink(p)
    arricchisci_contatti(out)       # F9a: nome del contatto su messaggi/chiamate dalla rubrica
    return out


def main():
    ap = argparse.ArgumentParser(description="Parsa i database delle app (chat/SMS) da un'evidenza mobile.")
    ap.add_argument("--inventario", help="JSONL dell'evidenza (con la 'sorgente' di ogni file)")
    ap.add_argument("--tipo", required=True, choices=["archivio", "ab", "ios_cifrato", "dfvfs"])
    ap.add_argument("--archivio", required=True, help="percorso dell'evidenza (zip/tar/.ab/dir backup)")
    ap.add_argument("--password", help="password dell'evidenza, se cifrata")
    ap.add_argument("--out", default=os.path.join(OUTPUT_DIR, "artefatti_app.jsonl"))
    ap.add_argument("--cancellati", action="store_true",
                    help="recupera anche i record eliminati (freelist/freeblock) da ogni DB SQLite")
    a = ap.parse_args()

    ctx, chiudi = apri_contesto({"tipo": a.tipo, "percorso": a.archivio, "password": a.password})
    try:
        voci = voci_da_inventario(a.inventario) if a.inventario else voci_da_archivio(ctx)
        if not voci:
            print("Nessun database di app noto trovato.")
        messaggi = analizza(voci, ctx, cancellati=a.cancellati)
    finally:
        chiudi()

    os.makedirs(OUTPUT_DIR, exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as f:
        for m in messaggi:
            f.write(json.dumps(m, ensure_ascii=False) + "\n")
    print(f"\nScritti {len(messaggi)} record in {a.out}")

    # riepilogo per tipo di artefatto
    per_tipo = {}
    for m in messaggi:
        per_tipo[m.get("artefatto", "?")] = per_tipo.get(m.get("artefatto", "?"), 0) + 1
    print("Per tipo di artefatto:", per_tipo)

    def riga(m):
        if m.get("artefatto") == "messaggio":
            verso = "io ->" if m.get("da_me") else f"{m.get('interlocutore')} ->"
            return f"{m.get('data')}  {verso}  {str(m.get('testo'))[:45]!r}"
        if m.get("artefatto") == "chiamata":
            return f"{m.get('data')}  {m.get('direzione')} {m.get('numero')} ({m.get('durata_s')}s)"
        if m.get("artefatto") == "contatto":
            return f"{m.get('nome')}  {m.get('recapiti')}"
        if m.get("artefatto") == "foto":
            return f"{m.get('data')}  {m.get('nome')}  gps={m.get('gps')}"
        if m.get("artefatto") == "account":
            return f"{m.get('tipo')}: {m.get('utente')}"
        if m.get("artefatto") == "evento":
            return f"{m.get('inizio')}  {m.get('titolo')}"
        if m.get("artefatto") == "bookmark":
            return f"{m.get('titolo')}  {m.get('url')}"
        if m.get("artefatto") == "uso_app":
            return f"ultimo {m.get('ultimo_uso')}  {m.get('processo')}"
        if m.get("artefatto") == "cronologia":
            return f"{m.get('data')}  {m.get('titolo')}  {m.get('url')}"
        if m.get("artefatto") == "download":
            dove = m.get("file") or m.get("url")
            return f"{m.get('data')}  {dove}  [{m.get('mime')}]  ({m.get('byte')} B)"
        if m.get("artefatto") == "credenziale":
            return f"{m.get('url')}  utente={m.get('utente')}  (ultimo uso {m.get('ultimo_uso')})"
        if m.get("artefatto") == "autofill":
            return f"{m.get('campo')}={m.get('valore')!r}  (x{m.get('usi')})"
        if m.get("artefatto") == "wifi":
            return f"SSID {m.get('ssid')!r}  pw={m.get('password')!r}  [{m.get('sicurezza')}]"
        if m.get("artefatto") == "bluetooth":
            return f"{m.get('dispositivo')!r}  {m.get('mac')}  tipo={m.get('tipo')}"
        if m.get("artefatto") == "posizione":
            g = m.get("gps") or {}
            return f"{m.get('data')}  {g.get('lat')},{g.get('lon')}  (acc {m.get('accuratezza_m')}m)"
        if m.get("artefatto") == "visita":
            g = m.get("gps") or {}
            return f"{m.get('entrata')} -> {m.get('uscita')}  {g.get('lat')},{g.get('lon')}  [{m.get('fonte')}]"
        if m.get("artefatto") == "posizione_significativa":
            g = m.get("gps") or {}
            return f"{g.get('lat')},{g.get('lon')}  tipo={m.get('tipo_luogo')}  {m.get('n_punti')} punti  (dal {m.get('data')})"
        if m.get("artefatto") == "sessione_app":
            return f"{m.get('inizio')}  {m.get('app')}  ({m.get('durata_s')}s)  [{m.get('sistema')}]"
        if m.get("artefatto") == "dispositivo":
            return f"{m.get('data')}  dispositivo {m.get('evento')}  [{m.get('sistema')}]"
        if m.get("artefatto") == "allenamento":
            return f"{m.get('inizio')}  {m.get('tipo')} ({m.get('luogo')})  {m.get('durata_min')}min  {m.get('distanza_km')}km"
        if m.get("artefatto") == "record_cancellato":
            testi = [x for x in (m.get("valori") or []) if isinstance(x, str) and x.strip()]
            return f"[canc:{m.get('fonte_recupero')}] {m.get('tabella')}: {testi[:4]}"
        return str(m)

    for tipo in per_tipo:
        print(f"  [{tipo}] (esempi):")
        for m in [x for x in messaggi if x.get("artefatto") == tipo][:3]:
            print("    " + riga(m))


if __name__ == "__main__":
    main()
