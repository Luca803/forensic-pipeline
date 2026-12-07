"""Integration test end-to-end per la REST API FastAPI (auth, path guards, jobs, records, export)."""
import json
import time

from fastapi.testclient import TestClient

from app.api.server import create_app
from tir_tes import ForensicsClient


def test_rest_api_auth_path_guards_and_full_workflow(tmp_path):
    in_root = tmp_path / "evidence_in"
    outside = tmp_path / "outside"
    in_root.mkdir()
    outside.mkdir()
    (in_root / "prova.txt").write_text("Verbale intercettazione alpha-99", encoding="utf-8")
    (outside / "vietato.txt").write_text("non consentito", encoding="utf-8")

    sdk_client = ForensicsClient(tmp_path / "cases", allowed_input_roots=[str(in_root)])
    api_app = create_app(sdk_client, api_keys=["secret-token-123"])
    tc = TestClient(api_app)

    # /health non richiede auth
    assert tc.get("/health").status_code == 200

    # Fail-closed senza token / con token errato
    assert tc.get("/cases").status_code == 401
    assert tc.get("/cases", headers={"Authorization": "Bearer wrong"}).status_code == 401

    hdr_bearer = {"Authorization": "Bearer secret-token-123"}
    hdr_xkey = {"X-API-Key": "secret-token-123"}

    # Creazione caso + path traversal / duplicate checks
    assert tc.post("/cases", json={"name": "Bad", "case_id": "../pwn"}, headers=hdr_bearer).status_code == 400
    r_create = tc.post(
        "/cases",
        json={"name": "Indagine REST", "case_id": "rest-01", "notes": "test rest"},
        headers=hdr_bearer,
    )
    assert r_create.status_code == 201
    assert r_create.json()["case_id"] == "rest-01"
    assert tc.post("/cases", json={"name": "Dup", "case_id": "rest-01"}, headers=hdr_bearer).status_code == 409

    # Avvio job rifiutato fuori allowed_input_roots
    r_bad_in = tc.post(
        "/cases/rest-01/jobs",
        json={"input_path": str(outside / "vietato.txt")},
        headers=hdr_xkey,
    )
    assert r_bad_in.status_code == 400

    # Avvio job valido
    r_job = tc.post(
        "/cases/rest-01/jobs",
        json={
            "input_path": str(in_root),
            "config": {
                "extract_document_text": True,
                "extract_app_dbs": False,
                "extract_deleted_sqlite": False,
                "auto_export": False,
            },
        },
        headers=hdr_bearer,
    )
    assert r_job.status_code == 202
    job_id = r_job.json()["job_id"]

    # Poll fino a COMPLETED
    st = None
    for _ in range(80):
        rj = tc.get(f"/cases/rest-01/jobs/{job_id}", headers=hdr_xkey)
        assert rj.status_code == 200
        st = rj.json()
        if st["state"] in ("COMPLETED", "FAILED", "STOPPED"):
            break
        time.sleep(0.05)
    assert st is not None and st["state"] == "COMPLETED"

    # Evidenze, file e ricerca record
    assert tc.get("/cases/rest-01/evidence", headers=hdr_bearer).status_code == 200
    r_files = tc.get("/cases/rest-01/files", headers=hdr_bearer)
    assert r_files.status_code == 200 and r_files.json()["total"] == 1

    r_rec = tc.get("/cases/rest-01/records", params={"q": "intercettazione"}, headers=hdr_bearer)
    assert r_rec.status_code == 200 and r_rec.json()["total"] == 1

    # Export e download manifest/jsonl (con blocco file non ammessi)
    r_exp = tc.post("/cases/rest-01/exports", json={"export_id": "exp-rest"}, headers=hdr_bearer)
    assert r_exp.status_code == 201
    assert "sha256" in r_exp.json()

    r_man = tc.get("/cases/rest-01/exports/exp-rest/files/manifest.json", headers=hdr_bearer)
    assert r_man.status_code == 200
    assert json.loads(r_man.text)["conteggi"]["documenti_contenuto"] >= 1

    r_jsonl = tc.get("/cases/rest-01/exports/exp-rest/files/documenti.jsonl", headers=hdr_bearer)
    assert r_jsonl.status_code == 200 and "intercettazione" in r_jsonl.text

    assert tc.get("/cases/rest-01/exports/exp-rest/files/caso.sqlite", headers=hdr_bearer).status_code == 400
    assert tc.get("/cases/rest-01/artifacts/..%2Fcaso.sqlite", headers=hdr_bearer).status_code == 400


