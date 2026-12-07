"""Modelli Pydantic serializzabili per l'SDK Python e la REST API."""
from __future__ import annotations

from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class JobState(str, Enum):
    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    PAUSING = "PAUSING"
    PAUSED = "PAUSED"
    STOPPING = "STOPPING"
    STOPPED = "STOPPED"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class PipelinePhase(str, Enum):
    DISCOVERY = "DISCOVERY"
    INVENTORY = "INVENTORY"
    EXTRACTION = "EXTRACTION"
    EXPORT = "EXPORT"
    DELETED = "DELETED"            # F2 opzione A: recupero cancellati in coda, dopo i contenuti e l'export
    DONE = "DONE"


class PipelineConfig(BaseModel):
    """Configurazione serializzabile dell'esecuzione pipeline."""

    model_config = ConfigDict(extra="forbid")

    # Se False, salta SOLO l'estrazione testuale dai documenti generici (TestoEstrattore);
    # comunicazioni (email PST, chat app/DB, Telegram Desktop, UFDR report.xml) restano estratte.
    extract_document_text: bool = True

    compute_hashes: bool = True

    # EXIF + pHash sempre estratti sulle immagini; OCR e VLM attivabili separatamente
    extract_media_ocr: bool = False
    extract_media_vlm: bool = False
    ocr_engine: Literal["tesseract", "easyocr"] = "tesseract"
    ocr_lang: str = "ita+eng"

    extract_emails: bool = True
    extract_app_dbs: bool = True
    extract_deleted_sqlite: bool = True
    extract_windows_artifacts: bool = True
    run_carving: bool = False
    carving_limit: int = Field(default=2000, ge=1, le=100_000)
    run_plaso: bool = False
    plaso_parsers: str | None = None

    passwords: dict[str, str] = Field(default_factory=dict, repr=False)

    max_workers: int = Field(default=4, ge=1, le=32)
    max_file_bytes: int = Field(default=256 * 1024 * 1024, ge=1024)
    auto_export: bool = False

    def sanitized_dict(self) -> dict[str, Any]:
        """Rappresentazione JSON sicura (priva dei valori in chiaro di ``passwords``)."""
        data = self.model_dump(exclude={"passwords"})
        data["password_keys"] = sorted(self.passwords.keys())
        return data


class JobStatus(BaseModel):
    job_id: str
    case_id: str
    input_path: str
    state: JobState
    phase: PipelinePhase
    config: dict[str, Any] = Field(default_factory=dict)
    current_evidence: str | None = None
    current_extractor: str | None = None
    current_item: str | None = None
    processed_items: int = 0
    total_items: int = 0
    progress_percent: float = 0.0
    elapsed_seconds: float = 0.0
    error_count: int = 0
    last_error: str | None = None
    recent_warnings: list[str] = Field(default_factory=list)
    coverage: dict[str, dict[str, int]] = Field(default_factory=dict)
    export_id: str | None = None
    created_at: str
    started_at: str | None = None
    updated_at: str
    finished_at: str | None = None


class EvidenceInfo(BaseModel):
    id: str
    percorso: str
    formato: str
    strato: str = ""
    adattatore: str | None = None
    cifrato: bool = False
    gestito: bool = False
    motivo: str | None = None
    meta: dict[str, Any] = Field(default_factory=dict)
    # F12: aggregati per-evidenza (per il cruscotto per dispositivo). Default vuoti: compatibili
    # all'indietro; popolati solo da get_case (list_evidence resta leggero).
    record_count: int = 0
    record_counts_by_type: dict[str, int] = Field(default_factory=dict)
    deleted_count: int = 0
    apps: list[str] = Field(default_factory=list)
    date_min: str | None = None
    date_max: str | None = None


class CaseSummary(BaseModel):
    case_id: str
    name: str
    case_dir: str
    created_at: str | None = None
    notes: str = ""
    evidence_count: int = 0
    file_count: int = 0
    record_count: int = 0
    latest_job_id: str | None = None
    latest_job_state: JobState | None = None


class CaseInfo(CaseSummary):
    evidence: list[EvidenceInfo] = Field(default_factory=list)
    record_counts_by_type: dict[str, int] = Field(default_factory=dict)
    jobs: list[JobStatus] = Field(default_factory=list)


class FileInfo(BaseModel):
    id: str
    evidenza_id: str
    percorso: str
    tipo: str
    dimensione: int | None = None
    mime: str | None = None
    categoria: str | None = None
    utilita: str | None = None
    motivo_utilita: str | None = None
    cancellato: bool = False
    cifrato: bool = False
    date: dict[str, Any] = Field(default_factory=dict)
    hash: dict[str, Any] | None = None
    sorgente: dict[str, Any] | None = None
    extra: dict[str, Any] = Field(default_factory=dict)


class FileListResult(BaseModel):
    case_id: str
    total: int
    limit: int
    offset: int
    items: list[FileInfo] = Field(default_factory=list)


class SearchFilters(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tipo_record: str | None = None
    tipi: list[str] | None = None
    evidenza_id: str | None = None
    estrattore: str | None = None
    voce_id: str | None = None
    app: str | None = None
    interlocutore: str | None = None
    data_da: str | None = None
    data_a: str | None = None
    direzione: Literal["inviati", "ricevuti", "perse"] | None = None
    con_allegati_media: bool = False
    solo_cancellati: bool = False

    def to_caso_dict(self) -> dict[str, Any] | None:
        raw = self.model_dump(exclude_none=True)
        out = {k: v for k, v in raw.items() if v not in (False, [], "")}
        return out or None


class RecordItem(BaseModel):
    id: str
    evidenza_id: str
    voce_id: str | None = None
    tipo_record: str
    estrattore: str
    data: str | None = None
    cancellato: bool = False
    provenienza: dict[str, Any] = Field(default_factory=dict)
    dati: dict[str, Any] = Field(default_factory=dict)


class SearchResult(BaseModel):
    case_id: str
    total: int
    limit: int
    offset: int
    items: list[RecordItem] = Field(default_factory=list)


class ExportResult(BaseModel):
    case_id: str
    export_id: str
    export_dir: str
    manifest: dict[str, Any]
    sha256: dict[str, str] = Field(default_factory=dict)
