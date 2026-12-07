"""
Test del parser delle notifiche Windows (`wpndatabase.db`, WNS/Action Center).
Costruisce un DB SINTETICO in SCHEMA REALE (tabelle Notification + NotificationHandler) con payload
toast XML e FILETIME noti, e verifica che `parse_wpndatabase` recuperi app/titolo/testo/data.
"""
import datetime
import sqlite3

from app.motore import _percorsi
_percorsi.aggiungi_src()
import parsing_app  # noqa: E402
from app.motore.modello import Evidenza, Voce  # noqa: E402
from app.motore.estrattori import estrattore  # noqa: E402

_EPOCH_1601 = datetime.datetime(1601, 1, 1, tzinfo=datetime.timezone.utc)


def _filetime(dt):
    """datetime UTC -> Windows FILETIME (100 ns dal 1601)."""
    return int((dt - _EPOCH_1601).total_seconds() * 10_000_000)


_TOAST = (
    b'<toast launch="chat?id=42"><visual><binding template="ToastGeneric">'
    b'<text>Mario Rossi</text><text>Ci vediamo alle 20 al solito posto</text>'
    b'</binding></visual></toast>'
)


def _crea_wpndatabase(con, notifiche):
    con.execute('CREATE TABLE NotificationHandler ("RecordId" INTEGER PRIMARY KEY, "PrimaryId" TEXT)')
    con.execute('CREATE TABLE Notification ("Order" INTEGER PRIMARY KEY, "HandlerId" INTEGER, '
                '"Type" TEXT, "Payload" BLOB, "PayloadType" TEXT, "ArrivalTime" INTEGER)')
    for i, n in enumerate(notifiche, 1):
        if n.get("primary_id") is not None:
            con.execute('INSERT OR IGNORE INTO NotificationHandler ("RecordId", "PrimaryId") '
                        'VALUES (?, ?)', (n["handler_id"], n["primary_id"]))
        con.execute('INSERT INTO Notification ("Order", "HandlerId", "Type", "Payload", '
                    '"PayloadType", "ArrivalTime") VALUES (?, ?, ?, ?, ?, ?)',
                    (i, n.get("handler_id"), n.get("type", "toast"), n["payload"],
                     n.get("payload_type", "xml"), n["arrival"]))
    con.commit()


def _con(notifiche):
    con = sqlite3.connect(":memory:")
    _crea_wpndatabase(con, notifiche)
    return con


def test_filetime_to_iso():
    dt = datetime.datetime(2024, 1, 15, 12, 0, 0, tzinfo=datetime.timezone.utc)
    assert parsing_app.filetime_to_iso(_filetime(dt)) == "2024-01-15T12:00:00Z"
    assert parsing_app.filetime_to_iso(0) is None


def test_parse_wpndatabase():
    dt = datetime.datetime(2024, 1, 15, 12, 0, 0, tzinfo=datetime.timezone.utc)
    con = _con([{"handler_id": 1, "primary_id": "WhatsApp_AUMID", "payload": _TOAST,
                 "arrival": _filetime(dt)}])
    recs = parsing_app.parse_wpndatabase(con)
    assert len(recs) == 1
    r = recs[0]
    assert r["artefatto"] == "notifica"
    assert r["app"] == "WhatsApp_AUMID"
    assert r["titolo"] == "Mario Rossi"
    assert r["testo"] == "Ci vediamo alle 20 al solito posto"
    assert r["data"] == "2024-01-15T12:00:00Z"
    assert r["launch"] == "chat?id=42"


def test_payload_non_xml_nessun_crash():
    con = _con([{"handler_id": 1, "primary_id": "App", "type": "badge", "payload": b"5",
                 "payload_type": "badge",
                 "arrival": _filetime(datetime.datetime(2024, 1, 1, tzinfo=datetime.timezone.utc))}])
    recs = parsing_app.parse_wpndatabase(con)
    assert len(recs) == 1
    assert recs[0]["app"] == "App"
    assert recs[0]["tipo"] == "badge"
    assert not recs[0]["testo"]


def test_handler_mancante_app_nulla():
    con = _con([{"handler_id": 99, "primary_id": None, "payload": _TOAST,
                 "arrival": _filetime(datetime.datetime(2024, 1, 1, tzinfo=datetime.timezone.utc))}])
    recs = parsing_app.parse_wpndatabase(con)
    assert recs[0]["app"] is None
    assert recs[0]["titolo"] == "Mario Rossi"


def test_wpndatabase_e_noto():
    # il basename e' nel registro -> db_app lo intercetta su qualunque evidenza
    assert parsing_app._e_noto("wpndatabase.db")


def test_categoria_notifiche():
    # le notifiche hanno una categoria UI propria (niente bucket "Altro")
    from app.ui import stato
    assert stato.categoria_di("notifica") == "notifiche"
    assert "notifiche" in stato.ETICHETTE_CATEGORIA


def test_wpndatabase_l2_recupera_notifica_eliminata(tmp_path):
    """L2 (riuso della macchina generica `cancellati`): una notifica ELIMINATA da un wpndatabase.db
    si recupera dalle pagine libere, col testo del messaggio (nel payload toast) ancora dentro."""
    db = tmp_path / "wpndatabase.db"
    con = sqlite3.connect(db)
    con.execute("PRAGMA secure_delete=OFF")
    con.execute('CREATE TABLE Notification ("Order" INTEGER PRIMARY KEY, "HandlerId" INTEGER, '
                '"Type" TEXT, "Payload" BLOB, "PayloadType" TEXT, "ArrivalTime" INTEGER)')
    for i in range(1000):
        p = (f'<toast><visual><binding template="ToastGeneric"><text>WhatsApp</text>'
             f'<text>notifica eliminata numero {i} con testo lungo per riempire la pagina del db</text>'
             f'</binding></visual></toast>').encode()
        con.execute('INSERT INTO Notification ("Order","HandlerId","Type","Payload","PayloadType",'
                    '"ArrivalTime") VALUES (?,?,?,?,?,?)', (i + 1, 1, "toast", p, "xml", 0))
    con.commit()
    con.execute('DELETE FROM Notification WHERE "Order" < 950')   # libera pagine intere
    con.commit()
    con.close()
    ev = Evidenza(id="E1", percorso=str(tmp_path), formato="?", adattatore="?")
    voce = Voce(id="E1:wpndatabase.db", evidenza_id="E1", percorso=str(db), tipo="file",
                sorgente={"tipo": "file", "path": str(db)})
    recs = list(estrattore("cancellati").estrai([voce], {}, ev))
    blob = " ".join(repr(r.dati) for r in recs)
    assert "notifica eliminata numero" in blob   # il testo sopravvive alla cancellazione
