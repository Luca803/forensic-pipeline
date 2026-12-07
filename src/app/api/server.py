"""Server REST FastAPI 1:1 su ``ForensicsClient``."""
from __future__ import annotations

import mimetypes
import os
from typing import Iterable, Literal

from fastapi import Depends, FastAPI, HTTPException, Query, Response, status
from fastapi.responses import FileResponse, JSONResponse

from ..sdk.client import ForensicsClient
from ..sdk.exceptions import (
    AuthenticationError,
    CaseExistsError,
    CaseNotFoundError,
    InvalidPathError,
    JobConflictError,
    JobNotFoundError,
    JobStateError,
)
from ..sdk.models import (
    CaseInfo,
    CaseSummary,
    EvidenceInfo,
    ExportResult,
    FileListResult,
    JobStatus,
    SearchFilters,
    SearchResult,
)
from .auth import ApiKeyAuth
from .schemas import (
    CreateCaseRequest,
    CreateExportRequest,
    EstimateRequest,
    FsEntry,
    FsRoot,
    HealthResponse,
    RenameCaseRequest,
    ResumeJobRequest,
    StartJobRequest,
)


def _map_sdk_error(exc: Exception) -> HTTPException:
    if isinstance(exc, (CaseNotFoundError, JobNotFoundError, FileNotFoundError)):
        return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    if isinstance(exc, (CaseExistsError, JobConflictError, JobStateError)):
        return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    if isinstance(exc, InvalidPathError):
        return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    if isinstance(exc, PermissionError):
        return HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))
    if isinstance(exc, AuthenticationError):
        return HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc))
    if isinstance(exc, ValueError):
        return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    return HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc))


_HEIC_MIME = ("image/heic", "image/heif", "image/heic-sequence", "image/heif-sequence")


def _anteprima_web(data: bytes, mime: str | None) -> tuple[bytes, str | None]:
    """F1: i browser non renderizzano HEIC/HEIF. Per l'ANTEPRIMA lo si transcodifica in JPEG (il
    backend ha pi-heif + Pillow); gli altri formati passano invariati. Se la decodifica fallisce si
    restituisce l'originale (la UI mostra il fallback 'anteprima non disponibile')."""
    if (mime or "").lower() not in _HEIC_MIME:
        return data, mime
    try:
        import io
        from PIL import Image
        try:
            import pi_heif
            pi_heif.register_heif_opener()
        except Exception:
            pass
        with Image.open(io.BytesIO(data)) as im:
            buf = io.BytesIO()
            im.convert("RGB").save(buf, format="JPEG", quality=85)
        return buf.getvalue(), "image/jpeg"
    except Exception:
        return data, mime


