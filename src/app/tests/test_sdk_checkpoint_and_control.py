"""Test su controllo cooperativo asincrono: pause/resume idempotente, crash recovery, stop subprocessi."""
import os
import sqlite3
import subprocess
import sys
import threading
import time

from app.motore import _percorsi
from tir_tes import ForensicsClient, JobConflictError, JobState, PipelineConfig, PipelinePhase, SearchFilters

_percorsi.aggiungi_src()
import estrai_testo  # noqa: E402
import process_control  # noqa: E402


def test_pause_and_resume_idempotent_zero_duplicates(tmp_path, monkeypatch):
    inp = tmp_path / "docs"
    inp.mkdir()
    for i in range(6):
        (inp / f"f{i:02d}.txt").write_text(f"Contenuto documento numero {i} forense", encoding="utf-8")

    chiamate = []
    paused_triggered = threading.Event()
    proceed = threading.Event()
    client = ForensicsClient(tmp_path / "cases")
    case = client.create_case("Pause Resume", case_id="pause-res")

    orig_dec = estrai_testo.decodifica_testo
    job_holder = {}

    def spy_dec(dati, *a, **k):
        txt = dati.decode("utf-8", "replace")
        chiamate.append(txt)
        if len(chiamate) == 2 and not paused_triggered.is_set():
            paused_triggered.set()
            # Richiede pausa cooperativa durante l'esecuzione del 2o item
            client.pause_pipeline(case.case_id, job_holder["job_id"])
        return orig_dec(dati, *a, **k)

    monkeypatch.setattr(estrai_testo, "decodifica_testo", spy_dec)

    cfg = PipelineConfig(
        extract_document_text=True,
        extract_app_dbs=False,
        extract_deleted_sqlite=False,
        max_workers=1,
    )
    job = client.start_pipeline(case.case_id, str(inp), cfg)
    job_holder["job_id"] = job.job_id

    st_paused = client.wait_for_job(case.case_id, job.job_id, timeout=20)
    assert st_paused.state == JobState.PAUSED
    done_before = len(chiamate)
    assert 1 <= done_before < 6

    # Riprendi: i file gia' checkpointati NON devono essere rielaborati
    chiamate.clear()
    st_resumed = client.resume_pipeline(case.case_id, job.job_id)
    assert st_resumed.state in (JobState.QUEUED, JobState.RUNNING, JobState.COMPLETED)

    st_done = client.wait_for_job(case.case_id, job.job_id, timeout=20)
    assert st_done.state == JobState.COMPLETED, st_done.last_error
    assert len(chiamate) == 6 - done_before

    # Tutti e 6 i documenti presenti senza duplicati
    recs = client.search_records(case.case_id, filters=SearchFilters(tipo_record="testo"), limit=50)
    assert recs.total == 6
    assert len({r.voce_id for r in recs.items}) == 6


