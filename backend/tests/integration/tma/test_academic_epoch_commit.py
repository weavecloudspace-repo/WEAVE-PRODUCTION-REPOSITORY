"""Verify the cleanup migration against the real migrated test database."""

import pytest
from sqlalchemy import text


@pytest.mark.asyncio
async def test_native_academic_schema_retains_only_approved_index(test_engine, _create_test_tables):
    async with test_engine.connect() as db:
        for table in ("academic_cache_epochs", "academic_cache_pending"):
            assert (
                await db.scalar(text("SELECT to_regclass(:name)"), {"name": f"public.{table}"})
                is None
            )
        for function in ("weave_fence_academic_cache()", "weave_apply_academic_cache_epochs()"):
            assert (
                await db.scalar(
                    text("SELECT to_regprocedure(:name)"), {"name": f"public.{function}"}
                )
                is None
            )
        assert (
            await db.scalar(
                text("""
            SELECT count(*) FROM pg_trigger
            WHERE tgname IN (
                'weave_academic_cache_insert', 'weave_academic_cache_update',
                'weave_academic_cache_delete', 'weave_apply_academic_cache_epochs'
            )
        """)
            )
            == 0
        )
        assert (
            await db.scalar(
                text("SELECT to_regclass('public.ix_report_cards_class_period_status')")
            )
            is not None
        )
