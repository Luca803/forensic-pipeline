'''
Motore OCR pluggable per l'estrattore `media`. Un'unica interfaccia, più implementazioni:
- `TesseractOCR` (CPU, default, sempre): `pytesseract` sul binario di sistema;
- `EasyOCROCR` (GPU via CUDA, opzionale): `easyocr` con un `Reader` riusato (crearlo è costoso).

`interpreta_media` e l'app chiedono il testo al motore scelto, senza sapere quale sia.
`motore_ocr(nome)` seleziona con FALLBACK a Tesseract (nome ignoto o EasyOCR non installato);
`motori_disponibili()` dice alla UI quali offrire. Import pesanti (easyocr/torch/numpy) sono LAZY:
questo modulo si importa anche su una macchina con solo Tesseract.
'''
import os

# mappa dei codici lingua Tesseract -> ISO-639-1 di EasyOCR
_LANG_MAP = {"ita": "it", "eng": "en", "deu": "de", "fra": "fr", "spa": "es",
             "por": "pt", "nld": "nl", "rus": "ru"}


class MotoreOCR:
    """Interfaccia comune. `riconosci` ritorna {"testo": str, "conf": float|None in 0..1}."""
    nome = ""
    gpu = False
    concorrenza = None            # None = usa il preset di pesantezza; int = tetto fisso (GPU -> 1)

    def disponibile(self):
        return False

    def riconosci(self, img, lang):
        raise NotImplementedError

    def versione(self):
        return "?"


class TesseractOCR(MotoreOCR):
    nome = "tesseract"
    gpu = False
    concorrenza = None

    def disponibile(self):
        try:
            import pytesseract
            pytesseract.get_tesseract_version()
            return True
        except Exception:
            return False

    def riconosci(self, img, lang):
        import pytesseract
        try:
            from common.process_control import active_process_registry
        except ImportError:
            try:
                from process_control import active_process_registry
            except ImportError:
                active_process_registry = None
        if active_process_registry is not None:
            reg = active_process_registry.get()
            if reg is not None and reg.is_stopped:
                return {"testo": "", "conf": None, "errore": "interrotto"}
        try:
            data = pytesseract.image_to_data(img, lang=lang, output_type=pytesseract.Output.DICT)
        except Exception as e:                       # OCR fallito: non buttare via EXIF/pHash a monte
            return {"testo": "", "conf": None, "errore": f"tesseract: {e}"}
        parole, confs = [], []
        for txt, c in zip(data["text"], data["conf"]):
            try:
                c = float(c)
            except (TypeError, ValueError):
                continue
            if txt.strip() and c >= 0:
                parole.append(txt.strip())
                confs.append(c)
        conf = round(sum(confs) / len(confs) / 100, 3) if confs else None   # tesseract: 0..100 -> 0..1
        return {"testo": " ".join(parole), "conf": conf}

    def versione(self):
        try:
            import pytesseract
            return f"tesseract {pytesseract.get_tesseract_version()}"
        except Exception:
            return "tesseract ?"


class EasyOCROCR(MotoreOCR):
    nome = "easyocr"
    concorrenza = 1               # la GPU serializza: un solo worker (niente pool sullo stesso Reader)
    _reader = None                # Reader singleton (classe): crearlo carica i modelli, è costoso
    _reader_lang = None

    def __init__(self):
        self.gpu = False
        try:
            import torch
            self.gpu = bool(torch.cuda.is_available())
        except Exception:
            self.gpu = False

    def disponibile(self):
        import importlib.util
        return importlib.util.find_spec("easyocr") is not None

    @staticmethod
    def _lingue(lang):
        """Codici lingua EasyOCR da una stringa Tesseract ('ita+eng' -> ['it','en']); default ['en']."""
        out = []
        for p in (lang or "").split("+"):
            p = p.strip().lower()
            if p in _LANG_MAP:
                out.append(_LANG_MAP[p])
            elif len(p) == 2:
                out.append(p)
        return out or ["en"]

    def _get_reader(self, langs):
        import easyocr
        key = tuple(langs)
        if EasyOCROCR._reader is None or EasyOCROCR._reader_lang != key:
            EasyOCROCR._reader = easyocr.Reader(list(langs), gpu=self.gpu)
            EasyOCROCR._reader_lang = key
        return EasyOCROCR._reader

    def riconosci(self, img, lang):
        import numpy as np
        try:
            reader = self._get_reader(self._lingue(lang))
            res = reader.readtext(np.array(img), detail=1)
        except Exception as e:                       # simmetrico a Tesseract: non buttare via EXIF/pHash
            return {"testo": "", "conf": None, "errore": f"easyocr: {e}"}
        parole = [t for (_box, t, _c) in res]
        confs = [float(c) for (_box, _t, c) in res]
        conf = round(sum(confs) / len(confs), 3) if confs else None         # easyocr: già 0..1
        return {"testo": " ".join(parole), "conf": conf}

    def versione(self):
        try:
            import easyocr
            return f"easyocr {getattr(easyocr, '__version__', '?')} (gpu={self.gpu})"
        except Exception:
            return "easyocr ?"


_CACHE = {}


def _istanza(nome):
    if nome not in _CACHE:
        _CACHE[nome] = EasyOCROCR() if nome == "easyocr" else TesseractOCR()
    return _CACHE[nome]


def motore_ocr(nome=None):
    """Motore OCR scelto: `nome` o env OCR_ENGINE; 'easyocr' solo se installato, altrimenti
    FALLBACK a Tesseract (che è anche il default e la scelta per i nomi ignoti)."""
    nome = (nome or os.environ.get("OCR_ENGINE") or "tesseract").lower()
    if nome == "easyocr":
        m = _istanza("easyocr")
        if m.disponibile():
            return m
    return _istanza("tesseract")


def motori_disponibili():
    """Nomi dei motori da offrire nella UI: Tesseract sempre (default/fallback), EasyOCR se installato."""
    out = ["tesseract"]
    if _istanza("easyocr").disponibile():
        out.append("easyocr")
    return out
