'''
F1 - Decodifica HEIC via pi-heif (LGPLv3, SOLO-decoder: libheif + libde265, entrambi LGPL;
nessun encoder x265/GPL perche' un tool forense legge soltanto). Le foto .heic di iOS senza
un decoder HEIF fallivano e finivano su 'saltato'; registrando l'opener di pi-heif passano da
`Image.open` come ogni altra immagine e si recuperano EXIF/pHash.

Il fixture `_HEIC_B64` e' un HEIC minimo 8x8 (458 byte) generato una tantum per il test.
'''
import base64
import io

import pytest
from PIL import Image

from app.motore import _percorsi

_percorsi.aggiungi_src()
import interpreta_media  # noqa: E402
from interpreta_media import interpreta_una, _firma_non_immagine  # noqa: E402

# La disponibilità di pi-heif è un fatto dell'AMBIENTE, non una regressione del codice: dove il
# decoder manca (es. immagine non ancora ricostruita) i test di decodifica saltano; dove c'è, girano.
_needs_heif = pytest.mark.skipif(not interpreta_media._HEIF_OK,
                                 reason="pi-heif non installato (ricostruisci l'immagine Docker)")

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


def _heic():
    return base64.b64decode(_HEIC_B64)


@_needs_heif
def test_opener_heif_registrato():
    assert interpreta_media._HEIF_OK is True
    assert ".heic" in Image.registered_extensions()


def test_prefiltro_lascia_passare_heic():
    # la FIRMA dell'HEIC e' image/heic -> categoria 'immagine' -> NON pre-filtrata (arriva a Image.open).
    # Non dipende dal decoder: va verificato SEMPRE (garantisce che l'HEIC non venga scartato a monte).
    assert _firma_non_immagine(_heic()) is None


@_needs_heif
def test_pillow_decodifica_heic():
    with Image.open(io.BytesIO(_heic())) as im:
        im.load()
        assert im.format == "HEIF"
        assert im.size == (8, 8)


@_needs_heif
def test_interpreta_una_legge_heic():
    rec = interpreta_una(_heic(), "foto.heic", "image/heic", False, "eng",
                         {"script": "test"}, usa_ocr=False)
    assert not rec.get("saltato") and not rec.get("errore")
    assert "phash" in rec                     # l'HEIC viene decodificata -> record 'media', non 'saltato'
