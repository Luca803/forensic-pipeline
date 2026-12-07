"""Unit e integration test per ciclo di vita dei casi, layout su disco, query, export e UI compat."""
import hashlib
import json
import os
import subprocess
import sys

import pytest

from app.motore.facciata import Facciata
from app.motore.modello import Evidenza, Record, Voce
from tir_tes import (
    CaseExistsError,
    CaseNotFoundError,
    ForensicsClient,
    InvalidPathError,
    PipelineConfig,
    SearchFilters,
)


def test_create_get_list_case_layout_and_traversal_guards(tmp_path):
    client = ForensicsClient(tmp_path / "cases")

    # UUID automatico + layout deterministico
    c1 = client.create_case("Indagine Alpha", notes="Note iniziali")
    assert len(c1.case_id) == 32
    assert os.path.isfile(os.path.join(c1.case_dir, "caso.sqlite"))
    assert os.path.isdir(os.path.join(c1.case_dir, "artifacts"))
    assert os.path.isdir(os.path.join(c1.case_dir, "exports"))
    assert os.path.isfile(os.path.join(c1.case_dir, "case_audit.log"))

    # Slug esplicito valido
    c2 = client.create_case("Indagine Beta", case_id="case-2026_01")
    assert c2.case_id == "case-2026_01"

    # Duplicato rifiutato
    with pytest.raises(CaseExistsError):
        client.create_case("Dup", case_id="case-2026_01")

    # Path traversal e id invalidi bloccati
    for bad in ("../escape", "..", "a/b", "a\\b", ".hidden", "x y", ""):
        with pytest.raises(InvalidPathError):
            client.create_case("Bad", case_id=bad)

    with pytest.raises(CaseNotFoundError):
        client.get_case("inesistente-99")

    # get_case / list_cases
    info = client.get_case("case-2026_01")
    assert info.name == "Indagine Beta"
    assert info.notes == ""
    listed = client.list_cases()
    assert {c.case_id for c in listed} == {c1.case_id, "case-2026_01"}


def test_rename_and_delete_case(tmp_path):
    client = ForensicsClient(tmp_path / "cases")
    client.create_case("Nome iniziale", case_id="rc-01")

    # Rinomina: ritorna il CaseInfo aggiornato ed e' persistito
    info = client.rename_case("rc-01", "Nome nuovo")
    assert info.case_id == "rc-01" and info.name == "Nome nuovo"
    assert client.get_case("rc-01").name == "Nome nuovo"

    # Nome vuoto / solo spazi -> InvalidPathError
    for cattivo in ("", "   "):
        with pytest.raises(InvalidPathError):
            client.rename_case("rc-01", cattivo)

    # Rinomina di un caso inesistente -> CaseNotFoundError
    with pytest.raises(CaseNotFoundError):
        client.rename_case("inesistente-99", "X")

    # Eliminazione: rimuove la cartella e rende il caso irrecuperabile
    assert client.delete_case("rc-01") is None
    assert not os.path.isdir(os.path.join(client.cases_root, "rc-01"))
    with pytest.raises(CaseNotFoundError):
        client.get_case("rc-01")

    # Eliminazione di un caso inesistente -> CaseNotFoundError
    with pytest.raises(CaseNotFoundError):
        client.delete_case("rc-01")


