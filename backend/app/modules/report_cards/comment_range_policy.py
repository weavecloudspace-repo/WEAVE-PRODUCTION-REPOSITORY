"""Scoped performance-band matching for comment templates."""

from collections.abc import Collection, Iterable
from decimal import Decimal
from typing import Protocol, TypeVar

from sqlalchemy import and_, select
from sqlalchemy.orm import aliased

from app.modules.report_cards.comment_models import CommentTemplate, CommentTemplateStatus
from app.shared.score_ranges import score_matches_range, score_range_match_expression


class _TemplateRange(Protocol):
    @property
    def minimum_score(self) -> Decimal: ...

    @property
    def maximum_score(self) -> Decimal: ...


_Range = TypeVar("_Range", bound=_TemplateRange)


def active_minima(templates: Iterable[_TemplateRange]) -> set[Decimal]:
    """The caller supplies only active records of the authorized owner."""
    return {row.minimum_score for row in templates}


def matching_templates(
    templates: Iterable[_Range],
    score: Decimal,
    minima: Collection[Decimal],
) -> list[_Range]:
    return [
        row
        for row in templates
        if score_matches_range(score, row.minimum_score, row.maximum_score, minima)
    ]


def template_score_match(score: Decimal):
    """Use only an immediate adjacent range from the same active owner."""
    later = aliased(CommentTemplate)
    maximum = CommentTemplate.maximum_score

    def has_start(*conditions):
        return (
            select(later.id)
            .where(
                later.tenant_id == CommentTemplate.tenant_id,
                later.owner_type == CommentTemplate.owner_type,
                later.tenant_admin_id.is_not_distinct_from(CommentTemplate.tenant_admin_id),
                later.teacher_membership_id.is_not_distinct_from(
                    CommentTemplate.teacher_membership_id
                ),
                later.status == CommentTemplateStatus.ACTIVE,
                *conditions,
            )
            .correlate(CommentTemplate)
            .exists()
        )

    adjacent = and_(
        has_start(later.minimum_score == maximum + 1),
        ~has_start(later.minimum_score > maximum, later.minimum_score < maximum + 1),
    )
    return score_range_match_expression(score, CommentTemplate.minimum_score, maximum, adjacent)
