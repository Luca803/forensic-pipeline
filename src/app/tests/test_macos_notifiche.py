"""
Test del parser delle notifiche macOS (Notification Center, schema moderno `db2/db`).
Costruisce un DB SINTETICO a SCHEMA REALE (tabelle `app` + `record`, con `record.data` = binary
plist) e verifica il parse, la detection PER PERCORSO (il file si chiama solo `db`) e l'L2.
"""
import datetime
import plistlib
import sqlite3

from app.motore import _percorsi
_percorsi.aggiungi_src()
import parsing_app  # noqa: E402
from app.motore.modello import Evidenza, Voce  # noqa: E402
from app.motore.estrattori import estrattore  # noqa: E402

_NC_PATH = "/private/var/folders/ab/cd12345/0/com.apple.notificationcenter/db2/db"
_SEQUOIA_PATH = "/Users/mario/Library/Group Containers/group.com.apple.usernoted/db2/db"


def _bplist(titolo, sottotitolo, corpo):
    return plistlib.dumps(
        {"app": "com.whatsapp", "req": {"titl": titolo, "subt": sottotitolo, "body": corpo}},
        fmt=plistlib.FMT_BINARY,
    )


def _crea_nc(con, records):
    con.execute("CREATE TABLE app (app_id INTEGER PRIMARY KEY, identifier TEXT)")
    con.execute("CREATE TABLE record (rec_id INTEGER PRIMARY KEY, app_id INTEGER, uuid TEXT, "
                "data BLOB, delivered_date REAL, presented INTEGER)")
    visti = set()
    for r in records:
        aid = r["app_id"]
        if aid not in visti:
            con.execute("INSERT INTO app VALUES (?, ?)", (aid, r.get("identifier", "")))
            visti.add(aid)
        con.execute("INSERT INTO record (app_id, data, delivered_date, presented) VALUES (?, ?, ?, ?)",
                    (aid, r["data"], r.get("delivered_date", 0), r.get("presented", 0)))
    con.commit()


def test_parse_macos_notifiche():
    con = sqlite3.connect(":memory:")
    _crea_nc(con, [{"app_id": 1, "identifier": "com.whatsapp",
                    "data": _bplist("Mario Rossi", "chat", "Ci vediamo alle 20"),
                    "delivered_date": 726000000.0, "presented": 1}])
    recs = parsing_app.parse_macos_notifiche(con)
    assert len(recs) == 1
    r = recs[0]
    assert r["artefatto"] == "notifica"
    assert r["app"] == "com.whatsapp"
    assert r["titolo"] == "Mario Rossi"
    assert r["sottotitolo"] == "chat"
    assert r["testo"] == "Ci vediamo alle 20"
    assert r["data"] == parsing_app.coredata_to_iso(726000000.0)
    assert r["presentata"] is True


def test_detection_per_percorso():
    assert parsing_app._e_noto(_NC_PATH)            # NC macOS riconosciuto per percorso
    assert parsing_app._e_noto(_SEQUOIA_PATH)       # path di Sequoia (Group Containers)
    assert not parsing_app._e_noto("/qualcosa/db")  # un 'db' qualunque NON basta
    assert parsing_app._e_noto("/x/chat.db")        # il match per basename funziona ancora


def test_bplist_malformato_nessun_crash():
    con = sqlite3.connect(":memory:")
    _crea_nc(con, [{"app_id": 1, "identifier": "app", "data": b"non e' un plist",
                    "delivered_date": 0, "presented": 0}])
    recs = parsing_app.parse_macos_notifiche(con)
    assert len(recs) == 1
    assert recs[0]["app"] == "app"
    assert recs[0]["testo"] is None


def test_analizza_instrada_nc_per_percorso(tmp_path):
    db = tmp_path / "db"
    con = sqlite3.connect(db)
    _crea_nc(con, [{"app_id": 1, "identifier": "com.telegram",
                    "data": _bplist("Anna", "", "a che ora?"), "delivered_date": 726000000.0}])
    con.close()
    voce = {"percorso": _NC_PATH, "sorgente": {"tipo": "file", "path": str(db)}}
    recs = parsing_app.analizza([voce], {})
    assert any(r["artefatto"] == "notifica" and r.get("testo") == "a che ora?" for r in recs)


def test_macos_nc_l2_recupera_notifica_eliminata(tmp_path):
    db = tmp_path / "db"   # basename generico, come il vero Notification Center
    con = sqlite3.connect(db)
    con.execute("PRAGMA secure_delete=OFF")
    _crea_nc(con, [{"app_id": 1, "identifier": "com.whatsapp",
                    "data": _bplist("WhatsApp", "",
                                    f"notifica eliminata numero {i} testo lungo per riempire la pagina")}
                   for i in range(1000)])
    con.execute("DELETE FROM record WHERE rec_id < 950")
    con.commit()
    con.close()
    ev = Evidenza(id="E1", percorso=str(tmp_path), formato="?", adattatore="?")
    voce = Voce(id="E1:db", evidenza_id="E1", percorso=str(db), tipo="file",
                sorgente={"tipo": "file", "path": str(db)}, mime="application/x-sqlite3")
    recs = list(estrattore("cancellati").estrai([voce], {}, ev))
    blob = " ".join(repr(r.dati) for r in recs)
    assert "notifica eliminata numero" in blob   # il testo (nel bplist) sopravvive alla cancellazione
