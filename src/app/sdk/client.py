"""Client pubblico ad alto livello per orchestrare casi e pipeline forensi ``tir-tes``."""
from __future__ import annotations

import json
import os
import re
import shutil
from typing import Sequence
import uuid

from ..motore.caso import Caso, NOME_DB
from ..motore.esporta import esporta_caso
from ..motore.facciata import Facciata
from .exceptions import (
    CaseExistsError,
    CaseNotFoundError,
    InvalidPathError,
    JobNotFoundError,
)
from .jobs import JobManager, status_from_row
from .models import (
    CaseInfo,
    CaseSummary,
    EvidenceInfo,
    ExportResult,
    FileInfo,
    FileListResult,
    JobState,
    JobStatus,
    PipelineConfig,
    RecordItem,
    SearchFilters,
    SearchResult,
)
from .pipeline import esegui_pipeline

_RE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")


class ForensicsClient:
    """Libreria Python embeddable per la gestione completa di casi e pipeline forensi."""

    def __init__(
        self,
        cases_root: str | os.PathLike,
        *,
        allowed_input_roots: Sequence[str | os.PathLike] | None = None,
        max_concurrent_jobs: int = 2,
    ) -> None:
        self.cases_root = os.path.realpath(os.path.expanduser(str(cases_root)))
        os.makedirs(self.cases_root, exist_ok=True)
        self.allowed_input_roots: list[str] | None = (
            [os.path.realpath(os.path.expanduser(str(r))) for r in allowed_input_roots]
            if allowed_input_roots is not None
            else None
        )
        self._jobs = JobManager(max_concurrent_jobs=max_concurrent_jobs)
        self._facciata = Facciata()

    # ---------- validazione & risoluzione sicura percorsi ----------
    def _validate_id(self, val: str, kind: str = "case_id") -> str:
        if not isinstance(val, str) or not _RE_ID.fullmatch(val):
            raise InvalidPathError(f"{kind} non valido: {val!r}")
        if val in (".", "..") or ".." in val:
            raise InvalidPathError(f"{kind} non valido: {val!r}")
        return val

    def _case_dir(self, case_id: str) -> str:
        cid = self._validate_id(case_id, "case_id")
        cand = os.path.realpath(os.path.join(self.cases_root, cid))
        if os.path.commonpath([self.cases_root, cand]) != self.cases_root or cand == self.cases_root:
            raise InvalidPathError(f"case_id fuori dalla radice dei casi: {case_id!r}")
        return cand

    def _open_caso(self, case_id: str) -> tuple[str, Caso]:
        cdir = self._case_dir(case_id)
        if not os.path.isfile(os.path.join(cdir, NOME_DB)):
            raise CaseNotFoundError(f"caso '{case_id}' non trovato")
        return cdir, Caso.apri(cdir)

    def _validate_input_path(self, input_path: str | os.PathLike) -> str:
        if not input_path:
            raise InvalidPathError("input_path vuoto")
        real_in = os.path.realpath(os.path.expanduser(str(input_path)))
        if self.allowed_input_roots is not None:
            ok = False
            for r in self.allowed_input_roots:
                try:
                    if os.path.commonpath([r, real_in]) == r:
                        ok = True
                        break
                except ValueError:
                    continue
            if not ok:
                raise InvalidPathError(f"input_path fuori dalle radici consentite: {input_path!r}")
        if not os.path.exists(real_in):
            raise InvalidPathError(f"input_path inesistente: {input_path!r}")
        return real_in

    # ---------- navigazione file (read-only, ingabbiata) ----------
    def list_fs_roots(self) -> list[dict]:
        """Radici consentite (``allowed_input_roots``); lista vuota se non configurate."""
        return [
            {"path": r, "name": os.path.basename(r.rstrip(os.sep)) or r}
            for r in (self.allowed_input_roots or [])
        ]

    def list_fs_entries(self, path: str | os.PathLike) -> list[dict]:
        """Voci di una cartella interna alle radici consentite; ``PermissionError`` se fuori."""
        real = os.path.realpath(os.path.expanduser(str(path)))
        ok = False
        for r in self.allowed_input_roots or []:
            try:
                if os.path.commonpath([r, real]) == r:
                    ok = True
                    break
            except ValueError:
                continue
        if not ok:
            raise PermissionError(f"path fuori dalle radici consentite: {str(path)!r}")
        if not os.path.isdir(real):
            raise FileNotFoundError(f"cartella inesistente: {str(path)!r}")
        out: list[dict] = []
        with os.scandir(real) as it:
            for e in it:
                is_dir = e.is_dir()
                try:
                    size = None if is_dir else e.stat().st_size
                except OSError:
                    size = None
                out.append({"name": e.name, "path": os.path.join(real, e.name), "is_dir": is_dir, "size": size})
        out.sort(key=lambda d: (not d["is_dir"], d["name"].lower()))
        return out

    # ---------- ciclo di vita del caso ----------
    def create_case(
        self,
        name: str,
        *,
        case_id: str | None = None,
        notes: str = "",
    ) -> CaseInfo:
        cid = self._validate_id(case_id, "case_id") if case_id is not None else uuid.uuid4().hex
        cdir = self._case_dir(cid)
        if os.path.exists(os.path.join(cdir, NOME_DB)):
            raise CaseExistsError(f"esiste gia' un caso '{cid}'")
        os.makedirs(os.path.join(cdir, "artifacts"), exist_ok=True)
        os.makedirs(os.path.join(cdir, "exports"), exist_ok=True)
        try:
            caso = Caso.crea(cdir, name or cid, note=notes)
        except FileExistsError as exc:
            raise CaseExistsError(f"esiste gia' un caso '{cid}'") from exc
        try:
            meta = caso.leggi_caso_meta()
        finally:
            caso.chiudi()
        # Inizializza il log strutturato del caso
        open(os.path.join(cdir, "case_audit.log"), "a", encoding="utf-8").close()
        return CaseInfo(
            case_id=cid,
            name=meta["nome"],
            case_dir=cdir,
            created_at=meta["creato"],
            notes=meta["note"],
            evidence_count=0,
            file_count=0,
            record_count=0,
        )

    def _summary_from_open(self, case_id: str, cdir: str, caso: Caso) -> tuple[CaseSummary, list[JobStatus]]:
        meta = caso.leggi_caso_meta()
        jobs_raw = caso.lista_jobs()
        jobs = [
            status_from_row(case_id, r, self._jobs.get_controller(case_id, r["job_id"]))
            for r in jobs_raw
        ]
        latest = jobs[0] if jobs else None
        summary = CaseSummary(
            case_id=case_id,
            name=meta["nome"],
            case_dir=cdir,
            created_at=meta["creato"],
            notes=meta["note"],
            evidence_count=caso.conta("evidenze"),
            file_count=caso.conta("voci"),
            record_count=caso.conta("record"),
            latest_job_id=latest.job_id if latest else None,
            latest_job_state=latest.state if latest else None,
        )
        return summary, jobs

    def get_case(self, case_id: str) -> CaseInfo:
        cdir, caso = self._open_caso(case_id)
        try:
            summary, jobs = self._summary_from_open(case_id, cdir, caso)
            evs = []
            for e in caso.leggi_evidenze_modelli():       # F12: aggregati per-evidenza (niente ri-estrazione)
                per_tipo = caso.conta_tipi(e.id)
                dmin, dmax = caso.intervallo_date(e.id)
                evs.append(EvidenceInfo(
                    id=e.id, percorso=e.percorso, formato=e.formato, strato=e.strato,
                    adattatore=e.adattatore, cifrato=e.cifrato, gestito=e.gestito,
                    motivo=e.motivo, meta=e.meta or {},
                    record_count=sum(per_tipo.values()),
                    record_counts_by_type=per_tipo,
                    deleted_count=caso.conta_cancellati(e.id),
                    apps=caso.app_distinte(e.id),
                    date_min=dmin, date_max=dmax,
                ))
            by_type = caso.conta_tipi()
            return CaseInfo(
                **summary.model_dump(),
                evidence=evs,
                record_counts_by_type=by_type,
                jobs=jobs,
            )
        finally:
            caso.chiudi()

    def stima_preview(self, input_path: str, config: PipelineConfig) -> tuple[dict, list[dict]]:
        """Inventario-preview PRIMA dell'estrazione: scopre le evidenze e le inventaria (senza
        estrarre né scrivere nel caso) e conta, per estrattore, quante voci sono applicabili
        -> `conteggi` {nome: n|None} per `stima_tempi`. Ritorna (conteggi, info-evidenze)."""
        from ..motore import riconoscimento
        from ..motore.adattatori import adattatore_per
        from .pipeline import _risolvi_password
        evidenze = riconoscimento.scopri(input_path, includi_file_sciolti=True)
        conteggi: dict = {}
        info: list[dict] = []
        for ev in [e for e in evidenze if e.gestito]:
            ad = adattatore_per(ev.adattatore)
            pw = _risolvi_password(ev, config.passwords)
            voci: list = []
            errore = None
            if ad is None:
                errore = "adattatore non disponibile"
            else:
                try:
                    voci = ad.inventario(ev, pw, con_hash=False)   # veloce: solo metadati, niente hash
                except Exception as exc:                           # es. evidenza cifrata senza password
                    errore = f"{type(exc).__name__}: {exc}"
            for nome, n in self._facciata.estraibili(ev, voci).items():
                conteggi[nome] = None if n is None else (conteggi.get(nome) or 0) + n
            info.append({"id": ev.id, "formato": ev.formato, "cifrato": bool(ev.cifrato),
                         "adattatore": ev.adattatore, "n_voci": len(voci), "errore": errore})
        return conteggi, info

    def stima_tempi(self, counts: dict, config: PipelineConfig) -> dict:
        """Stima CONSERVATIVA (sec_min, sec_max, dominante) dai conteggi di `stima_preview` e dalla
        config (estrattori scelti + n. thread). Solo calcolo, nessun inventario -> ricalcolo istantaneo
        sui toggle. Specchio di `seleziona_estrattori` per i soli estrattori con un costo in stima.py."""
        from ..motore import stima
        counts = counts or {}
        sel: list[str] = []
        if config.extract_document_text and counts.get("testo"):
            sel.append("testo")
        if counts.get("media"):                                    # media gira sempre se ci sono immagini
            sel.append("media")
        if config.extract_app_dbs and counts.get("db_app"):
            sel.append("db_app")
        if config.extract_deleted_sqlite and counts.get("cancellati"):
            sel.append("cancellati")
        if config.extract_windows_artifacts and "artefatti_win" in counts:
            sel.append("artefatti_win")
        if config.run_plaso and "plaso" in counts:
            sel.append("plaso")
        lo, hi, dom = stima.stima_intervallo(counts, sel, workers=config.max_workers)
        return {"sec_min": round(lo, 1), "sec_max": round(hi, 1),
                "testo_min": stima.tempo_umano(lo), "testo_max": stima.tempo_umano(hi),
                "dominante": dom, "n_dominante": counts.get(dom)}

    def rename_case(self, case_id: str, name: str) -> CaseInfo:
        """Rinomina un caso esistente e ritorna il ``CaseInfo`` aggiornato.

        Nome vuoto o composto solo da spazi -> ``InvalidPathError``;
        caso inesistente -> ``CaseNotFoundError`` (via ``_open_caso``).
        """
        if not isinstance(name, str) or not name.strip():
            raise InvalidPathError("nome del caso vuoto")
        _cdir, caso = self._open_caso(case_id)
        try:
            caso.rinomina(name)
        finally:
            caso.chiudi()
        return self.get_case(case_id)

    def delete_case(self, case_id: str) -> None:
        """Elimina (irreversibilmente) la cartella del caso, ingabbiata in ``cases_root``.

        Caso inesistente -> ``CaseNotFoundError``.
        """
        cdir = self._case_dir(case_id)
        if not os.path.isfile(os.path.join(cdir, NOME_DB)):
            raise CaseNotFoundError(f"caso '{case_id}' non trovato")
        shutil.rmtree(cdir)

    def list_cases(self) -> list[CaseSummary]:
        out: list[CaseSummary] = []
        if not os.path.isdir(self.cases_root):
            return out
        for entry in sorted(os.scandir(self.cases_root), key=lambda e: e.name):
            if not entry.is_dir():
                continue
            if not os.path.isfile(os.path.join(entry.path, NOME_DB)):
                continue
            try:
                _cdir, caso = self._open_caso(entry.name)
            except Exception:
                continue
            try:
                summary, _ = self._summary_from_open(entry.name, entry.path, caso)
                out.append(summary)
            finally:
                caso.chiudi()
        return out

    # ---------- query su evidenze, file, record e artefatti ----------
    def list_evidence(self, case_id: str) -> list[EvidenceInfo]:
        _cdir, caso = self._open_caso(case_id)
        try:
            return [
                EvidenceInfo(
                    id=e.id, percorso=e.percorso, formato=e.formato, strato=e.strato,
                    adattatore=e.adattatore, cifrato=e.cifrato, gestito=e.gestito,
                    motivo=e.motivo, meta=e.meta or {},
                )
                for e in caso.leggi_evidenze_modelli()
            ]
        finally:
            caso.chiudi()

    def list_files(
        self,
        case_id: str,
        *,
        evidence_id: str | None = None,
        category: str | None = None,
        deleted_only: bool = False,
        useful_only: bool = False,
        limit: int = 100,
        offset: int = 0,
    ) -> FileListResult:
        _cdir, caso = self._open_caso(case_id)
        try:
            voci, tot = caso.leggi_voci_filtrate(
                evidenza_id=evidence_id,
                categoria=category,
                solo_cancellati=deleted_only,
                solo_utili=useful_only,
                limite=limit,
                offset=offset,
            )
            items = [
                FileInfo(
                    id=v.id, evidenza_id=v.evidenza_id, percorso=v.percorso, tipo=v.tipo,
                    dimensione=v.dimensione, mime=v.mime, categoria=v.categoria,
                    utilita=v.utilita, motivo_utilita=v.motivo_utilita,
                    cancellato=v.cancellato, cifrato=v.cifrato,
                    date=v.date, hash=v.hash, sorgente=v.sorgente, extra=v.extra,
                )
                for v in voci
            ]
            return FileListResult(case_id=case_id, total=tot, limit=limit, offset=offset, items=items)
        finally:
            caso.chiudi()

    def search_records(
        self,
        case_id: str,
        *,
        query: str | None = None,
        filters: SearchFilters | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> SearchResult:
        _cdir, caso = self._open_caso(case_id)
        try:
            f_dict = filters.to_caso_dict() if filters is not None else None
            tot = caso.conta_query(f_dict, query or None)
            rows = caso.query(f_dict, query or None, limite=limit, offset=offset)
            items = [
                RecordItem(
                    id=r["id"],
                    evidenza_id=r["evidenza_id"],
                    voce_id=r.get("voce_id"),
                    tipo_record=r["tipo_record"],
                    estrattore=r["estrattore"],
                    data=r.get("data"),
                    cancellato=bool(r.get("cancellato")),
                    provenienza=json.loads(r["provenienza_json"]) if r.get("provenienza_json") else {},
                    dati=json.loads(r["dati_json"]) if r.get("dati_json") else {},
                )
                for r in rows
            ]
            return SearchResult(case_id=case_id, total=tot, limit=limit, offset=offset, items=items)
        finally:
            caso.chiudi()

    def read_artifact(self, case_id: str, relative_path: str) -> bytes:
        cdir, caso = self._open_caso(case_id)
        caso.chiudi()
        rel = str(relative_path or "").replace("\\", "/").lstrip("/")
        if not (rel.startswith("artifacts/") or rel.startswith("carvati/") or rel.startswith("telegram_desktop/")):
            rel = f"artifacts/{rel}"
        try:
            return self._facciata.leggi_carvato(cdir, rel)
        except ValueError as exc:
            raise InvalidPathError(str(exc)) from exc

    def read_evidence_file(
        self, case_id: str, voce_id: str, password: str | None = None
    ) -> tuple[bytes, str | None]:
        """Byte grezzi di una voce letti ON-DEMAND dall'evidenza (anteprima media nella UI).

        I record ``media``/file non copiano i byte nel caso (``artifacts/`` resta vuota): il
        motore li rilegge aprendo l'adattatore dell'evidenza via ``facciata.leggi_bytes``.

        ``voce`` inesistente -> ``FileNotFoundError`` (404); voce senza byte (cartella o
        artefatto FS, ``sorgente is None``) -> ``InvalidPathError`` (400). Ritorna
        ``(byte, mime)`` con il mime della voce (può essere ``None``).
        """
        if not isinstance(voce_id, str) or not voce_id:
            raise InvalidPathError(f"voce_id non valido: {voce_id!r}")
        _cdir, caso = self._open_caso(case_id)
        try:
            voce = caso.leggi_voce(voce_id)
            if voce is None:
                raise FileNotFoundError(f"voce '{voce_id}' non trovata nel caso '{case_id}'")
            if voce.sorgente is None:
                raise InvalidPathError("voce senza byte (cartella/artefatto)")
            evidenza = next(
                (e for e in caso.leggi_evidenze_modelli() if e.id == voce.evidenza_id), None
            )
        finally:
            caso.chiudi()
        if evidenza is None:
            raise FileNotFoundError(
                f"evidenza '{voce.evidenza_id}' non trovata nel caso '{case_id}'"
            )
        data = self._facciata.leggi_bytes(evidenza, voce, password)
        return data, voce.mime

    # ---------- export ----------
    def export_case(
        self,
        case_id: str,
        *,
        export_id: str | None = None,
        include_structure: bool = True,
        include_content: bool = True,
        useful_only: bool = False,
        filters: SearchFilters | None = None,
    ) -> ExportResult:
        eid = self._validate_id(export_id, "export_id") if export_id is not None else uuid.uuid4().hex[:12]
        cdir, caso = self._open_caso(case_id)
        try:
            out_dir = os.path.realpath(os.path.join(cdir, "exports", eid))
            exports_root = os.path.realpath(os.path.join(cdir, "exports"))
            if os.path.commonpath([exports_root, out_dir]) != exports_root:
                raise InvalidPathError(f"export_id fuori radice: {eid!r}")
            f_dict = filters.to_caso_dict() if filters is not None else None
            man = esporta_caso(
                caso,
                out_dir,
                struttura=include_structure,
                contenuto=include_content,
                solo_utili=useful_only,
                filtri=f_dict,
            )
            return ExportResult(
                case_id=case_id,
                export_id=eid,
                export_dir=out_dir,
                manifest=man,
                sha256=man.get("sha256") or {},
            )
        finally:
            caso.chiudi()

    def get_export_manifest(self, case_id: str, export_id: str) -> ExportResult:
        cdir, caso = self._open_caso(case_id)
        caso.chiudi()
        eid = self._validate_id(export_id, "export_id")
        out_dir = os.path.realpath(os.path.join(cdir, "exports", eid))
        man_path = os.path.join(out_dir, "manifest.json")
        if not os.path.isfile(man_path):
            raise FileNotFoundError(f"manifest export '{eid}' non trovato")
        with open(man_path, encoding="utf-8") as fh:
            man = json.load(fh)
        return ExportResult(
            case_id=case_id,
            export_id=eid,
            export_dir=out_dir,
            manifest=man,
            sha256=man.get("sha256") or {},
        )

    def resolve_export_file(self, case_id: str, export_id: str, filename: str) -> str:
        cdir, caso = self._open_caso(case_id)
        caso.chiudi()
        eid = self._validate_id(export_id, "export_id")
        if filename not in ("documenti.jsonl", "albero.md", "manifest.json"):
            raise InvalidPathError(f"file di export non consentito: {filename!r}")
        p = os.path.realpath(os.path.join(cdir, "exports", eid, filename))
        base = os.path.realpath(os.path.join(cdir, "exports", eid))
        if os.path.commonpath([base, p]) != base or not os.path.isfile(p):
            raise FileNotFoundError(f"file export '{filename}' non trovato")
        return p

    # ---------- esecuzione e controllo pipeline ----------
    def start_pipeline(
        self,
        case_id: str,
        input_path: str | os.PathLike,
        config: PipelineConfig | None = None,
    ) -> JobStatus:
        real_in = self._validate_input_path(input_path)
        cfg = config if config is not None else PipelineConfig()
        cdir, caso = self._open_caso(case_id)
        try:
            return self._jobs.submit_new(caso, case_id, cdir, real_in, cfg, esegui_pipeline)
        finally:
            caso.chiudi()

    def get_status(self, case_id: str, job_id: str) -> JobStatus:
        _cdir, caso = self._open_caso(case_id)
        try:
            row = caso.leggi_job(job_id)
            if row is None:
                raise JobNotFoundError(f"job '{job_id}' non trovato nel caso '{case_id}'")
            ctrl = self._jobs.get_controller(case_id, job_id)
            return status_from_row(case_id, row, ctrl)
        finally:
            caso.chiudi()

    def list_jobs(self, case_id: str) -> list[JobStatus]:
        _cdir, caso = self._open_caso(case_id)
        try:
            return [
                status_from_row(case_id, r, self._jobs.get_controller(case_id, r["job_id"]))
                for r in caso.lista_jobs()
            ]
        finally:
            caso.chiudi()

    def pause_pipeline(self, case_id: str, job_id: str) -> JobStatus:
        cdir, caso = self._open_caso(case_id)
        try:
            return self._jobs.pause(caso, case_id, cdir, job_id)
        finally:
            caso.chiudi()

    def stop_pipeline(self, case_id: str, job_id: str) -> JobStatus:
        cdir, caso = self._open_caso(case_id)
        try:
            return self._jobs.stop(caso, case_id, cdir, job_id)
        finally:
            caso.chiudi()

    def resume_pipeline(
        self,
        case_id: str,
        job_id: str | None = None,
        *,
        passwords: dict[str, str] | None = None,
    ) -> JobStatus:
        cdir, caso = self._open_caso(case_id)
        try:
            return self._jobs.submit_resume(caso, case_id, cdir, job_id, passwords, esegui_pipeline)
        finally:
            caso.chiudi()

    def wait_for_job(self, case_id: str, job_id: str, timeout: float | None = None) -> JobStatus:
        self._jobs.wait(case_id, job_id, timeout=timeout)
        return self.get_status(case_id, job_id)

    def shutdown(self, *, stop_running: bool = False, timeout: float = 10.0) -> None:
        self._jobs.shutdown(stop_running=stop_running, timeout=timeout)
