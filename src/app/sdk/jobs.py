"""Gestione persistente dei job asincroni, checkpoint, pausa/stop/riprendi e `job_state.json`."""
from __future__ import annotations

from collections import deque
from concurrent.futures import Future, ThreadPoolExecutor
import datetime
import json
import logging
import os
import threading
import time
import uuid

from ..motore import _percorsi
from .exceptions import JobConflictError, JobNotFoundError, JobStateError
from .models import JobState, JobStatus, PipelineConfig, PipelinePhase

_percorsi.aggiungi_src()
from process_control import ProcessRegistry  # noqa: E402

TERMINAL_OR_INACTIVE = {JobState.PAUSED.value, JobState.STOPPED.value, JobState.COMPLETED.value, JobState.FAILED.value}
ACTIVE_STATES = {JobState.QUEUED.value, JobState.RUNNING.value, JobState.PAUSING.value, JobState.STOPPING.value}


def utc_now_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def write_job_state_atomic(case_dir: str, status: JobStatus) -> None:
    """Scrive ``<case_dir>/job_state.json`` in modo atomico via file temporaneo + fsync + replace."""
    os.makedirs(case_dir, exist_ok=True)
    tmp_path = os.path.join(case_dir, ".job_state.json.tmp")
    dest_path = os.path.join(case_dir, "job_state.json")
    payload = json.dumps(status.model_dump(mode="json"), ensure_ascii=False, indent=2)
    with open(tmp_path, "w", encoding="utf-8") as fh:
        fh.write(payload)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp_path, dest_path)


class JobWarningHandler(logging.Handler):
    """Cattura gli ultimi avvisi WARNING+ del thread/worker di un job (anello max 50)."""

    def __init__(self, maxlen: int = 50):
        super().__init__(level=logging.WARNING)
        self._lock = threading.Lock()
        self._buf: deque[str] = deque(maxlen=maxlen)

    def seed(self, existing: list[str]) -> None:
        with self._lock:
            self._buf.clear()
            for item in (existing or [])[-self._buf.maxlen:]:
                self._buf.append(str(item))

    def emit(self, record: logging.LogRecord) -> None:
        msg = f"{record.name}: {record.getMessage()}"[:300]
        with self._lock:
            self._buf.append(msg)

    def snapshot(self) -> list[str]:
        with self._lock:
            return list(self._buf)


class JobController:
    """Controllo cooperativo per un'esecuzione attiva in memoria."""

    def __init__(self, case_id: str, job_id: str, owner_token: str, elapsed_base: float = 0.0):
        self.case_id = case_id
        self.job_id = job_id
        self.owner_token = owner_token
        self.pause_event = threading.Event()
        self.stop_event = threading.Event()
        self.done_event = threading.Event()
        self.proc_registry = ProcessRegistry()
        self.warning_handler = JobWarningHandler()
        self._lock = threading.Lock()
        self.elapsed_base = float(elapsed_base or 0.0)
        self._run_started: float | None = None
        self.future: Future | None = None

    def mark_started(self) -> None:
        with self._lock:
            if self._run_started is None:
                self._run_started = time.monotonic()

    def current_elapsed(self) -> float:
        with self._lock:
            if self._run_started is None:
                return round(self.elapsed_base, 3)
            return round(self.elapsed_base + (time.monotonic() - self._run_started), 3)

    def finalize_elapsed(self) -> float:
        with self._lock:
            if self._run_started is not None:
                self.elapsed_base += time.monotonic() - self._run_started
                self._run_started = None
            return round(self.elapsed_base, 3)

    def should_stop(self) -> bool:
        return self.pause_event.is_set() or self.stop_event.is_set() or self.proc_registry.is_stopped

    def request_pause(self) -> None:
        self.pause_event.set()

    def request_stop(self) -> None:
        self.stop_event.set()
        self.proc_registry.terminate_all(grace_seconds=3.0)


def status_from_row(case_id: str, row: dict, controller: JobController | None = None) -> JobStatus:
    processed = int(row.get("processed_items") or 0)
    total = int(row.get("total_items") or 0)
    # F10: % pesata sul costo stimato (media/cancellati/plaso pesano piu' di db_app) quando i pesi
    # sono presenti; fallback al conteggio item per compatibilita' coi job precedenti.
    tot_w = float(row.get("total_weight") or 0.0)
    proc_w = float(row.get("processed_weight") or 0.0)
    if tot_w > 0:
        pct = round(min(100.0, (proc_w * 100.0) / tot_w), 2)
    elif total > 0:
        pct = round(min(100.0, (processed * 100.0) / total), 2)
    else:
        pct = 100.0 if row.get("state") == JobState.COMPLETED.value else 0.0
    elapsed = controller.current_elapsed() if controller is not None else float(row.get("elapsed_seconds") or 0.0)
    warnings = controller.warning_handler.snapshot() if controller is not None else list(row.get("recent_warnings") or [])
    return JobStatus(
        job_id=row["job_id"],
        case_id=case_id,
        input_path=row.get("input_path") or "",
        state=JobState(row["state"]),
        phase=PipelinePhase(row["phase"]),
        config=row.get("config") or {},
        current_evidence=row.get("current_evidence"),
        current_extractor=row.get("current_extractor"),
        current_item=row.get("current_item"),
        processed_items=processed,
        total_items=total,
        progress_percent=pct,
        elapsed_seconds=elapsed,
        error_count=int(row.get("error_count") or 0),
        last_error=row.get("last_error"),
        recent_warnings=warnings,
        coverage=row.get("coverage") or {},
        export_id=row.get("export_id"),
        created_at=row["created_at"],
        started_at=row.get("started_at"),
        updated_at=row["updated_at"],
        finished_at=row.get("finished_at"),
    )