def create_app(
    client: ForensicsClient | None = None,
    *,
    cases_root: str | None = None,
    allowed_input_roots: list[str] | None = None,
    api_keys: Iterable[str] | None = None,
    allow_unauthenticated: bool = False,
) -> FastAPI:
    """Factory FastAPI con iniezione di ``ForensicsClient`` e autenticazione configurabile."""
    if client is None:
        root = cases_root or os.environ.get("TIR_TES_CASES_ROOT") or os.path.join(
            os.path.expanduser("~"), "casi-forensi"
        )
        env_roots = os.environ.get("TIR_TES_ALLOWED_INPUT_ROOTS")
        in_roots = allowed_input_roots
        if in_roots is None and env_roots is not None:
            in_roots = [p for p in env_roots.split(os.pathsep) if p.strip()]
        client = ForensicsClient(root, allowed_input_roots=in_roots)

    if api_keys is None:
        env_key = os.environ.get("TIR_TES_API_KEY", "")
        keys = [k.strip() for k in env_key.split(",") if k.strip()]
    else:
        keys = list(api_keys)

    auth_dep = Depends(ApiKeyAuth(keys, allow_unauthenticated=allow_unauthenticated))

    app = FastAPI(title="tir-tes Forensics API", version="0.1.0")
    app.state.forensics_client = client

    @app.exception_handler(CaseNotFoundError)
    @app.exception_handler(JobNotFoundError)
    @app.exception_handler(FileNotFoundError)
    async def _not_found(_req, exc):
        return JSONResponse(status_code=404, content={"detail": str(exc)})

    @app.exception_handler(CaseExistsError)
    @app.exception_handler(JobConflictError)
    @app.exception_handler(JobStateError)
    async def _conflict(_req, exc):
        return JSONResponse(status_code=409, content={"detail": str(exc)})

    @app.exception_handler(InvalidPathError)
    async def _bad_req(_req, exc):
        return JSONResponse(status_code=400, content={"detail": str(exc)})

    @app.get("/health", response_model=HealthResponse)
    def health() -> HealthResponse:
        return HealthResponse()

    @app.get("/fs/roots", response_model=list[FsRoot], dependencies=[auth_dep])
    def fs_roots() -> list[dict]:
        return client.list_fs_roots()

    @app.get("/fs/entries", response_model=list[FsEntry], dependencies=[auth_dep])
    def fs_entries(path: str = Query(..., min_length=1)) -> list[dict]:
        try:
            return client.list_fs_entries(path)
        except Exception as exc:
            raise _map_sdk_error(exc) from exc

    @app.post("/cases", response_model=CaseInfo, status_code=status.HTTP_201_CREATED, dependencies=[auth_dep])
    def create_case(body: CreateCaseRequest) -> CaseInfo:
        try:
            return client.create_case(body.name, case_id=body.case_id, notes=body.notes)
        except Exception as exc:
            raise _map_sdk_error(exc) from exc

    @app.get("/cases", response_model=list[CaseSummary], dependencies=[auth_dep])
    def list_cases() -> list[CaseSummary]:
        return client.list_cases()

    @app.get("/cases/{case_id}", response_model=CaseInfo, dependencies=[auth_dep])
    def get_case(case_id: str) -> CaseInfo:
        try:
            return client.get_case(case_id)
        except Exception as exc:
            raise _map_sdk_error(exc) from exc

    @app.patch("/cases/{case_id}", response_model=CaseInfo, dependencies=[auth_dep])
    def rename_case(case_id: str, body: RenameCaseRequest) -> CaseInfo:
        try:
            return client.rename_case(case_id, body.name)
        except Exception as exc:
            raise _map_sdk_error(exc) from exc

    @app.delete("/cases/{case_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[auth_dep])
    def delete_case(case_id: str) -> None:
        try:
            client.delete_case(case_id)
        except Exception as exc:
            raise _map_sdk_error(exc) from exc
        return None

    @app.get("/cases/{case_id}/evidence", response_model=list[EvidenceInfo], dependencies=[auth_dep])
    def list_evidence(case_id: str) -> list[EvidenceInfo]:
        try:
            return client.list_evidence(case_id)
        except Exception as exc:
            raise _map_sdk_error(exc) from exc

    @app.get("/cases/{case_id}/files", response_model=FileListResult, dependencies=[auth_dep])
    def list_files(
        case_id: str,
        evidence_id: str | None = None,
        category: str | None = None,
        deleted_only: bool = False,
        useful_only: bool = False,
        limit: int = Query(default=100, ge=1, le=5000),
        offset: int = Query(default=0, ge=0),
    ) -> FileListResult:
        try:
            return client.list_files(
                case_id,
                evidence_id=evidence_id,
                category=category,
                deleted_only=deleted_only,
                useful_only=useful_only,
                limit=limit,
                offset=offset,
            )
        except Exception as exc:
            raise _map_sdk_error(exc) from exc

    @app.get("/cases/{case_id}/records", response_model=SearchResult, dependencies=[auth_dep])
    def search_records(
        case_id: str,
        q: str | None = None,
        tipo_record: str | None = None,
        tipi: list[str] | None = Query(default=None),
        evidenza_id: str | None = None,
        estrattore: str | None = None,
        voce_id: str | None = None,
        app_name: str | None = Query(default=None, alias="app"),
        interlocutore: str | None = None,
        data_da: str | None = None,
        data_a: str | None = None,
        direzione: Literal["inviati", "ricevuti", "perse"] | None = None,
        con_allegati_media: bool = False,
        solo_cancellati: bool = False,
        limit: int = Query(default=100, ge=1, le=5000),
        offset: int = Query(default=0, ge=0),
    ) -> SearchResult:
        try:
            filt = SearchFilters(
                tipo_record=tipo_record,
                tipi=tipi,
                evidenza_id=evidenza_id,
                estrattore=estrattore,
                voce_id=voce_id,
                app=app_name,
                interlocutore=interlocutore,
                data_da=data_da,
                data_a=data_a,
                direzione=direzione,
                con_allegati_media=con_allegati_media,
                solo_cancellati=solo_cancellati,
            )
            return client.search_records(case_id, query=q, filters=filt, limit=limit, offset=offset)
        except Exception as exc:
            raise _map_sdk_error(exc) from exc

    @app.get("/cases/{case_id}/artifacts/{relative_path:path}", dependencies=[auth_dep])
    def read_artifact(case_id: str, relative_path: str):
        try:
            data = client.read_artifact(case_id, relative_path)
        except Exception as exc:
            raise _map_sdk_error(exc) from exc
        mime, _ = mimetypes.guess_type(relative_path)
        return Response(content=data, media_type=mime or "application/octet-stream")

    @app.get("/cases/{case_id}/file", dependencies=[auth_dep])
    def read_evidence_file(
        case_id: str,
        voce_id: str = Query(..., min_length=1),
        password: str | None = None,
    ):
        # voce_id via query param (NON path): contiene ':' e '/'. I byte si rileggono
        # on-demand dall'evidenza (la voce non li copia nel caso).
        try:
            data, mime = client.read_evidence_file(case_id, voce_id, password)
        except Exception as exc:
            raise _map_sdk_error(exc) from exc
        data, mime = _anteprima_web(data, mime)   # F1: HEIC/HEIF -> JPEG per l'anteprima nel browser
        return Response(content=data, media_type=mime or "application/octet-stream")

    @app.post("/cases/{case_id}/preview", dependencies=[auth_dep])
    def preview(case_id: str, body: StartJobRequest):
        """Stima pre-estrazione: inventario-preview (NIENTE estrazione, niente scrittura del caso).
        Conta per estrattore le voci applicabili e ritorna conteggi + evidenze + una prima stima."""
        try:
            counts, evidenze = client.stima_preview(body.input_path, body.config)
            stima = client.stima_tempi(counts, body.config)
        except Exception as exc:
            raise _map_sdk_error(exc) from exc
        return {"counts": counts, "evidenze": evidenze, "stima": stima}

    @app.post("/cases/{case_id}/estimate", dependencies=[auth_dep])
    def estimate(case_id: str, body: EstimateRequest):
        """Ricalcolo RAPIDO della stima dai conteggi di /preview, al variare di estrattori/thread
        (nessun nuovo inventario)."""
        try:
            return client.stima_tempi(body.counts, body.config)
        except Exception as exc:
            raise _map_sdk_error(exc) from exc

    @app.post(
        "/cases/{case_id}/jobs",
        response_model=JobStatus,
        status_code=status.HTTP_202_ACCEPTED,
        dependencies=[auth_dep],
    )
    def start_job(case_id: str, body: StartJobRequest) -> JobStatus:
        try:
            return client.start_pipeline(case_id, body.input_path, body.config)
        except Exception as exc:
            raise _map_sdk_error(exc) from exc

    @app.get("/cases/{case_id}/jobs", response_model=list[JobStatus], dependencies=[auth_dep])
    def list_jobs(case_id: str) -> list[JobStatus]:
        try:
            return client.list_jobs(case_id)
        except Exception as exc:
            raise _map_sdk_error(exc) from exc

    @app.get("/cases/{case_id}/jobs/{job_id}", response_model=JobStatus, dependencies=[auth_dep])
    def get_job(case_id: str, job_id: str) -> JobStatus:
        try:
            return client.get_status(case_id, job_id)
        except Exception as exc:
            raise _map_sdk_error(exc) from exc

    @app.post(
        "/cases/{case_id}/jobs/{job_id}/pause",
        response_model=JobStatus,
        status_code=status.HTTP_202_ACCEPTED,
        dependencies=[auth_dep],
    )
    def pause_job(case_id: str, job_id: str) -> JobStatus:
        try:
            return client.pause_pipeline(case_id, job_id)
        except Exception as exc:
            raise _map_sdk_error(exc) from exc

    @app.post(
        "/cases/{case_id}/jobs/{job_id}/stop",
        response_model=JobStatus,
        status_code=status.HTTP_202_ACCEPTED,
        dependencies=[auth_dep],
    )
    def stop_job(case_id: str, job_id: str) -> JobStatus:
        try:
            return client.stop_pipeline(case_id, job_id)
        except Exception as exc:
            raise _map_sdk_error(exc) from exc

    @app.post(
        "/cases/{case_id}/jobs/{job_id}/resume",
        response_model=JobStatus,
        status_code=status.HTTP_202_ACCEPTED,
        dependencies=[auth_dep],
    )
    def resume_job(case_id: str, job_id: str, body: ResumeJobRequest | None = None) -> JobStatus:
        try:
            pw = body.passwords if body is not None else None
            return client.resume_pipeline(case_id, job_id, passwords=pw)
        except Exception as exc:
            raise _map_sdk_error(exc) from exc

    @app.post(
        "/cases/{case_id}/exports",
        response_model=ExportResult,
        status_code=status.HTTP_201_CREATED,
        dependencies=[auth_dep],
    )
    def export_case(case_id: str, body: CreateExportRequest | None = None) -> ExportResult:
        req = body if body is not None else CreateExportRequest()
        try:
            return client.export_case(
                case_id,
                export_id=req.export_id,
                include_structure=req.include_structure,
                include_content=req.include_content,
                useful_only=req.useful_only,
                filters=req.filters,
            )
        except Exception as exc:
            raise _map_sdk_error(exc) from exc

    @app.get("/cases/{case_id}/exports/{export_id}", response_model=ExportResult, dependencies=[auth_dep])
    def get_export(case_id: str, export_id: str) -> ExportResult:
        try:
            return client.get_export_manifest(case_id, export_id)
        except Exception as exc:
            raise _map_sdk_error(exc) from exc

    @app.get("/cases/{case_id}/exports/{export_id}/files/{filename}", dependencies=[auth_dep])
    def download_export_file(case_id: str, export_id: str, filename: str):
        try:
            path = client.resolve_export_file(case_id, export_id, filename)
        except Exception as exc:
            raise _map_sdk_error(exc) from exc
        media = "application/x-ndjson" if filename.endswith(".jsonl") else (
            "application/json" if filename.endswith(".json") else "text/markdown; charset=utf-8"
        )
        return FileResponse(path, media_type=media, filename=filename)

    return app
