from typing import Annotated

from fastapi import APIRouter, Depends, Response

from app.core.dependencies.db import DbSession
from app.core.dependencies.route_guards import get_current_teacher, get_current_tenant_admin
from app.modules.job_outcomes import service
from app.modules.job_outcomes.schemas import SeeOutcomes, SeenOutcomes, UnseenOutcomes
from app.modules.teachers.models import TeacherMembership
from app.modules.tenant_admins.models import TenantAdmin

router = APIRouter(prefix="/tenant-admin/job-outcomes", tags=["Job outcomes"])
Admin = Annotated[TenantAdmin, Depends(get_current_tenant_admin)]
teacher_router = APIRouter(
    prefix="/teachers/me/student-comments/job-outcomes", tags=["Teacher job outcomes"]
)
TeacherActor = Annotated[TeacherMembership, Depends(get_current_teacher)]


@router.get("/unseen")
async def list_unseen(db: DbSession, actor: Admin, response: Response) -> UnseenOutcomes:
    response.headers["Cache-Control"] = "private, no-store"
    return await service.list_unseen(db, actor)


@router.post("/seen")
async def acknowledge(
    payload: SeeOutcomes, db: DbSession, actor: Admin, response: Response
) -> SeenOutcomes:
    response.headers["Cache-Control"] = "private, no-store"
    count = await service.acknowledge(db, actor, payload.items)
    await db.commit()
    return SeenOutcomes(acknowledged=count)


@teacher_router.get("/unseen")
async def list_teacher_unseen(
    db: DbSession, actor: TeacherActor, response: Response
) -> UnseenOutcomes:
    response.headers["Cache-Control"] = "private, no-store"
    return await service.list_unseen(db, actor)


@teacher_router.post("/seen")
async def acknowledge_teacher(
    payload: SeeOutcomes, db: DbSession, actor: TeacherActor, response: Response
) -> SeenOutcomes:
    response.headers["Cache-Control"] = "private, no-store"
    count = await service.acknowledge(db, actor, payload.items)
    await db.commit()
    return SeenOutcomes(acknowledged=count)