def test_rest_api_rename_and_delete_case(tmp_path):
    sdk_client = ForensicsClient(tmp_path / "cases")
    tc = TestClient(create_app(sdk_client, api_keys=["tok"]))
    hdr = {"Authorization": "Bearer tok"}

    assert tc.post("/cases", json={"name": "Vecchio nome", "case_id": "ren-01"}, headers=hdr).status_code == 201

    # PATCH: rinomina -> 200 con il nuovo nome; GET lo riflette
    r_patch = tc.patch("/cases/ren-01", json={"name": "Nuovo nome"}, headers=hdr)
    assert r_patch.status_code == 200 and r_patch.json()["name"] == "Nuovo nome"
    assert tc.get("/cases/ren-01", headers=hdr).json()["name"] == "Nuovo nome"

    # Nome vuoto rifiutato (validazione schema 422 o InvalidPathError 400)
    assert tc.patch("/cases/ren-01", json={"name": ""}, headers=hdr).status_code in (400, 422)
    # Rinomina di un caso inesistente -> 404
    assert tc.patch("/cases/nope-99", json={"name": "X"}, headers=hdr).status_code == 404
    # Senza auth -> 401
    assert tc.patch("/cases/ren-01", json={"name": "Y"}).status_code == 401

    # DELETE -> 204, poi GET -> 404
    assert tc.delete("/cases/ren-01", headers=hdr).status_code == 204
    assert tc.get("/cases/ren-01", headers=hdr).status_code == 404
    # DELETE di un id inesistente -> 404
    assert tc.delete("/cases/ren-01", headers=hdr).status_code == 404
    # Senza auth -> 401
    assert tc.delete("/cases/ren-01").status_code == 401


def test_rest_api_pause_resume_stop_and_conflict(tmp_path, monkeypatch):
    import threading
    from app.motore import _percorsi
    _percorsi.aggiungi_src()
    import estrai_testo

    inp = tmp_path / "docs"
    inp.mkdir()
    (inp / "a.txt").write_text("Documento 1", encoding="utf-8")
    (inp / "b.txt").write_text("Documento 2", encoding="utf-8")

    entered = threading.Event()
    gate = threading.Event()
    orig_dec = estrai_testo.decodifica_testo

    def slow_dec(dati, *a, **k):
        entered.set()
        gate.wait(timeout=5)
        return orig_dec(dati, *a, **k)

    monkeypatch.setattr(estrai_testo, "decodifica_testo", slow_dec)

    sdk_client = ForensicsClient(tmp_path / "cases")
    tc = TestClient(create_app(sdk_client, api_keys=["tok"]))
    hdr = {"Authorization": "Bearer tok"}
    assert tc.post("/cases", json={"name": "Ctrl", "case_id": "ctrl-01"}, headers=hdr).status_code == 201

    rj = tc.post(
        "/cases/ctrl-01/jobs",
        json={"input_path": str(inp), "config": {"extract_app_dbs": False, "extract_deleted_sqlite": False, "max_workers": 1}},
        headers=hdr,
    )
    assert rj.status_code == 202
    jid = rj.json()["job_id"]
    assert entered.wait(timeout=5)

    # 409 Conflict sul secondo job contemporaneo
    r_dup = tc.post("/cases/ctrl-01/jobs", json={"input_path": str(inp)}, headers=hdr)
    assert r_dup.status_code == 409

    # Pause via REST (202)
    rp = tc.post(f"/cases/ctrl-01/jobs/{jid}/pause", headers=hdr)
    assert rp.status_code == 202 and rp.json()["state"] in ("PAUSING", "PAUSED")
    gate.set()

    for _ in range(50):
        st = tc.get(f"/cases/ctrl-01/jobs/{jid}", headers=hdr).json()
        if st["state"] == "PAUSED":
            break
        time.sleep(0.05)
    assert st["state"] == "PAUSED"

    # Resume -> Stop via REST
    rr = tc.post(f"/cases/ctrl-01/jobs/{jid}/resume", json={}, headers=hdr)
    assert rr.status_code == 202
    st_done = None
    for _ in range(50):
        st_done = tc.get(f"/cases/ctrl-01/jobs/{jid}", headers=hdr).json()
        if st_done["state"] == "COMPLETED":
            break
        time.sleep(0.05)
    assert st_done["state"] == "COMPLETED"

    # Stop su job gia' completato -> 409 Conflict
    assert tc.post(f"/cases/ctrl-01/jobs/{jid}/stop", headers=hdr).status_code == 409

