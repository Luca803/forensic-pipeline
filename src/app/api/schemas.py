"""Schemi DTO della REST API FastAPI."""
from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from ..sdk.models import PipelineConfig, SearchFilters


class CreateCaseRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=1, max_length=256)
    case_id: str | None = Field(default=None, min_length=1, max_length=128)
    notes: str = Field(default="", max_length=4096)


class RenameCaseRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=1, max_length=256)


class StartJobRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    input_path: str = Field(..., min_length=1)
    config: PipelineConfig = Field(default_factory=PipelineConfig)


class EstimateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    counts: dict[str, int | None] = Field(default_factory=dict)
    config: PipelineConfig = Field(default_factory=PipelineConfig)


class ResumeJobRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    passwords: dict[str, str] | None = None


class CreateExportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    export_id: str | None = Field(default=None, min_length=1, max_length=128)
    include_structure: bool = True
    include_content: bool = True
    useful_only: bool = False
    filters: SearchFilters | None = None


class HealthResponse(BaseModel):
    status: str = "ok"
    version: str = "0.1.0"


class FsRoot(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str
    name: str


class FsEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    path: str
    is_dir: bool
    size: int | None = None