def test_query_pagination_export_sha256_and_ui_backward_compat(tmp_path):
    cases_root = tmp_path / "cases"
    client = ForensicsClient(cases_root)
    info = client.create_case("Export Test", case_id="exp-01")

    # Inserisci dati tramite store sottostante come fa una pipeline e crea artefatto in artifacts/
    from app.motore.caso import Caso
    caso = Caso.apri(info.case_dir)
    try:
        ev = Evidenza(id="EV1", percorso="/tmp/sample", formato="cartella (file sciolti)",
                      gestito=True, adattatore="fs_dir")
        caso.aggiungi_evidenza(ev)
        v1 = Voce(id="EV1:doc1.txt", evidenza_id="EV1", percorso="doc1.txt", tipo="file",
                  dimensione=12, mime="text/plain", categoria="documento", utilita="utile")
        v2 = Voce(id="EV1:del.txt", evidenza_id="EV1", percorso="del.txt", tipo="file",
                  dimensione=8, mime="text/plain", categoria="documento", cancellato=True)
        caso.aggiungi_voci([v1, v2])
        caso.aggiungi_record([
            Record(id="EV1:doc1.txt#testo", evidenza_id="EV1", voce_id=v1.id, tipo_record="testo",
                   estrattore="testo", provenienza={"percorso": "doc1.txt"},
                   dati={"percorso": "doc1.txt", "testo": "riunione segreta milano"}),
            Record(id="EV1:msg1", evidenza_id="EV1", voce_id=None, tipo_record="messaggio",
                   estrattore="db_app", data="2026-03-01T10:00:00Z",
                   dati={"app": "WhatsApp", "interlocutore": "Bob", "testo": "confermato porto"}),
            Record(id="EV1:carv1", evidenza_id="EV1", voce_id=None, tipo_record="file_carvato",
                   estrattore="carving",
                   dati={"file": "artifacts/carvati/abc/f00000.txt", "tipo": "testo"}),
        ])
    finally:
        caso.chiudi()

    art_file = os.path.join(info.case_dir, "artifacts", "carvati", "abc", "f00000.txt")
    os.makedirs(os.path.dirname(art_file), exist_ok=True)
    with open(art_file, "wb") as fh:
        fh.write(b"carved-bytes")

    # list_files paginato & filtri
    all_files = client.list_files("exp-01", limit=1, offset=0)
    assert all_files.total == 2 and len(all_files.items) == 1
    del_files = client.list_files("exp-01", deleted_only=True)
    assert del_files.total == 1 and del_files.items[0].percorso == "del.txt"

    # search_records FTS + filtri
    res_fts = client.search_records("exp-01", query="porto")
    assert res_fts.total == 1 and res_fts.items[0].tipo_record == "messaggio"
    res_app = client.search_records("exp-01", filters=SearchFilters(app="WhatsApp"))
    assert res_app.total == 1 and res_app.items[0].id == "EV1:msg1"

    # read_artifact + path traversal guard
    assert client.read_artifact("exp-01", "artifacts/carvati/abc/f00000.txt") == b"carved-bytes"
    with pytest.raises(InvalidPathError):
        client.read_artifact("exp-01", "../caso.sqlite")

    # export + SHA-256 verification + get_export_manifest
    exp = client.export_case("exp-01", export_id="bundle-1")
    assert set(exp.sha256) == {"documenti.jsonl", "albero.md"}
    for fname, expected in exp.sha256.items():
        raw = open(os.path.join(exp.export_dir, fname), "rb").read()
        assert hashlib.sha256(raw).hexdigest() == expected

    fetched = client.get_export_manifest("exp-01", "bundle-1")
    assert fetched.sha256 == exp.sha256

    # Retrocompatibilita' UI (Facciata apre il caso SDK e legge artifacts/)
    fac = Facciata()
    caso_ui = fac.apri_caso(info.case_dir)
    try:
        assert caso_ui.conta("voci") == 2
        assert fac.leggi_carvato(info.case_dir, "artifacts/carvati/abc/f00000.txt") == b"carved-bytes"
    finally:
        caso_ui.chiudi()


def test_sdk_and_api_have_zero_nicegui_reverse_dependencies():
    src_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
    env = dict(os.environ, PYTHONPATH=src_dir)
    code = (
        "import sys, tir_tes, app.sdk, app.api; "
        "assert 'nicegui' not in sys.modules, sys.modules.keys(); "
        "assert 'app.ui' not in sys.modules"
    )
    res = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True)
    assert res.returncode == 0, res.stderr
