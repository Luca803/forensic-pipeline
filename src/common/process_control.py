"""Gestione cooperativa e sicura dei sottoprocessi esterni per i job forensi.

Consente ai job asincroni (`JobController`) di tracciare i sottoprocessi lanciati da
runner/estrattori (es. ``blkls``, ``foremost``, ``log2timeline``, ``psort``, Tika) anche
attraverso pool di thread grazie a ``contextvars``, e di terminarli con SIGTERM -> SIGKILL
su richiesta di stop.
"""
from __future__ import annotations

import contextlib
import contextvars
import subprocess
import threading
import time


class ProcessCancelledError(RuntimeError):
    """Sollevata quando un sottoprocesso viene interrotto dallo stop del job."""


active_process_registry: contextvars.ContextVar["ProcessRegistry | None"] = contextvars.ContextVar(
    "tir_tes_process_registry", default=None
)


class ProcessRegistry:
    """Registro thread-safe dei ``subprocess.Popen`` attivi per un singolo job."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._procs: set[subprocess.Popen] = set()
        self._stopped = threading.Event()

    @property
    def is_stopped(self) -> bool:
        return self._stopped.is_set()

    @property
    def stop_event(self) -> threading.Event:
        return self._stopped

    def mark_stopped(self) -> None:
        self._stopped.set()

    def register(self, proc: subprocess.Popen) -> None:
        with self._lock:
            if self._stopped.is_set():
                try:
                    if proc.poll() is None:
                        proc.terminate()
                        try:
                            proc.wait(timeout=0.5)
                        except subprocess.TimeoutExpired:
                            proc.kill()
                            proc.wait(timeout=0.5)
                except Exception:
                    pass
                raise ProcessCancelledError("job fermato prima dell'avvio del sottoprocesso")
            self._procs.add(proc)

    def unregister(self, proc: subprocess.Popen) -> None:
        with self._lock:
            self._procs.discard(proc)

    def active_count(self) -> int:
        with self._lock:
            return sum(1 for p in self._procs if p.poll() is None)

    def terminate_all(self, grace_seconds: float = 3.0) -> int:
        """Invia terminate (SIGTERM) a tutti i sottoprocessi attivi e scala a kill (SIGKILL)."""
        self._stopped.set()
        with self._lock:
            snapshot = list(self._procs)

        terminated = 0
        alive: list[subprocess.Popen] = []
        for proc in snapshot:
            try:
                if proc.poll() is None:
                    proc.terminate()
                    terminated += 1
                    alive.append(proc)
            except Exception:
                pass

        deadline = time.monotonic() + max(0.0, float(grace_seconds))
        for proc in alive:
            rem = max(0.0, deadline - time.monotonic())
            try:
                proc.wait(timeout=rem)
            except subprocess.TimeoutExpired:
                try:
                    proc.kill()
                    proc.wait(timeout=1.0)
                except Exception:
                    pass
            except Exception:
                pass
        return terminated


@contextlib.contextmanager
def bind_process_registry(registry: ProcessRegistry | None):
    """Associa ``registry`` al contesto corrente (propagabile ai worker thread)."""
    token = active_process_registry.set(registry)
    try:
        yield registry
    finally:
        active_process_registry.reset(token)


def run_tracked_subprocess(
    cmd,
    *,
    timeout: float | None = None,
    text: bool = True,
    check: bool = False,
    capture_output: bool = True,
    **popen_kwargs,
) -> subprocess.CompletedProcess:
    """Esegue ``cmd`` come ``subprocess.run``, ma registrando il ``Popen`` nel
    ``ProcessRegistry`` attivo per consentire la terminazione immediata su stop.
    """
    kwargs = dict(popen_kwargs)
    if capture_output:
        kwargs.setdefault("stdout", subprocess.PIPE)
        kwargs.setdefault("stderr", subprocess.PIPE)
    kwargs["text"] = text

    reg = active_process_registry.get()
    if reg is not None and reg.is_stopped:
        raise ProcessCancelledError("esecuzione annullata prima di avviare il sottoprocesso")

    proc = subprocess.Popen(cmd, **kwargs)
    if reg is not None:
        reg.register(proc)

    result: dict[str, object] = {"stdout": "" if text else b"", "stderr": "" if text else b"", "exc": None}
    done = threading.Event()

    def _communicate() -> None:
        try:
            out, err = proc.communicate()
            result["stdout"] = out
            result["stderr"] = err
        except Exception as exc:  # pragma: no cover - defensive
            result["exc"] = exc
        finally:
            done.set()

    reader = threading.Thread(target=_communicate, daemon=True)
    reader.start()

    deadline = (time.monotonic() + timeout) if timeout is not None else None
    try:
        while not done.wait(timeout=0.05):
            if reg is not None and reg.is_stopped:
                reg.terminate_all(grace_seconds=2.0)
                done.wait(timeout=2.0)
                raise ProcessCancelledError(f"sottoprocesso {cmd[0]!r} terminato dallo stop")
            if deadline is not None and time.monotonic() > deadline:
                try:
                    proc.kill()
                except Exception:
                    pass
                done.wait(timeout=2.0)
                raise subprocess.TimeoutExpired(
                    cmd, timeout, output=result["stdout"], stderr=result["stderr"]
                )
    finally:
        if reg is not None:
            reg.unregister(proc)

    if result["exc"] is not None:
        raise result["exc"]  # type: ignore[misc]
    if reg is not None and reg.is_stopped:
        raise ProcessCancelledError(f"sottoprocesso {cmd[0]!r} interrotto dallo stop")

    res = subprocess.CompletedProcess(
        args=cmd,
        returncode=proc.returncode,
        stdout=result["stdout"],
        stderr=result["stderr"],
    )
    if check and res.returncode != 0:
        raise subprocess.CalledProcessError(
            res.returncode, cmd, output=res.stdout, stderr=res.stderr
        )
    return res
