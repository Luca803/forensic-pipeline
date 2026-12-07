"""
Test del parser Biome iOS (stream SEGB v1, `.../Biome/streams/*/<Cat>/local/<num>`).
Il builder sintetico costruisce i file nel FORMATO SEGB v1 reale (da ccl-segb, MIT):
header 56B con magic 'SEGB' a offset 52, record `<iiddIi` (len/stato/2 ts Cocoa/CRC/unk),
payload protobuf, allineamento a 8. Validato una-tantum su stream reali (FFS iOS 16 Hickman).
"""
import struct
import zlib
from app.motore import _percorsi
_percorsi.aggiungi_src()
import parsing_app  # noqa: E402


# --- mini-encoder protobuf (wire format) ------------------------------------------------------
def _varint(n):
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        out.append(b | (0x80 if n else 0))
        if not n:
            return bytes(out)


def _pb(num, s):                                   # campo length-delimited (stringa)
    return _varint((num << 3) | 2) + _varint(len(s)) + s


# --- builder SEGB v1 --------------------------------------------------------------------------
def _rec(state, payload, t=0.0):
    hdr = struct.pack("<iiddIi", len(payload), state, t, t, zlib.crc32(payload) & 0xFFFFFFFF, 0)
    body = hdr + payload
    return body + b"\x00" * ((-len(body)) % 8)     # allineamento a 8 (gli offset partono da 56, multiplo di 8)


def _segb(records):
    body = b"".join(records)
    eod = 56 + len(body)
    return struct.pack("<I", eod) + b"\x00" * 48 + b"SEGB" + body + b"\x00" * 64  # magic a off 52 + coda zeri


BIOME = "filesystem2/mobile/Library/Biome/streams/public/AppIntent/local/727127285832872"


def test_parse_biome_scritto_con_bundle():
    payload = _pb(2, b"com.toyopagroup.picaboo") + _pb(3, b"intent")
    recs = parsing_app.parse_biome_stream(_segb([_rec(1, payload, t=727127507.2)]), BIOME)
    assert len(recs) == 1
    r = recs[0]
    assert r["artefatto"] == "evento_biome"
    assert r["categoria_biome"] == "AppIntent"      # dal percorso (segmento prima di 'local')
    assert r["stato"] == "scritto"                  # EntryState 1
    assert r["app"] == "com.toyopagroup.picaboo"    # bundle id riconosciuto nel payload
    assert "intent" in (r["testo"] or "")           # stringhe leggibili dal protobuf
    assert r["data"] == parsing_app.coredata_to_iso(727127507.2)


def test_parse_biome_cancellato_payload_azzerato():
    recs = parsing_app.parse_biome_stream(_segb([_rec(3, b"\x00" * 64, t=727120000.0)]), BIOME)
    assert len(recs) == 1
    assert recs[0]["stato"] == "cancellato"         # EntryState 3: il FATTO resta anche se il payload è wipato
    assert not recs[0]["testo"]
    assert recs[0]["data"] == parsing_app.coredata_to_iso(727120000.0)


def test_parse_biome_piu_record_in_ordine():
    blob = _segb([_rec(1, _pb(1, b"+19198887386")), _rec(1, _pb(1, b"+15551234567"))])
    recs = parsing_app.parse_biome_stream(blob, "x/Biome/streams/public/FindMyLocationChange/local/1")
    assert [r["categoria_biome"] for r in recs] == ["FindMyLocationChange"] * 2
    assert "+19198887386" in recs[0]["testo"] and "+15551234567" in recs[1]["testo"]


def test_detection_e_routing(tmp_path):
    blob = _segb([_rec(1, _pb(2, b"com.test.app"))])
    f = tmp_path / "Biome" / "streams" / "public" / "AppLaunch" / "local" / "727000000000000"
    f.parent.mkdir(parents=True)
    f.write_bytes(blob)
    assert parsing_app._e_noto(str(f))                              # nome numerico sotto Biome/streams
    assert not parsing_app._e_noto(str(f.parent.parent / "metadata"))   # 'metadata' NON è uno stream
    voce = {"percorso": str(f), "sorgente": {"tipo": "file", "path": str(f)}}
    recs = parsing_app.analizza([voce], {})
    assert any(x["artefatto"] == "evento_biome" and x["app"] == "com.test.app" for x in recs)


def test_non_segb_nessun_crash():
    assert parsing_app.parse_biome_stream(b"non e' un file SEGB", BIOME) == []
    assert parsing_app.parse_biome_stream(b"\xff" * 200, BIOME) == []
