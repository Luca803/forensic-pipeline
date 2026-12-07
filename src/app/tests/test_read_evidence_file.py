"""Anteprima media on-demand: SDK ``read_evidence_file`` + endpoint ``GET /cases/{id}/file``.

I record ``media``/file non copiano i byte nel caso (``artifacts/`` vuota): il motore li
rilegge dall'evidenza tramite ``facciata.leggi_bytes``. Qui si verifica l'esposizione via SDK/API.
"""
import pytest
from fastapi.testclient import TestClient

from app.api.server import create_app
from app.motore.caso import Caso
from app.motore.facciata import Facciata
from app.motore.modello import Evidenza
from app.sdk.exceptions import CaseNotFoundError, InvalidPathError
from tir_tes import ForensicsClient


def _caso_con_voci(tmp_path):
    """Crea un caso ``c1`` sotto ``<tmp>/cases`` con un'evidenza ``fs_dir`` reale:
    un file (voce con ``sorgente``), una sottocartella (voce senza ``sorgente``)."""
    src = tmp_path / "evidenza"
    (src / "sub").mkdir(parents=True)
    (src / "nota.txt").write_text("contenuto di prova per anteprima", encoding="utf-8")
    (src / "sub" / "altro.txt").write_text("altro file", encoding="utf-8")

    cases_root = tmp_path / "cases"
    cases_root.mkdir()
    caso = Caso.crea(str(cases_root / "c1"), "c1")
    ev = Evidenza(id="E1", percorso=str(src), formato="cartella (file sciolti)",
                  adattatore="fs_dir", gestito=True, meta={"_sdk": {}})
    voci = Facciata().inventario(ev)
    caso.aggiungi_evidenza(ev)
    caso.aggiungi_voci(voci)
    caso.chiudi()
    return cases_root, voci


def _voce_file(voci):
    return next(v for v in voci if v.tipo == "file" and v.sorgente)


def _voce_cartella(voci):
    return next(v for v in voci if v.sorgente is None)


def test_read_evidence_file_happy(tmp_path):
    cases_root, voci = _caso_con_voci(tmp_path)
    client = ForensicsClient(str(cases_root))
    v = _voce_file(voci)
    data, mime = client.read_evidence_file("c1", v.id)
    assert isinstance(data, bytes) and len(data) > 0
    assert data == b"contenuto di prova per anteprima" or data == b"altro file"
    assert mime == v.mime


def test_read_evidence_file_voce_inesistente(tmp_path):
    cases_root, _ = _caso_con_voci(tmp_path)
    client = ForensicsClient(str(cases_root))
    with pytest.raises(FileNotFoundError):
        client.read_evidence_file("c1", "E1:non-esiste")


def test_read_evidence_file_cartella_senza_byte(tmp_path):
    cases_root, voci = _caso_con_voci(tmp_path)
    client = ForensicsClient(str(cases_root))
    v = _voce_cartella(voci)
    with pytest.raises(InvalidPathError):
        client.read_evidence_file("c1", v.id)


def test_read_evidence_file_caso_inesistente(tmp_path):
    cases_root = tmp_path / "cases"
    cases_root.mkdir()
    client = ForensicsClient(str(cases_root))
    with pytest.raises(CaseNotFoundError):
        client.read_evidence_file("nope", "E1:x")


def test_api_file_endpoint(tmp_path):
    cases_root, voci = _caso_con_voci(tmp_path)
    client = ForensicsClient(str(cases_root))
    tc = TestClient(create_app(client, api_keys=["tok"]))
    hdr = {"Authorization": "Bearer tok"}

    v = _voce_file(voci)
    # happy path: 200 con i byte e il mime della voce
    r = tc.get("/cases/c1/file", params={"voce_id": v.id}, headers=hdr)
    assert r.status_code == 200
    assert r.content and len(r.content) > 0
    assert r.headers["content-type"].startswith(v.mime or "application/octet-stream")

    # voce inesistente -> 404
    assert tc.get("/cases/c1/file", params={"voce_id": "E1:non-esiste"}, headers=hdr).status_code == 404

    # cartella (sorgente None) -> 400
    vc = _voce_cartella(voci)
    assert tc.get("/cases/c1/file", params={"voce_id": vc.id}, headers=hdr).status_code == 400

    # senza auth -> 401
    assert tc.get("/cases/c1/file", params={"voce_id": v.id}).status_code == 401

    # voce_id mancante -> 422 (query param obbligatorio)
    assert tc.get("/cases/c1/file", headers=hdr).status_code == 422
