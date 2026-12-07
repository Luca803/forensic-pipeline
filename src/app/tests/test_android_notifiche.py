"""
Test del parser delle notifiche Android (Notification History, Android 11+).
I file `notification_history/history/*` sono protobuf `NotificationHistoryProto` (schema AOSP).
Il builder sintetico li costruisce nel WIRE FORMAT protobuf reale (standard), coi numeri di campo AOSP.
"""
from app.motore import _percorsi
_percorsi.aggiungi_src()
import parsing_app  # noqa: E402


# --- mini-encoder protobuf (wire format standard) per i test ------------------------------------
def _varint(n):
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        out.append(b | (0x80 if n else 0))
        if not n:
            return bytes(out)


def _campo(num, wire, val):
    tag = _varint((num << 3) | wire)
    if wire == 0:                       # varint
        return tag + _varint(val)
    return tag + _varint(len(val)) + val  # wire 2 (length-delimited)


def _notifica(package=None, package_index=None, title="", text="", posted=0):
    b = b""
    if package is not None:
        b += _campo(1, 2, package.encode())
    if package_index is not None:
        b += _campo(2, 0, package_index)
    b += _campo(10, 2, title.encode()) + _campo(11, 2, text.encode()) + _campo(9, 0, posted)
    return b


def _history(notifiche, pool=None):
    blob = _campo(2, 0, 1)                                   # major_version
    if pool:
        sp = b"".join(_campo(2, 2, s.encode()) for s in pool)
        blob += _campo(1, 2, sp)                            # string_pool
    for n in notifiche:
        blob += _campo(3, 2, n)                             # repeated notification
    return blob


def test_parse_notification_history():
    posted = 1700000000000
    blob = _history([_notifica(package="com.whatsapp", title="Mario Rossi",
                               text="Ci vediamo alle 20", posted=posted)])
    recs = parsing_app.parse_notification_history(
        blob, "/data/system_ce/0/notification_history/history/1700000000000")
    assert len(recs) == 1
    r = recs[0]
    assert r["artefatto"] == "notifica"
    assert r["app"] == "com.whatsapp"
    assert r["titolo"] == "Mario Rossi"
    assert r["testo"] == "Ci vediamo alle 20"
    assert r["data"] == parsing_app.ms_to_iso(posted)


def test_package_via_stringpool():
    # package_index (campo 2) risolto contro lo string_pool (1-based)
    blob = _history([_notifica(package_index=1, title="Titolo", text="Corpo", posted=1700000000000)],
                    pool=["com.telegram.messenger"])
    recs = parsing_app.parse_notification_history(blob, "/x/notification_history/history/1")
    assert recs[0]["app"] == "com.telegram.messenger"


def test_detection_e_routing(tmp_path):
    blob = _history([_notifica(package="com.app", title="T", text="B", posted=1700000000000)])
    f = tmp_path / "notification_history" / "history" / "1700000000000"
    f.parent.mkdir(parents=True)
    f.write_bytes(blob)
    assert parsing_app._e_noto(str(f))      # riconosciuto per cartella (nome file = timestamp)
    voce = {"percorso": "/data/system_ce/0/notification_history/history/1700000000000",
            "sorgente": {"tipo": "file", "path": str(f)}}
    recs = parsing_app.analizza([voce], {})
    assert any(x["artefatto"] == "notifica" and x["app"] == "com.app" for x in recs)


def test_protobuf_malformato_nessun_crash():
    recs = parsing_app.parse_notification_history(b"\xff\xff dati a caso",
                                                  "/x/notification_history/history/1")
    assert isinstance(recs, list)