class JobManager:
    """Gestisce l'esecuzione asincrona, il controllo cooperativo e la ripresa dei job."""

    def __init__(self, max_concurrent_jobs: int = 2):
        self.owner_token = uuid.uuid4().hex
        self._lock = threading.RLock()
        self._controllers: dict[tuple[str, str], JobController] = {}
        self._passwords: dict[tuple[str, str], dict[str, str]] = {}
        self._executor = ThreadPoolExecutor(max_workers=max(1, int(max_concurrent_jobs or 1)),
                                            thread_name_prefix="tir_tes_job")
        self._shutdown = False

    def _active_for_case(self, case_id: str) -> JobController | None:
        for (cid, _jid), ctrl in self._controllers.items():
            if cid == case_id and not ctrl.done_event.is_set():
                return ctrl
        return None

    def get_controller(self, case_id: str, job_id: str) -> JobController | None:
        with self._lock:
            ctrl = self._controllers.get((case_id, job_id))
            if ctrl is not None and not ctrl.done_event.is_set():
                return ctrl
            return None

    def submit_new(
        self,
        caso,
        case_id: str,
        case_dir: str,
        input_path: str,
        config: PipelineConfig,
        worker_fn,
    ) -> JobStatus:
        with self._lock:
            if self._shutdown:
                raise JobStateError("JobManager arrestato")
            active = self._active_for_case(case_id)
            if active is not None:
                raise JobConflictError(f"esiste gia' un job attivo ({active.job_id}) per il caso '{case_id}'")
            for existing in caso.lista_jobs():
                if existing["state"] in ACTIVE_STATES and existing.get("owner_token") == self.owner_token:
                    raise JobConflictError(
                        f"esiste gia' un job attivo ({existing['job_id']}) per il caso '{case_id}'"
                    )

            job_id = uuid.uuid4().hex[:12]
            now = utc_now_iso()
            row = {
                "job_id": job_id,
                "input_path": str(input_path),
                "state": JobState.QUEUED.value,
                "phase": PipelinePhase.DISCOVERY.value,
                "config": config.sanitized_dict(),
                "current_evidence": None,
                "current_extractor": None,
                "current_item": None,
                "processed_items": 0,
                "total_items": 0,
                "error_count": 0,
                "last_error": None,
                "recent_warnings": [],
                "coverage": {},
                "export_id": None,
                "elapsed_seconds": 0.0,
                "owner_token": self.owner_token,
                "created_at": now,
                "started_at": None,
                "updated_at": now,
                "finished_at": None,
            }
            caso.salva_job(row)
            ctrl = JobController(case_id, job_id, self.owner_token, elapsed_base=0.0)
            self._controllers[(case_id, job_id)] = ctrl
            self._passwords[(case_id, job_id)] = dict(config.passwords or {})
            status = status_from_row(case_id, row, ctrl)
            write_job_state_atomic(case_dir, status)
            ctrl.future = self._executor.submit(
                self._run_wrapper, case_id, job_id, case_dir, config, dict(config.passwords or {}), ctrl, worker_fn
            )
            return status

    def submit_resume(
        self,
        caso,
        case_id: str,
        case_dir: str,
        job_id: str | None,
        passwords: dict[str, str] | None,
        worker_fn,
    ) -> JobStatus:
        with self._lock:
            if self._shutdown:
                raise JobStateError("JobManager arrestato")
            active = self._active_for_case(case_id)
            if active is not None:
                raise JobConflictError(f"il job '{active.job_id}' e' gia' in esecuzione")

            if job_id is None:
                jobs = caso.lista_jobs()
                if not jobs:
                    raise JobNotFoundError(f"nessun job trovato per il caso '{case_id}'")
                row = next((j for j in jobs if j["state"] != JobState.COMPLETED.value), jobs[0])
                job_id = row["job_id"]
            else:
                row = caso.leggi_job(job_id)
                if row is None:
                    raise JobNotFoundError(f"job '{job_id}' non trovato nel caso '{case_id}'")

            if row["state"] == JobState.COMPLETED.value:
                raise JobStateError(f"il job '{job_id}' e' gia' completato")

            # Se era rimasto in RUNNING/PAUSING/STOPPING/QUEUED da un processo morto (crash), e' riprendibile
            cfg_dict = dict(row.get("config") or {})
            cfg_dict.pop("password_keys", None)
            merged_pw = dict(self._passwords.get((case_id, job_id)) or {})
            if passwords:
                merged_pw.update(passwords)
            self._passwords[(case_id, job_id)] = merged_pw
            config = PipelineConfig(**cfg_dict, passwords=merged_pw)

            now = utc_now_iso()
            row["state"] = JobState.QUEUED.value
            row["owner_token"] = self.owner_token
            row["finished_at"] = None
            row["last_error"] = None
            row["updated_at"] = now
            caso.salva_job(row)

            ctrl = JobController(case_id, job_id, self.owner_token, elapsed_base=float(row.get("elapsed_seconds") or 0.0))
            ctrl.warning_handler.seed(row.get("recent_warnings") or [])
            self._controllers[(case_id, job_id)] = ctrl
            status = status_from_row(case_id, row, ctrl)
            write_job_state_atomic(case_dir, status)
            ctrl.future = self._executor.submit(
                self._run_wrapper, case_id, job_id, case_dir, config, merged_pw, ctrl, worker_fn
            )
            return status

    def _run_wrapper(self, case_id, job_id, case_dir, config, passwords, ctrl: JobController, worker_fn) -> None:
        base_log = logging.getLogger("tir_tes")
        base_log.addHandler(ctrl.warning_handler)
        try:
            worker_fn(case_id, job_id, case_dir, config, passwords, ctrl)
        finally:
            base_log.removeHandler(ctrl.warning_handler)
            ctrl.done_event.set()

    def pause(self, caso, case_id: str, case_dir: str, job_id: str) -> JobStatus:
        with self._lock:
            row = caso.leggi_job(job_id)
            if row is None:
                raise JobNotFoundError(f"job '{job_id}' non trovato")
            ctrl = self.get_controller(case_id, job_id)
            if ctrl is None:
                if row["state"] == JobState.PAUSED.value:
                    return status_from_row(case_id, row)
                raise JobStateError(f"impossibile mettere in pausa un job in stato {row['state']}")
            ctrl.request_pause()
            if row["state"] in (JobState.QUEUED.value, JobState.RUNNING.value):
                row["state"] = JobState.PAUSING.value
                row["updated_at"] = utc_now_iso()
                caso.salva_job(row)
                st = status_from_row(case_id, row, ctrl)
                write_job_state_atomic(case_dir, st)
                return st
            return status_from_row(case_id, row, ctrl)

    def stop(self, caso, case_id: str, case_dir: str, job_id: str) -> JobStatus:
        with self._lock:
            row = caso.leggi_job(job_id)
            if row is None:
                raise JobNotFoundError(f"job '{job_id}' non trovato")
            ctrl = self.get_controller(case_id, job_id)
            if ctrl is None:
                if row["state"] == JobState.PAUSED.value:
                    row["state"] = JobState.STOPPED.value
                    row["finished_at"] = utc_now_iso()
                    row["updated_at"] = row["finished_at"]
                    caso.salva_job(row)
                    st = status_from_row(case_id, row)
                    write_job_state_atomic(case_dir, st)
                    return st
                if row["state"] in (JobState.RUNNING.value, JobState.PAUSING.value, JobState.QUEUED.value):
                    # Processo precedente caduto: transizione diretta a STOPPED
                    row["state"] = JobState.STOPPED.value
                    row["finished_at"] = utc_now_iso()
                    row["updated_at"] = row["finished_at"]
                    caso.salva_job(row)
                    st = status_from_row(case_id, row)
                    write_job_state_atomic(case_dir, st)
                    return st
                if row["state"] == JobState.STOPPED.value:
                    return status_from_row(case_id, row)
                raise JobStateError(f"impossibile fermare un job in stato {row['state']}")

            ctrl.request_stop()
            row["state"] = JobState.STOPPING.value
            row["updated_at"] = utc_now_iso()
            caso.salva_job(row)
            st = status_from_row(case_id, row, ctrl)
            write_job_state_atomic(case_dir, st)
            return st

    def wait(self, case_id: str, job_id: str, timeout: float | None = None) -> bool:
        with self._lock:
            ctrl = self._controllers.get((case_id, job_id))
        if ctrl is None:
            return True
        return ctrl.done_event.wait(timeout=timeout)

    def shutdown(self, *, stop_running: bool = False, timeout: float = 10.0) -> None:
        with self._lock:
            self._shutdown = True
            ctrls = [c for c in self._controllers.values() if not c.done_event.is_set()]
        for c in ctrls:
            if stop_running:
                c.request_stop()
            else:
                c.request_pause()
        deadline = time.monotonic() + max(0.0, timeout)
        for c in ctrls:
            rem = max(0.0, deadline - time.monotonic())
            c.done_event.wait(timeout=rem)
        self._executor.shutdown(wait=False, cancel_futures=True)
