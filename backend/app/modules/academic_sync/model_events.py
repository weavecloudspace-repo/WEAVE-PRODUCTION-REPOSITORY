"""Queue academic cache changes using Weave's existing ORM event pattern."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import event, inspect
from sqlalchemy.orm import Session
from sqlalchemy.sql import operators
from sqlalchemy.sql.elements import BinaryExpression, BindParameter, BooleanClauseList

from app.modules.academic_sync.events import AcademicChange
from app.modules.academic_sync.generations import GLOBAL_GENERATION_KEY, generation_key

CHANGE_KEY = "academic_cache_changes"
GENERATION_KEY = "academic_cache_generation_keys"
ORIGIN_KEY = "academic_cache_origin"
ALL = frozenset({"results", "broadsheet", "report_cards"})
RESULTS = frozenset({"results"})
REPORTS = frozenset({"report_cards"})
COMMENTS = frozenset({"broadsheet", "report_cards"})

_DOMAINS = {
    "student_subject_results": ALL,
    "student_assessment_scores": ALL,
    "tma_attempts": RESULTS,
    "student_enrollments": ALL,
    "teacher_assignments": frozenset({"results", "broadsheet"}),
    "teacher_memberships": ALL,
    "teacher_accounts": RESULTS,
    "classes": ALL,
    "academic_levels": ALL,
    "arm_labels": ALL,
    "students": ALL,
    "subjects": ALL,
    "academic_sessions": ALL,
    "academic_terms": ALL,
    "curricula": ALL,
    "curriculum_subjects": ALL,
    "curriculum_elective_groups": ALL,
    "curriculum_subject_departments": ALL,
    "student_elective_selections": ALL,
    "class_term_department_assignments": ALL,
    "departments": ALL,
    "academic_level_departments": ALL,
    "assessment_schemes": ALL,
    "assessment_components": ALL,
    "grading_scales": ALL,
    "student_term_teacher_comments": COMMENTS,
    "teacher_comment_overrides": COMMENTS,
    "comment_templates": COMMENTS,
    "report_cards": REPORTS,
    "report_card_subject_lines": REPORTS,
    "report_card_subject_components": REPORTS,
}
_STUDENT_FIELDS = frozenset(
    {
        "first_name",
        "last_name",
        "admission_number",
        "status",
        "is_archived",
        "is_active",
        "profile_status",
        "passport_photo_url",
    }
)
_CHILD_TABLES = {
    "student_assessment_scores",
    "tma_attempts",
    "report_card_subject_lines",
    "report_card_subject_components",
}
_ROSTER_TABLES = {
    "student_enrollments",
    "students",
    "classes",
    "teacher_assignments",
    "teacher_memberships",
    "academic_sessions",
    "academic_terms",
    "curricula",
    "curriculum_subjects",
    "curriculum_elective_groups",
    "curriculum_subject_departments",
    "student_elective_selections",
    "class_term_department_assignments",
    "departments",
    "academic_level_departments",
    "assessment_schemes",
    "assessment_components",
    "grading_scales",
    "academic_levels",
    "arm_labels",
    "subjects",
}


def _uuid(value) -> UUID | None:
    try:
        return UUID(str(value)) if value is not None else None
    except (ValueError, TypeError):
        return None


def queue_change(session: Session, change: AcademicChange) -> None:
    """Coalesce exact Redis generation keys and audience hints in session.info."""
    keys = session.info.setdefault(GENERATION_KEY, set())
    session.info.setdefault(CHANGE_KEY, set()).add(change)
    tenant = change.tenant_id
    for domain in change.domains:
        if domain == "results" and change.class_id:
            scopes = (f"results:class:{change.class_id}",)
        elif domain == "broadsheet" and change.student_id:
            scopes = (f"broadsheet:student:{change.student_id}",)
        elif domain == "report_cards":
            scopes = (
                "report_cards:list",
                f"report_cards:class:{change.class_id}" if change.class_id else domain,
                f"report_cards:student:{change.student_id}" if change.student_id else domain,
            )
        else:
            scopes = (domain,)
        keys.update(generation_key(tenant, scope) for scope in scopes)


def _record(session: Session, domains: frozenset[str], row: dict, *, roster: bool) -> None:
    tenant_id = _uuid(row.get("tenant_id"))
    if tenant_id is None:
        # Exceptional unscoped bulk DML: fail safe for cache data, never broadcast
        # unidentified tenant or student IDs to realtime audiences.
        session.info.setdefault(GENERATION_KEY, set()).add(GLOBAL_GENERATION_KEY)
        return
    queue_change(
        session,
        AcademicChange(
            tenant_id,
            domains,
            _uuid(row.get("class_id")),
            _uuid(row.get("academic_term_id")),
            _uuid(row.get("teacher_membership_id")),
            _uuid(row.get("student_id")),
            roster_changed=roster,
        ),
    )


def _changed_fields(state) -> set[str]:
    return {attr.key for attr in state.attrs if attr.history.has_changes()}


def _contexts(state, table: str, *, creating_or_deleting: bool) -> list[dict]:
    # No implicit SQL or lazy attribute loads inside a synchronous ORM listener.
    current = dict(state.dict)
    if table == "classes":
        current["class_id"] = current.get("id")
    elif table == "students":
        current["student_id"] = current.get("id")
    elif table == "teacher_memberships":
        current["teacher_membership_id"] = current.get("id")
    if creating_or_deleting:
        return [current]
    previous = current.copy()
    for field in (
        "tenant_id",
        "class_id",
        "academic_term_id",
        "teacher_membership_id",
        "student_id",
    ):
        if field not in state.attrs:
            continue
        history = state.attrs[field].history
        if history.has_changes():
            previous[field] = (
                history.deleted[0]
                if history.deleted
                else (current.get(field) if field == "tenant_id" else None)
            )
    return [current] if previous == current else [current, previous]


def _parent_context(table: str, row: dict, loaded: dict) -> dict:
    if table == "student_assessment_scores":
        return loaded.get(("student_subject_results", row.get("student_subject_result_id")), row)
    if table == "tma_attempts":
        score = loaded.get(("student_assessment_scores", row.get("score_id")), {})
        return loaded.get(("student_subject_results", score.get("student_subject_result_id")), row)
    if table == "report_card_subject_lines":
        return loaded.get(("report_cards", row.get("report_card_id")), row)
    if table == "report_card_subject_components":
        line = loaded.get(("report_card_subject_lines", row.get("report_card_subject_line_id")), {})
        return loaded.get(("report_cards", line.get("report_card_id")), row)
    return row


def _result_domains(row: dict, *, previously_locked: bool = False) -> frozenset[str]:
    if getattr(row.get("status"), "value", row.get("status")) == "locked" or previously_locked:
        return ALL
    # Draft saves cannot change the locked-only Broadsheet. Report/comment
    # status mutations are observed separately on their own models.
    return RESULTS


def queue_orm_changes(session: Session, _context=None) -> None:
    objects = set(session.new) | set(session.dirty) | set(session.deleted)
    relevant = [obj for obj in objects if getattr(obj, "__tablename__", None) in _DOMAINS]
    if not relevant:
        return
    loaded = {}
    if any(obj.__tablename__ in _CHILD_TABLES for obj in relevant):
        for obj in (*session.identity_map.values(), *session.new, *session.deleted):
            table = getattr(obj, "__tablename__", None)
            if table in {
                "student_subject_results",
                "student_assessment_scores",
                "report_cards",
                "report_card_subject_lines",
            }:
                row = inspect(obj).dict
                loaded[table, row.get("id")] = dict(row)
    for obj in relevant:
        table = obj.__tablename__
        state = inspect(obj)
        changed = _changed_fields(state)
        creating_or_deleting = obj in session.new or obj in session.deleted
        if not creating_or_deleting and not changed:
            continue
        if table == "students" and not creating_or_deleting and not changed & _STUDENT_FIELDS:
            continue
        if table == "teacher_accounts" and (
            creating_or_deleting or not changed & {"first_name", "last_name"}
        ):
            continue
        if table == "tma_attempts":
            if not creating_or_deleting and not changed & {"score_id", "score_reversed_at"}:
                continue
            if creating_or_deleting and state.dict.get("score_id") is None:
                continue
        for row in _contexts(state, table, creating_or_deleting=creating_or_deleting):
            context = _parent_context(table, row, loaded)
            domains = _DOMAINS[table]
            if table == "student_subject_results":
                old = state.attrs.status.history.deleted
                was_locked = any(getattr(value, "value", value) == "locked" for value in old)
                domains = _result_domains(context, previously_locked=was_locked)
            elif table == "student_assessment_scores" and context is not row:
                domains = _result_domains(context)
            _record(session, domains, context, roster=table in _ROSTER_TABLES)


def _equalities(criteria, parameters: dict) -> dict:
    """Extract only conjunctive literal equalities; unknown scope stays broad."""
    found = {}
    for criterion in criteria:
        if isinstance(criterion, BooleanClauseList) and criterion.operator is operators.and_:
            found.update(_equalities(criterion.clauses, parameters))
        elif isinstance(criterion, BinaryExpression) and criterion.operator is operators.eq:
            left, right = criterion.left, criterion.right
            if isinstance(left, BindParameter):
                left, right = right, left
            if isinstance(right, BindParameter) and getattr(left, "name", None):
                found[left.name] = parameters.get(right.key, right.value)
    return found


def queue_bulk_changes(state) -> None:
    if not (state.is_insert or state.is_update or state.is_delete):
        return
    statement = state.statement
    table = getattr(getattr(statement, "table", None), "name", None)
    if table not in _DOMAINS:
        return
    if table == "students" and state.is_update:
        values = getattr(statement, "_values", None)
        if values and not {getattr(key, "name", key) for key in values} & _STUDENT_FIELDS:
            return
    if table == "tma_attempts" and state.is_update:
        values = getattr(statement, "_values", None)
        if values and not {getattr(key, "name", key) for key in values} & {
            "score_id",
            "score_reversed_at",
        }:
            return
    parameters = state.parameters
    row = _equalities(
        getattr(statement, "_where_criteria", ()),
        parameters if isinstance(parameters, dict) else {},
    )
    # Bulk updates can transfer rows. Without loaded old and new context, use
    # the identified tenant's domain fence, not a possibly obsolete class key.
    _record(
        state.session,
        _DOMAINS[table],
        {"tenant_id": row.get("tenant_id")},
        roster=table in _ROSTER_TABLES,
    )


def checkpoint_nested(session: Session, transaction) -> None:
    if transaction.nested:
        transaction._academic_cache_checkpoint = (
            set(session.info.get(CHANGE_KEY, ())),
            set(session.info.get(GENERATION_KEY, ())),
        )


def discard_on_rollback(session: Session, transaction) -> None:
    if transaction.nested:
        checkpoint = getattr(transaction, "_academic_cache_checkpoint", None)
        if checkpoint is not None:
            session.info[CHANGE_KEY], session.info[GENERATION_KEY] = checkpoint
    elif transaction.parent is None:
        session.info.pop(CHANGE_KEY, None)
        session.info.pop(GENERATION_KEY, None)


def register() -> None:
    if event.contains(Session, "after_flush", queue_orm_changes):
        return
    event.listen(Session, "after_flush", queue_orm_changes)
    event.listen(Session, "do_orm_execute", queue_bulk_changes)
    event.listen(Session, "after_transaction_create", checkpoint_nested)
    event.listen(Session, "after_soft_rollback", discard_on_rollback)


register()