def test_crash_recovery_from_stale_running_state(tmp_path):
    inp = tmp_path / "docs"
    inp.mkdir()
    for i in range(4):
        (inp / f"doc_{i}.txt").write_text(f"Testo crash recovery {i}", encoding="utf-8")

    # Simula un processo precedente che ha completato discovery, inventory e 2 voci su 4, poi e' morto in RUNNING
    cases_root = tmp_path / "cases"
    c1 = ForensicsClient(cases_root)
    info = c1.create_case("Crash", case_id="crash-case")

    from app.motore import riconoscimento
    from app.motore.adattatori import adattatore_per
    from app.motore.caso import Caso
    from app.motore.modello import Record

    evs = riconoscimento.scopri(str(inp), includi_file_sciolti=True)
    ev = evs[0]
    voci = adattatore_per(ev.adattatore).inventario(ev, con_hash=True)
    job_id = "crashedjob01"

    caso = Caso.apri(info.case_dir)
    try:
        caso.aggiungi_evidenza(ev)
        caso.aggiungi_voci(voci)
        caso.marca_checkpoint(job_id, "discovery")
        caso.marca_checkpoint(job_id, "inventory", evidenza_id=ev.id)
        for v in voci[:2]:
            caso.aggiungi_record_con_checkpoint(
                [Record(id=f"{v.id}#testo", evidenza_id=ev.id, voce_id=v.id,
                        tipo_record="testo", estrattore="testo",
                        provenienza={"percorso": v.percorso}, dati={"percorso": v.percorso, "testo": "gia fatto"})],
                [(job_id, "voce", ev.id, "testo", v.id)],
            )
        caso.salva_job({
            "job_id": job_id,
            "input_path": str(inp),
            "state": JobState.RUNNING.value,
            "phase": PipelinePhase.EXTRACTION.value,
            "config": PipelineConfig(extract_app_dbs=False, extract_deleted_sqlite=False, max_workers=1).sanitized_dict(),
            "processed_items": 2,
            "total_items": 4,
            "owner_token": "dead-process-token-xyz",
            "created_at": "2026-01-01T00:00:00Z",
            "started_at": "2026-01-01T00:00:01Z",
            "updated_at": "2026-01-01T00:00:02Z",
        })
    finally:
        caso.chiudi()

    # Un nuovo ForensicsClient (nuovo owner_token) puo' riprendere il job rimasto in RUNNING
    c2 = ForensicsClient(cases_root)
    assert c2.get_status("crash-case", job_id).state == JobState.RUNNING
    c2.resume_pipeline("crash-case", job_id)
    done = c2.wait_for_job("crash-case", job_id, timeout=20)
    assert done.state == JobState.COMPLETED, done.last_error

    recs = c2.search_records("crash-case", filters=SearchFilters(tipo_record="testo"), limit=20)
    assert recs.total == 4
    by_vid = {r.voce_id: r.dati.get("testo") for r in recs.items}
    # Le prime 2 voci avevano i vecchi record e NON sono state sovrascritte/duplicate
    assert sum(1 for t in by_vid.values() if t == "gia fatto") == 2


def test_stop_pipeline_terminates_active_child_subprocess(tmp_path, monkeypatch):
    inp = tmp_path / "doc.txt"
    inp.write_text("trigger subprocess", encoding="utf-8")

    started = threading.Event()
    child_holder = {}

    def slow_dec(dati, *a, **k):
        # Simula un sottoprocesso esterno tracciato (come foremost/blkls/log2timeline/tesseract)
        cmd = [sys.executable, "-c", "import time; time.sleep(60)"]
        started.set()
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        child_holder["proc"] = proc
        reg = process_control.active_process_registry.get()
        if reg is not None:
            reg.register(proc)
        try:
            while True:
                if reg is not None and reg.is_stopped:
                    reg.terminate_all(grace_seconds=2.0)
                    raise process_control.ProcessCancelledError("stopped")
                if proc.poll() is not None:
                    break
                time.sleep(0.05)
        finally:
            if reg is not None:
                reg.unregister(proc)
        return "ok", "utf-8", 0.0

    monkeypatch.setattr(estrai_testo, "decodifica_testo", slow_dec)

    client = ForensicsClient(tmp_path / "cases")
    case = client.create_case("Stop Subproc", case_id="stop-sub")
    job = client.start_pipeline(
        case.case_id,
        str(inp),
        PipelineConfig(extract_app_dbs=False, extract_deleted_sqlite=False, max_workers=1),
    )

    assert started.wait(timeout=5)
    # Aspetta che child_holder['proc'] sia registrato
    for _ in range(40):
        if "proc" in child_holder:
            break
        time.sleep(0.05)
    assert "proc" in child_holder

    # Conflitto se si prova ad avviare un 2o job sul medesimo caso attivo
    try:
        client.start_pipeline(case.case_id, str(inp))
        raise AssertionError("Atteso JobConflictError su doppio job")
    except JobConflictError:
        pass

    st_stopping = client.stop_pipeline(case.case_id, job.job_id)
    assert st_stopping.state in (JobState.STOPPING, JobState.STOPPED)

    st_stopped = client.wait_for_job(case.case_id, job.job_id, timeout=10)
    assert st_stopped.state == JobState.STOPPED
    assert child_holder["proc"].poll() is not None
