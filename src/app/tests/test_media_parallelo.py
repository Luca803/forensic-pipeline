'''
Estrattori `media` e `testo` parallelizzati: con `interpreta_media`/`estrai_testo` sostituiti
(niente tesseract/ollama/Tika), verifichiamo che l'output per CONTENUTO e ORDINE sia identico
alla versione seriale, che gli errori restino isolati per-voce, e che `testo` appiattisca i più
record di una stessa voce mantenendo l'ordine.
'''
from app.motore.estrattori import estrattore
from app.motore.modello import Evidenza, Voce
from app.motore import _percorsi

_percorsi.aggiungi_src()
import interpreta_media  # noqa: E402
import estrai_testo      # noqa: E402
import ocr_motori        # noqa: E402
import threading         # noqa: E402
import time              # noqa: E402


def _voci_immagine(tmp_path, n):
    voci = []
    for i in range(n):
        p = tmp_path / f"img{i}.png"
        p.write_bytes(b"\x89PNG\r\n\x1a\n" + bytes([i]))
        voci.append(Voce(id=f"v{i}", evidenza_id="E", percorso=str(p), categoria="immagine",
                         mime="image/png", sorgente={"tipo": "file", "path": str(p)}))
    return voci


def test_media_parallelo_uguale_al_seriale(monkeypatch, tmp_path):
    """workers=4 deve dare gli stessi Record (id, ordine, tipo) di workers=1: 1 record per voce."""
    monkeypatch.setattr(interpreta_media, "versioni", lambda *a, **k: {"v": "test"})
    monkeypatch.setattr(interpreta_media, "interpreta_una",
                        lambda b, ident, mime, usa_vlm, lang, ver, ocr_motore=None: {"id": ident, "ocr": {"testo": f"t{ident}"}})
    ev = Evidenza(id="E", percorso="/p", formato="X", gestito=True, adattatore="a")
    voci = _voci_immagine(tmp_path, 5)
    est = estrattore("media")
    seriale = list(est.estrai(voci, {}, ev, workers=1))
    parallelo = list(est.estrai(voci, {}, ev, workers=4))
    assert [r.id for r in parallelo] == [f"v{i}#media" for i in range(5)]      # ordine di input
    assert [r.id for r in parallelo] == [r.id for r in seriale]                # == seriale
    assert all(r.tipo_record == "media" for r in parallelo)
    assert [r.dati["id"] for r in parallelo] == [f"v{i}" for i in range(5)]


def test_media_errore_per_voce_resta_record_errore(monkeypatch, tmp_path):
    """Se interpreta_una solleva su UNA voce, quel record è 'errore' e gli altri restano 'media'."""
    monkeypatch.setattr(interpreta_media, "versioni", lambda *a, **k: {"v": "test"})

    def finta(b, ident, mime, usa_vlm, lang, ver, ocr_motore=None):
        if ident == "v2":
            raise RuntimeError("ocr rotto")
        return {"id": ident}

    monkeypatch.setattr(interpreta_media, "interpreta_una", finta)
    ev = Evidenza(id="E", percorso="/p", formato="X", gestito=True, adattatore="a")
    voci = _voci_immagine(tmp_path, 4)
    recs = list(estrattore("media").estrai(voci, {}, ev, workers=3))
    per_voce = {r.voce_id: r.tipo_record for r in recs}
    assert per_voce == {"v0": "media", "v1": "media", "v2": "errore", "v3": "media"}


def test_media_errore_di_lettura_isolato(monkeypatch, tmp_path):
    """Un file illeggibile (sorgente verso un path inesistente) diventa un errore della SUA voce,
    non interrompe le altre: la lettura byte resta seriale ma incapsulata per-voce."""
    monkeypatch.setattr(interpreta_media, "versioni", lambda *a, **k: {"v": "test"})
    monkeypatch.setattr(interpreta_media, "interpreta_una",
                        lambda b, ident, mime, usa_vlm, lang, ver, ocr_motore=None: {"id": ident})
    ev = Evidenza(id="E", percorso="/p", formato="X", gestito=True, adattatore="a")
    voci = _voci_immagine(tmp_path, 3)
    voci[1].sorgente = {"tipo": "file", "path": str(tmp_path / "non_esiste.png")}   # illeggibile
    recs = list(estrattore("media").estrai(voci, {}, ev, workers=3))
    per_voce = {r.voce_id: r.tipo_record for r in recs}
    assert per_voce == {"v0": "media", "v1": "errore", "v2": "media"}


def test_media_fallimento_benigno_e_saltato_non_errore(monkeypatch, tmp_path):
    """Un fallimento BENIGNO (interpreta_una segnala 'saltato', es. formato non supportato)
    diventa tipo_record='saltato', NON 'errore' (F3/F11)."""
    monkeypatch.setattr(interpreta_media, "versioni", lambda *a, **k: {"v": "test"})

    def finta(b, ident, mime, usa_vlm, lang, ver, ocr_motore=None):
        if ident == "v1":
            return {"id": ident, "saltato": "formato immagine non supportato"}
        return {"id": ident}

    monkeypatch.setattr(interpreta_media, "interpreta_una", finta)
    ev = Evidenza(id="E", percorso="/p", formato="X", gestito=True, adattatore="a")
    voci = _voci_immagine(tmp_path, 3)
    recs = list(estrattore("media").estrai(voci, {}, ev, workers=2))
    per_voce = {r.voce_id: r.tipo_record for r in recs}
    assert per_voce == {"v0": "media", "v1": "saltato", "v2": "media"}


