'''
F1 (parte sicura) - Pre-filtro media per FIRMA (libmagic sui byte), nessuna dipendenza nuova.

L'estrattore media seleziona per `categoria=="immagine"`, dedotta dall'ESTENSIONE: un file
non-immagine con estensione d'immagine (cache/thumbnail) entra comunque e viene dato a
`Image.open`. Qui, prima di decodificare, si guarda la FIRMA: se i byte sono con certezza un
NON-immagine, si instrada sul canale benigno `saltato` (come la F3) senza tentare `Image.open`
(più veloce, più preciso, e non si danno byte ostili ai parser di Pillow). La firma INCERTA
(octet-stream) o d'immagine passa comunque alla decodifica: nessuna perdita di recall.

La decodifica HEIC vera e propria è una questione separata (dipendenza/licenza) e non è qui.
'''
import io

from app.motore import _percorsi

_percorsi.aggiungi_src()
import interpreta_media  # noqa: E402
from interpreta_media import _firma_non_immagine, interpreta_una  # noqa: E402


def _png_1x1():
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (1, 1)).save(buf, "PNG")
    return buf.getvalue()


_PDF = b"%PDF-1.5\n%\xe2\xe3\xcf\xd3\n1 0 obj<<>>endobj\n" + b"\n" * 40
_ZIP = b"PK\x03\x04" + b"\x00" * 60


def test_firma_riconosce_non_immagini_note():
    assert _firma_non_immagine(_PDF)            # documento -> mime rilevato
    assert _firma_non_immagine(_ZIP)            # contenitore -> mime rilevato


def test_firma_lascia_passare_una_vera_immagine():
    assert _firma_non_immagine(_png_1x1()) is None


def test_firma_incerta_octetstream_passa_alla_decodifica():
    # byte opachi: libmagic non identifica -> NON si pre-filtra (si prova comunque Image.open)
    assert _firma_non_immagine(bytes(range(16)) * 8) is None


def test_interpreta_una_prefiltra_file_non_immagine():
    rec = interpreta_una(_PDF, "cache/x.jpg", "image/jpeg", False, "eng",
                         {"script": "test"}, usa_ocr=False)
    assert rec.get("saltato")                   # canale benigno
    assert not rec.get("errore")                # NON un errore
    assert "phash" not in rec                   # non ha tentato la decodifica


def test_interpreta_una_decodifica_una_vera_immagine():
    rec = interpreta_una(_png_1x1(), "foto.png", "image/png", False, "eng",
                         {"script": "test"}, usa_ocr=False)
    assert not rec.get("saltato") and not rec.get("errore")
    assert "phash" in rec                        # l'immagine vera viene decodificata
