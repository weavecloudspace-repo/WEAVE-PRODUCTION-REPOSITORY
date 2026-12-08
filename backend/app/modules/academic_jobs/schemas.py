"""Public, sanitized academic job contracts."""

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict

AcademicJobStatus = Literal["queued", "running", "completed", "failed", "cancelled"]

AcademicJobKind = Literal[
    "result.transition",
    "result.reopen",
    "report.generate",
    "report.publish",
    "report.archive",
    "report.reopen",
]


class AcademicJobCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: UUID
    kind: AcademicJobKind
    payload: dict[str, Any]


class AcademicJobSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    kind: AcademicJobKind | Literal["teacher_comment.draft", "teacher_comment.submit"]
    status: AcademicJobStatus
    can_cancel: bool = False
    total: int
    targets_pending: bool = False
    processed: int
    refreshed: int | None = None
    skipped: int
    error: str | None
    retryable: bool
    attempt: int
    class_id: UUID
    academic_session_id: UUID
    academic_term_id: UUID
    class_name: str
    session_name: str
    term_name: str
    created_at: datetime
    updated_at: datetime
    finished_at: datetime | None
    target_status: Literal["submitted", "approved", "locked"] | None = None


class AcademicJobOutcome(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    target_id: UUID
    status: Literal["processed", "skipped"]
    reason: str | None
    student_name: str | None = None
    admission_number: str | None = None
    subject_name: str | None = None


class AcademicJobDetail(AcademicJobSummary):
    outcomes: list[AcademicJobOutcome]
    outcomes_total: int


class AcademicJobList(BaseModel):
    items: list[AcademicJobSummary]
    total: int


class AcademicJobHistoryClear(BaseModel):
    cleared: int
