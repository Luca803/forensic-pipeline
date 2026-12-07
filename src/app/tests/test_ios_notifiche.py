"""
Test del parser delle notifiche iOS consegnate (`DeliveredNotifications.plist`).
Il file e' un NSKeyedArchiver: il builder sintetico costruisce i `$objects` con le stringhe
referenziate via UID (come il formato reale), un dict-notifica per voce.
"""
import plistlib

from app.motore import _percorsi
_percorsi.aggiungi_src()
import parsing_app  # noqa: E402


def _keyed_archive(notifiche):
    objects = ["$null"]

    def add(v):
        objects.append(v)
        return plistlib.UID(len(objects) - 1)

    tops = [add({k: add(v) for k, v in n.items()}) for n in notifiche]
    return plistlib.dumps(
        {"$version": 100000, "$archiver": "NSKeyedArchiver",
         "$top": {"root": tops[0]}, "$objects": objects},
        fmt=plistlib.FMT_BINARY,
    )


def test_parse_delivered_notifications():
    blob = _keyed_archive([{
        "AppNotificationMessage": "Ci vediamo alle 20",
        "CommunicationContextDisplayName": "Mario Rossi",
        "AppNotificationTitle": "Messaggi",
        "AppNotificationCreationDate": 726000000.0,
    }])
    percorso = ("/private/var/mobile/Library/UserNotifications/com.apple.MobileSMS/"
                "DeliveredNotifications.plist")
    recs = parsing_app.parse_delivered_notifications(blob, percorso)
    assert len(recs) == 1
    r = recs[0]
    assert r["artefatto"] == "notifica"
    assert r["app"] == "com.apple.MobileSMS"
    assert r["testo"] == "Ci vediamo alle 20"
    assert r["mittente"] == "Mario Rossi"
    assert r["data"] == parsing_app.coredata_to_iso(726000000.0)


def test_delivered_notifications_e_noto_e_routing(tmp_path):
    # basename fisso -> PARSER_FILE; analizza passa il percorso -> app = nome cartella
    blob = _keyed_archive([{"AppNotificationMessage": "ciao",
                            "CommunicationContextDisplayName": "Anna"}])
    f = tmp_path / "com.whatsapp" / "DeliveredNotifications.plist"
    f.parent.mkdir(parents=True)
    f.write_bytes(blob)
    assert parsing_app._e_noto(str(f))
    voce = {"percorso": "/x/UserNotifications/com.whatsapp/DeliveredNotifications.plist",
            "sorgente": {"tipo": "file", "path": str(f)}}
    recs = parsing_app.analizza([voce], {})
    notif = [x for x in recs if x["artefatto"] == "notifica"]
    assert len(notif) == 1
    assert notif[0]["app"] == "com.whatsapp"
    assert notif[0]["testo"] == "ciao"
    assert notif[0]["mittente"] == "Anna"


def test_plist_malformato_nessun_crash():
    recs = parsing_app.parse_delivered_notifications(b"non e' un plist",
                                                     "/x/app/DeliveredNotifications.plist")
    assert recs == []
