"""
Anteprima HEIC nel browser (F1). I browser non renderizzano HEIC/HEIF: l'endpoint /file transcodifica
quei formati in JPEG via `_anteprima_web` (pi-heif + Pillow). Gli altri formati passano invariati; se la
decodifica fallisce si restituisce l'originale (la UI mostra il fallback 'anteprima non disponibile').
"""
import base64

import pytest

from app.api.server import _anteprima_web

try:
    import pi_heif  # noqa: F401
    _HAS_HEIF = True
except Exception:
    _HAS_HEIF = False

_HEIC_B64 = (
    "AAAAHGZ0eXBoZWljAAAAAG1pZjFoZWljbWlhZgAAAXxtZXRhAAAAAAAAACFoZGxyAAAAAAAAAABwaWN0"
    "AAAAAAAAAAAAAAAAAAAAACJpbG9jAAAAAERAAAEAAQAAAAABoAABAAAAAAAAACoAAAAjaWluZgAAAAAA"
    "AQAAABVpbmZlAgAAAAABAABodmMxAAAAAA5waXRtAAAAAAABAAAA/GlwcnAAAADcaXBjbwAAAHVodmND"
    "AQNwAAAAkAAAAAAAHvAA/P34+AAADwNgAAEAGEABDAH//wNwAAADAJAAAAMAAAMAHroCQGEAAQApQgEB"
    "A3AAAAMAkAAAAwAAAwAeoCCBBZbqrprm4CGgwIAAAAyAAAADAIRiAAEABkQBwXPBiQAAABNjb2xybmNs"
    "eAABAA0ABoAAAAAUaXNwZQAAAAAAAABAAAAAQAAAAChjbGFwAAAACAAAAAEAAAAIAAAAAf///8gAAAAC"
    "////yAAAAAIAAAAQcGl4aQAAAAADCAgIAAAAGGlwbWEAAAAAAAAAAQABBYECAwWEAAAAMm1kYXQAAAAm"
    "KAGvUhXlJOb86r//o6v66Q3gtMiVHoCkSlstqoCWWm6rUItLbLM="
)


def test_non_heic_passa_invariato():
    data, mime = _anteprima_web(b"\x89PNG\r\n\x1a\n", "image/png")
    assert mime == "image/png" and data == b"\x89PNG\r\n\x1a\n"


def test_heic_corrotto_torna_originale_senza_crash():
    rubbish = b"non e' un heic valido"
    out, mime = _anteprima_web(rubbish, "image/heic")
    assert out == rubbish and mime == "image/heic"


@pytest.mark.skipif(not _HAS_HEIF, reason="pi-heif non installato (ricostruisci l'immagine)")
def test_heic_transcodificato_in_jpeg():
    out, mime = _anteprima_web(base64.b64decode(_HEIC_B64), "image/heic")
    assert mime == "image/jpeg"
    assert out[:3] == b"\xff\xd8\xff"       # magic JPEG
