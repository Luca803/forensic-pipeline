'''
Motore OCR pluggable (`media_readers/ocr_motori.py`): interfaccia, selezione/fallback, Tesseract.
Test senza GPU/EasyOCR (quelli reali su GPU stanno in coda, con skip se la libreria manca).
'''
import io

import pytest
from PIL import Image, ImageDraw, ImageFont

from app.motore import _percorsi

_percorsi.aggiungi_src()
import ocr_motori  # noqa: E402


def _png_con_testo(testo):
    """Immagine bianca con `testo` nero grande (font truetype se c'è, per OCR affidabile)."""
    img = Image.new("RGB", (480, 120), "white")
    d = ImageDraw.Draw(img)
    font = None
    for p in ("/usr/share/fonts/TTF/DejaVuSans.ttf",
              "/usr/share/fonts/dejavu/DejaVuSans.ttf",
              "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"):
        try:
            font = ImageFont.truetype(p, 64)
            break
        except OSError:
            continue
    d.text((20, 20), testo, fill="black", font=font or ImageFont.load_default())
    return img, font is not None


def test_default_e_tesseract():
    m = ocr_motori.motore_ocr()
    assert m.nome == "tesseract" and m.gpu is False and m.concorrenza is None


def test_fallback_a_tesseract_se_easyocr_assente(monkeypatch):
    monkeypatch.setattr(ocr_motori.EasyOCROCR, "disponibile", lambda self: False)
    assert ocr_motori.motore_ocr("easyocr").nome == "tesseract"


def test_nome_ignoto_fallback():
    assert ocr_motori.motore_ocr("boh").nome == "tesseract"


def test_motori_disponibili_contiene_tesseract():
    assert "tesseract" in ocr_motori.motori_disponibili()


def test_lingue_easyocr_mappa_e_default():
    assert ocr_motori.EasyOCROCR._lingue("ita+eng") == ["it", "en"]
    assert ocr_motori.EasyOCROCR._lingue("xyz") == ["en"]


def test_tesseract_immagine_vuota_non_crasha():
    if not ocr_motori.TesseractOCR().disponibile():
        pytest.skip("tesseract di sistema assente")
    out = ocr_motori.TesseractOCR().riconosci(Image.new("RGB", (100, 40), "white"), "eng")
    assert out == {"testo": "", "conf": None}


def test_tesseract_riconosce_testo():
    if not ocr_motori.TesseractOCR().disponibile():
        pytest.skip("tesseract di sistema assente")
    img, ok_font = _png_con_testo("FORENSE")
    if not ok_font:
        pytest.skip("nessun font truetype per un OCR affidabile")
    out = ocr_motori.TesseractOCR().riconosci(img, "eng")
    assert "FORENSE" in out["testo"].upper()
    assert out["conf"] is None or 0.0 <= out["conf"] <= 1.0


# ---------- Task 2: interpreta_una usa il motore selezionato ----------
def test_interpreta_una_usa_il_motore_passato():
    import interpreta_media

    class _Finto:
        def riconosci(self, img, lang):
            return {"testo": "CIAO", "conf": 0.9}

    buf = io.BytesIO()
    Image.new("RGB", (40, 20), "white").save(buf, "PNG")
    rec = interpreta_media.interpreta_una(buf.getvalue(), "id1", "image/png", False, "eng", {},
                                          ocr_motore=_Finto())
    assert rec["ocr"] == {"testo": "CIAO", "conf": 0.9}


# ---------- Task 5: EasyOCR reale sulla GPU (skip se non installato) ----------
def _easyocr_installato():
    import importlib.util
    return importlib.util.find_spec("easyocr") is not None


def test_easyocr_reale_su_gpu():
    if not _easyocr_installato():
        pytest.skip("easyocr non installato")
    import torch
    m = ocr_motori.EasyOCROCR()
    assert m.disponibile() is True
    assert m.gpu == torch.cuda.is_available()
    img, ok_font = _png_con_testo("FORENSE")
    if not ok_font:
        pytest.skip("nessun font truetype per un OCR affidabile")
    out = m.riconosci(img, "ita+eng")
    assert "FORENSE" in out["testo"].upper()
    assert out["conf"] is None or 0.0 <= out["conf"] <= 1.0


def test_easyocr_immagine_vuota_non_crasha():
    if not _easyocr_installato():
        pytest.skip("easyocr non installato")
    out = ocr_motori.EasyOCROCR().riconosci(Image.new("RGB", (100, 40), "white"), "eng")
    assert out["testo"] == "" and out["conf"] is None


def test_easyocr_riconosci_errore_non_propaga(monkeypatch):
    """Simmetria con Tesseract: se readtext solleva, riconosci degrada a {"testo":"","conf":None,
    "errore":...} invece di propagare (così interpreta_una conserva EXIF/pHash)."""
    import importlib.util
    if importlib.util.find_spec("numpy") is None:
        pytest.skip("numpy non disponibile")
    m = ocr_motori.EasyOCROCR()

    class _ReaderRotto:
        def readtext(self, *a, **k):
            raise RuntimeError("boom")

    monkeypatch.setattr(m, "_get_reader", lambda langs: _ReaderRotto())
    out = m.riconosci(Image.new("RGB", (40, 20), "white"), "eng")
    assert out["testo"] == "" and out["conf"] is None and "errore" in out
