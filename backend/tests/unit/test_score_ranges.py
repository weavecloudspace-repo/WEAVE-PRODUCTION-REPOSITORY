from decimal import Decimal

import pytest
from sqlalchemy import Numeric, create_engine, literal, select

from app.shared.score_ranges import score_matches_range, score_range_match_expression


@pytest.mark.parametrize(
    ("score", "minimum", "maximum", "minima", "adjacent", "expected"),
    [
        ("49.81", "40", "49", ["40", "50"], True, True),
        ("50.00", "40", "49", ["40", "50"], True, False),
        ("50.00", "50", "59", ["40", "50"], False, True),
        ("49.81", "40", "49", ["40", "50", "49.25"], False, False),
        ("49.81", "49.25", "49.99", ["40", "50", "49.25"], False, True),
        ("48.75", "40", "48", ["40", "50"], False, False),
        ("49.25", "40.25", "49", ["40.25", "50"], True, False),
        ("0", "0", "39", ["0", "40"], True, True),
        ("100", "80", "100", ["80"], False, True),
    ],
)
def test_uniform_python_sql_cutoffs(score, minimum, maximum, minima, adjacent, expected):
    number, low, high = map(Decimal, (score, minimum, maximum))
    assert score_matches_range(number, low, high, {Decimal(x) for x in minima}) is expected
    numeric = Numeric(8, 2)
    # Use literals in the isolated SQL equivalent, with the caller-provided adjacency flag.
    expression = score_range_match_expression(
        number, literal(low, numeric), literal(high, numeric), literal(adjacent)
    )
    with create_engine("sqlite+pysqlite:///:memory:").connect() as db:
        assert db.scalar(select(expression)) is expected
