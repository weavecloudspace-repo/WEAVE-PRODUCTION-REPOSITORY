"""Compare academic percentages against configured, non-overlapping bands."""

from collections.abc import Collection
from decimal import Decimal

from sqlalchemy import SQLColumnExpression, and_, func, literal, or_
from sqlalchemy.sql.elements import ColumnElement


def score_matches_range(
    score: Decimal | int,
    minimum: Decimal | int,
    maximum: Decimal | int,
    active_minima: Collection[Decimal],
) -> bool:
    """Match exact scores; bridge only adjacent active whole-number bands."""
    # Numeric ORM attributes can still hold integers before being reloaded.
    score, minimum, maximum = Decimal(score), Decimal(minimum), Decimal(maximum)
    if not all(value.is_finite() for value in (score, minimum, maximum)):
        return False
    if minimum <= score <= maximum:
        return True
    cutoff = maximum + 1
    return (
        minimum == minimum.to_integral_value()
        and maximum == maximum.to_integral_value()
        and maximum < score < cutoff
        and cutoff in active_minima
        and not any(maximum < start < cutoff for start in active_minima)
    )


def score_range_match_expression(
    score: Decimal | SQLColumnExpression[Decimal],
    minimum: SQLColumnExpression[Decimal],
    maximum: SQLColumnExpression[Decimal],
    has_adjacent_start: SQLColumnExpression[bool],
) -> ColumnElement[bool]:
    """The SQL equivalent; caller scopes the immediate next active band."""
    value = literal(score) if isinstance(score, Decimal) else score
    return or_(
        and_(minimum <= value, maximum >= value),
        and_(
            minimum == func.floor(minimum),
            maximum == func.floor(maximum),
            value > maximum,
            value < maximum + 1,
            has_adjacent_start,
        ),
    )
