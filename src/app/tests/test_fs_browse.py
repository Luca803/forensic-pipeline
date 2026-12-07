"""Test degli endpoint read-only di navigazione file (GET /fs/roots, /fs/entries), ingabbiati nelle radici."""
import os

import pytest
from fastapi.testclient import TestClient

from app.api.server import create_app
from tir_tes import ForensicsClient

AUTH = {"Authorization": "Bearer secret-token-123"}


@pytest.fixture
def tmp_root(tmp_path):
    root = tmp_path / "evidence_in"
    root.mkdir()
    return root


@pytest.fixture
def client(tmp_path, tmp_root):
    sdk = ForensicsClient(tmp_path / "cases", allowed_input_roots=[str(tmp_root)])
    return TestClient(create_app(sdk, api_keys=["secret-token-123"]))


def test_roots_elenca_le_radici_consentite(client, tmp_root):
    r = client.get("/fs/roots", headers=AUTH)
    assert r.status_code == 200
    assert any(e["path"] == str(tmp_root) for e in r.json())


def test_entries_elenca_cartelle_e_file(client, tmp_root):
    (tmp_root / "sub").mkdir(); (tmp_root / "a.E01").write_bytes(b"x")
    r = client.get("/fs/entries", params={"path": str(tmp_root)}, headers=AUTH)
    nomi = {e["name"]: e for e in r.json()}
    assert nomi["sub"]["is_dir"] is True and nomi["a.E01"]["is_dir"] is False
    assert nomi["sub"]["size"] is None and nomi["a.E01"]["size"] == 1


def test_entries_fuori_radice_rifiutato(client):
    r = client.get("/fs/entries", params={"path": "/etc"}, headers=AUTH)
    assert r.status_code in (400, 403)


def test_entries_traversal_rifiutato(client, tmp_root):
    r = client.get("/fs/entries", params={"path": f"{tmp_root}/../.."}, headers=AUTH)
    assert r.status_code in (400, 403)


def test_entries_symlink_fuori_radice_non_seguito(client, tmp_path, tmp_root):
    """Un symlink DENTRO la radice che punta FUORI non deve essere seguito (realpath+commonpath)."""
    fuori = tmp_path / "fuori"  # sorella di evidence_in: fuori dalla radice consentita
    fuori.mkdir()
    (fuori / "segreto.txt").write_bytes(b"dati esterni riservati")
    link = tmp_root / "scappa"
    os.symlink(fuori, link)
    r = client.get("/fs/entries", params={"path": str(link)}, headers=AUTH)
    # Il realpath del link cade fuori dalla radice -> accesso negato, nessun contenuto esterno.
    assert r.status_code in (400, 403)
    assert "segreto.txt" not in r.text


def test_entries_path_inesistente_404(client, tmp_root):
    """Un path inesistente DENTRO la radice consentita e' 404 (non 500, non traversal)."""
    mancante = tmp_root / "cartella_che_non_esiste"
    r = client.get("/fs/entries", params={"path": str(mancante)}, headers=AUTH)
    assert r.status_code == 404


def test_fs_senza_chiave_401(client, tmp_root):
    assert client.get("/fs/roots").status_code == 401