def test_interpreta_una_non_immagine_e_saltato_non_errore():
    """Byte non decodificabili come immagine -> 'saltato' (benigno), non 'errore' (F1/F3)."""
    rec = interpreta_media.interpreta_una(
        b"questo non e' una immagine", "idX", "application/octet-stream",
        False, "ita", {"v": "test"}, usa_ocr=False)
    assert rec.get("saltato") and not rec.get("errore")


def _voci_documento(tmp_path, n):
    voci = []
    for i in range(n):
        p = tmp_path / f"doc{i}.txt"
        p.write_text(f"contenuto {i}")
        voci.append(Voce(id=f"v{i}", evidenza_id="E", percorso=str(p), categoria="documento",
                         mime="text/plain", sorgente={"tipo": "file", "path": str(p)}))
    return voci


def test_testo_parallelo_appiattisce_e_ordina(monkeypatch, tmp_path):
    """Una voce può dare PIÙ record (es. più pagine): l'estrattore li appiattisce mantenendo
    l'ordine voce per voce, anche in parallelo."""
    monkeypatch.setattr(estrai_testo, "estrai",
                        lambda inv, dati: [{"id": f"{inv['id']}#a"}, {"id": f"{inv['id']}#b"}])
    ev = Evidenza(id="E", percorso="/p", formato="X", gestito=True, adattatore="a")
    voci = _voci_documento(tmp_path, 3)
    recs = list(estrattore("testo").estrai(voci, {}, ev, workers=3))
    assert [r.id for r in recs] == ["v0#a", "v0#b", "v1#a", "v1#b", "v2#a", "v2#b"]
    assert all(r.tipo_record == "testo" for r in recs)


def test_testo_errore_di_lettura_isolato(monkeypatch, tmp_path):
    """Un documento illeggibile diventa un errore della sua sola voce (isolamento per-voce)."""
    monkeypatch.setattr(estrai_testo, "estrai", lambda inv, dati: [{"id": f"{inv['id']}#t"}])
    ev = Evidenza(id="E", percorso="/p", formato="X", gestito=True, adattatore="a")
    voci = _voci_documento(tmp_path, 3)
    voci[2].sorgente = {"tipo": "file", "path": str(tmp_path / "manca.txt")}
    recs = list(estrattore("testo").estrai(voci, {}, ev, workers=2))
    per_voce = {r.voce_id: r.tipo_record for r in recs}
    assert per_voce == {"v0": "testo", "v1": "testo", "v2": "errore"}


class _MotoreFinto:
    """Motore OCR finto con concorrenza fissa (simula EasyOCR su GPU)."""
    nome = "easyocr"
    gpu = True

    def __init__(self, concorrenza=1):
        self.concorrenza = concorrenza


def test_media_engine_gpu_forza_un_worker(monkeypatch, tmp_path):
    """Un motore con concorrenza=1 (GPU) fa girare l'OCR in SERIE anche con preset 'massima'."""
    attivi = {"n": 0, "picco": 0}
    lock = threading.Lock()

    def finta(b, ident, mime, usa_vlm, lang, ver, ocr_motore=None):
        with lock:
            attivi["n"] += 1
            attivi["picco"] = max(attivi["picco"], attivi["n"])
        time.sleep(0.01)
        with lock:
            attivi["n"] -= 1
        return {"id": ident}

    monkeypatch.setattr(interpreta_media, "versioni", lambda *a, **k: {})
    monkeypatch.setattr(interpreta_media, "interpreta_una", finta)
    monkeypatch.setattr(ocr_motori, "motore_ocr", lambda nome=None: _MotoreFinto(concorrenza=1))
    ev = Evidenza(id="E", percorso="/p", formato="X", gestito=True, adattatore="a")
    voci = _voci_immagine(tmp_path, 10)
    recs = list(estrattore("media").estrai(voci, {}, ev, workers=8, ocr="easyocr"))
    assert len(recs) == 10 and attivi["picco"] == 1


def test_media_passa_il_motore_a_interpreta_una(monkeypatch, tmp_path):
    """Il motore selezionato (via `ocr`) arriva a interpreta_una come `ocr_motore`."""
    visto = {}

    def finta(b, ident, mime, usa_vlm, lang, ver, ocr_motore=None):
        visto["motore"] = ocr_motore
        return {"id": ident}

    monkeypatch.setattr(interpreta_media, "versioni", lambda *a, **k: {})
    monkeypatch.setattr(interpreta_media, "interpreta_una", finta)
    m = _MotoreFinto(concorrenza=1)
    monkeypatch.setattr(ocr_motori, "motore_ocr", lambda nome=None: m)
    ev = Evidenza(id="E", percorso="/p", formato="X", gestito=True, adattatore="a")
    list(estrattore("media").estrai(_voci_immagine(tmp_path, 2), {}, ev, ocr="easyocr"))
    assert visto["motore"] is m
