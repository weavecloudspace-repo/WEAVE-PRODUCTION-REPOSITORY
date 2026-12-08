from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from app.modules.academic_jobs.schemas import AcademicJobSummary
from app.modules.bulk_imports.models import ImportJobStatus, ImportResourceType

MAX_OUTCOMES = 20
Source = Literal["academic", "import"]


class ImportOutcomeSummary(BaseModel):
    id: UUID
    kind: Literal["import"] = "import"
    status: ImportJobStatus
    finished_at: AwareDatetime
    completed_at: AwareDatetime
    resource_type: ImportResourceType
    total_rows: int
    processed_rows: int
    successful_rows: int
    failed_rows: int
    skipped_rows: int


class OutcomeKey(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source: Source
    job_id: UUID
    finished_at: AwareDatetime


class UnseenOutcome(OutcomeKey):
    job: AcademicJobSummary | ImportOutcomeSummary


class UnseenOutcomes(BaseModel):
    items: list[UnseenOutcome]
    total: int


class SeeOutcomes(BaseModel):
    model_config = ConfigDict(extra="forbid")
    items: list[OutcomeKey] = Field(min_length=1, max_length=MAX_OUTCOMES)


class SeenOutcomes(BaseModel):
    acknowledged: int
