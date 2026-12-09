"""Fence optional academic Redis snapshots against committed PostgreSQL writes."""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "20261209_academic_cache_epochs"
down_revision = "20261209_report_class_period_idx"

# Cache coverage comes from the database write surface, not a list of HTTP
# endpoints. That also covers ORM flushes, bulk DML and old worker versions.
RESULTS = "results"
BROAD = "broadsheet"
REPORTS = "report_cards"
READINESS = "readiness"
ACADEMIC = (RESULTS, BROAD, REPORTS, READINESS)
SOURCES = {
    "student_subject_results": ACADEMIC,
    "student_assessment_scores": ACADEMIC,
    "tma_attempts": (RESULTS,),
    "student_enrollments": ACADEMIC,
    "teacher_assignments": (RESULTS, BROAD),
    "teacher_accounts": (RESULTS,),
    "classes": ACADEMIC,
    "academic_levels": ACADEMIC,
    "arm_labels": ACADEMIC,
    "students": ACADEMIC,
    "subjects": ACADEMIC,
    "academic_sessions": ACADEMIC,
    "academic_terms": ACADEMIC,
    "curricula": ACADEMIC,
    "curriculum_subjects": ACADEMIC,
    "curriculum_elective_groups": ACADEMIC,
    "curriculum_subject_departments": ACADEMIC,
    "student_elective_selections": ACADEMIC,
    "class_term_department_assignments": ACADEMIC,
    "departments": ACADEMIC,
    "academic_level_departments": ACADEMIC,
    "assessment_schemes": ACADEMIC,
    "assessment_components": ACADEMIC,
    "grading_scales": ACADEMIC,
    "student_term_teacher_comments": (BROAD, REPORTS),
    "teacher_comment_overrides": (BROAD, REPORTS),
    "comment_templates": (BROAD, REPORTS),
    "report_cards": (REPORTS,),
    "report_card_subject_lines": (REPORTS,),
    "report_card_subject_components": (REPORTS,),
}

_CHANGE_FN = """
CREATE FUNCTION weave_fence_academic_cache() RETURNS trigger LANGUAGE plpgsql
AS $$
DECLARE
    source_sql text;
    scopes text[] := string_to_array(TG_ARGV[0], ',');
    changes jsonb;
    prior jsonb := COALESCE(NULLIF(current_setting('weave.academic_changes', true), '')::jsonb, '[]'::jsonb);
    row_src text;
    truncated boolean;
BEGIN
    IF TG_OP = 'INSERT' THEN
        source_sql := 'SELECT tenant_id FROM new_academic_rows';
    ELSIF TG_OP = 'DELETE' THEN
        source_sql := 'SELECT tenant_id FROM old_academic_rows';
    ELSE
        source_sql := 'SELECT tenant_id FROM old_academic_rows
                       UNION SELECT tenant_id FROM new_academic_rows';
    END IF;
    IF TG_TABLE_NAME = 'teacher_accounts' THEN
        IF TG_OP <> 'UPDATE' THEN
            RETURN NULL;
        END IF;
        source_sql := 'SELECT m.tenant_id FROM teacher_memberships m JOIN (
            SELECT n.id FROM new_academic_rows n JOIN old_academic_rows o USING(id)
            WHERE ROW(n.first_name,n.last_name) IS DISTINCT FROM ROW(o.first_name,o.last_name)
        ) names ON names.id = m.teacher_account_id';
        EXECUTE 'SELECT EXISTS (SELECT 1 FROM (' || source_sql || ') x)' INTO truncated;
        IF NOT truncated THEN
            RETURN NULL;
        END IF;
    END IF;
    IF TG_TABLE_NAME = 'students' AND TG_OP = 'UPDATE' THEN
        -- Session/credential churn (e.g. every student login) does not
        -- affect academic columns or student availability in these reads.
        source_sql := 'SELECT n.tenant_id FROM new_academic_rows n
            JOIN old_academic_rows o USING(id)
            WHERE ROW(n.first_name,n.last_name,n.admission_number,n.status,n.is_archived,
                n.is_active,n.profile_status,n.passport_photo_url)
             IS DISTINCT FROM
                ROW(o.first_name,o.last_name,o.admission_number,o.status,o.is_archived,
                o.is_active,o.profile_status,o.passport_photo_url)';
        EXECUTE 'SELECT EXISTS (SELECT 1 FROM (' || source_sql || ') x)' INTO truncated;
        IF NOT truncated THEN
            RETURN NULL;
        END IF;
    END IF;
    IF TG_TABLE_NAME = 'tma_attempts' THEN
        -- Nonacademic attempt activity (such as starting/answering) is not
        -- a cache mutation. Only active score ownership affects staff reads.
        IF TG_OP = 'INSERT' THEN
            source_sql := source_sql || ' WHERE score_id IS NOT NULL AND score_reversed_at IS NULL';
        ELSIF TG_OP = 'DELETE' THEN
            source_sql := source_sql || ' WHERE score_id IS NOT NULL AND score_reversed_at IS NULL';
        ELSE
            source_sql := 'SELECT COALESCE(n.tenant_id, o.tenant_id) AS tenant_id
                FROM new_academic_rows n FULL JOIN old_academic_rows o USING(id)
                WHERE (CASE WHEN n.score_reversed_at IS NULL THEN n.score_id END)
                  IS DISTINCT FROM (CASE WHEN o.score_reversed_at IS NULL THEN o.score_id END)';
        END IF;
        EXECUTE 'SELECT EXISTS (SELECT 1 FROM (' || source_sql || ') x)' INTO truncated;
        IF NOT truncated THEN
            RETURN NULL;
        END IF;
    END IF;
    EXECUTE
        'INSERT INTO academic_cache_pending (transaction_id, scopes)
         SELECT txid_current(), jsonb_agg(jsonb_build_array(impacted.tenant_id, domains.scope))
         FROM (SELECT DISTINCT tenant_id FROM (' || source_sql || ') records
               WHERE tenant_id IS NOT NULL) impacted
         CROSS JOIN unnest($1::text[]) domains(scope)
         HAVING count(*) > 0
         ON CONFLICT (transaction_id) DO UPDATE SET scopes = (
             SELECT jsonb_agg(DISTINCT scope)
             FROM jsonb_array_elements(academic_cache_pending.scopes || EXCLUDED.scopes) scope
         )'
    USING scopes;

    -- Preserve both sides of transfers and teacher changes. Do not put raw
    -- rows, grades, names or media data in the transaction's event buffer.
    IF TG_OP = 'INSERT' THEN
        row_src := 'SELECT to_jsonb(r) AS row FROM new_academic_rows r';
    ELSIF TG_OP = 'DELETE' THEN
        row_src := 'SELECT to_jsonb(r) AS row FROM old_academic_rows r';
    ELSE
        row_src := 'SELECT to_jsonb(r) AS row FROM old_academic_rows r
                    UNION ALL SELECT to_jsonb(r) AS row FROM new_academic_rows r';
    END IF;
    IF TG_TABLE_NAME = 'teacher_accounts' THEN
        row_src := 'SELECT jsonb_build_object(
            ''tenant_id'', m.tenant_id, ''teacher_membership_id'', m.id
        ) AS row FROM teacher_memberships m JOIN (
            SELECT n.id FROM new_academic_rows n JOIN old_academic_rows o USING(id)
            WHERE ROW(n.first_name,n.last_name) IS DISTINCT FROM ROW(o.first_name,o.last_name)
        ) names ON names.id = m.teacher_account_id';
    ELSIF TG_TABLE_NAME = 'students' THEN
        row_src := 'SELECT jsonb_build_object(
                ''tenant_id'', x.row->>''tenant_id'', ''class_id'', e.class_id, ''student_id'', e.student_id
            ) AS row FROM (' || row_src || ') x
            LEFT JOIN student_enrollments e
               ON e.student_id = (x.row->>''id'')::uuid
              AND e.tenant_id = (x.row->>''tenant_id'')::uuid
              AND e.started_on <= CURRENT_DATE AND (e.ended_on IS NULL OR e.ended_on >= CURRENT_DATE)';
    ELSIF TG_TABLE_NAME = 'student_assessment_scores' THEN
        row_src := 'SELECT to_jsonb(parent) AS row FROM (' || row_src || ') x
            JOIN student_subject_results parent
                ON parent.id = (x.row->>''student_subject_result_id'')::uuid
               AND parent.tenant_id = (x.row->>''tenant_id'')::uuid';
    ELSIF TG_TABLE_NAME = 'tma_attempts' THEN
        row_src := 'SELECT to_jsonb(parent) AS row FROM (' || row_src || ') x
            JOIN student_assessment_scores score
                ON score.id = (x.row->>''score_id'')::uuid
               AND score.tenant_id = (x.row->>''tenant_id'')::uuid
            JOIN student_subject_results parent
                ON parent.id = score.student_subject_result_id
               AND parent.tenant_id = score.tenant_id';
    ELSIF TG_TABLE_NAME = 'report_card_subject_lines' THEN
        row_src := 'SELECT to_jsonb(parent) AS row FROM (' || row_src || ') x
            JOIN report_cards parent
                ON parent.id = (x.row->>''report_card_id'')::uuid
               AND parent.tenant_id = (x.row->>''tenant_id'')::uuid';
    ELSIF TG_TABLE_NAME = 'report_card_subject_components' THEN
        row_src := 'SELECT to_jsonb(parent) AS row FROM (' || row_src || ') x
            JOIN report_card_subject_lines line
                ON line.id = (x.row->>''report_card_subject_line_id'')::uuid
               AND line.tenant_id = (x.row->>''tenant_id'')::uuid
            JOIN report_cards parent
                ON parent.id = line.report_card_id AND parent.tenant_id = line.tenant_id';
    END IF;
    EXECUTE
        'SELECT count(*) > 100 FROM (
            SELECT DISTINCT row->>''tenant_id'', row->>''class_id'',
                row->>''academic_term_id'', row->>''teacher_membership_id''
            FROM (' || row_src || ') affected LIMIT 101) possible'
        INTO truncated;
    IF truncated OR jsonb_array_length(prior) > 100 THEN
        -- A bulk statement still emits one bounded summary per tenant.
        EXECUTE 'SELECT COALESCE(jsonb_agg(jsonb_build_object(
                ''tenant_id'', tenant_id, ''domains'', $1)), ''[]''::jsonb)
            FROM (SELECT DISTINCT tenant_id FROM (' || source_sql || ') x) tenants'
            INTO changes USING scopes;
    ELSE
        EXECUTE
            'SELECT COALESCE(jsonb_agg(change), ''[]''::jsonb) FROM (
                SELECT DISTINCT jsonb_strip_nulls(jsonb_build_object(
                    ''tenant_id'', row->>''tenant_id'', ''domains'', $1,
                    ''class_id'', CASE WHEN $2 = ''classes'' THEN row->>''id''
                                      ELSE row->>''class_id'' END,
                    ''term_id'', row->>''academic_term_id'',
                    ''student_id'', row->>''student_id'',
                    ''teacher_id'', row->>''teacher_membership_id''
                )) AS change FROM (' || row_src || ') affected) identified'
            INTO changes USING scopes, TG_TABLE_NAME;
    END IF;
    IF jsonb_array_length(prior) > 100 THEN
        SELECT COALESCE(jsonb_agg(change), '[]'::jsonb) INTO prior FROM (
            SELECT DISTINCT jsonb_build_object('tenant_id', e->>'tenant_id',
                'domains', e->'domains') AS change FROM jsonb_array_elements(prior) e
        ) compacted;
    END IF;
    IF jsonb_array_length(changes) <> 0 THEN
        PERFORM set_config('weave.academic_changes', (prior || changes)::text, true);
    END IF;
    RETURN NULL;
END
$$
"""

# Only the deferred constraint trigger takes shared epoch locks, after
# domain statements have acquired their locks. Its order is global across
# every tenant/domain accumulated by the transaction, not per statement.
_FLUSH_FN = """
CREATE FUNCTION weave_apply_academic_cache_epochs() RETURNS trigger LANGUAGE plpgsql
AS $$
DECLARE
    pending_scopes jsonb;
BEGIN
    DELETE FROM academic_cache_pending WHERE transaction_id = NEW.transaction_id
    RETURNING scopes INTO pending_scopes;
    INSERT INTO academic_cache_epochs (tenant_id, scope, generation)
    SELECT impacted.tenant_id, impacted.scope, gen_random_uuid()
    FROM (
        SELECT DISTINCT (entry->>0)::uuid AS tenant_id, entry->>1 AS scope
        FROM jsonb_array_elements(pending_scopes) entry
    ) impacted
    JOIN tenants t ON t.id = impacted.tenant_id
    ORDER BY impacted.tenant_id, impacted.scope
    ON CONFLICT (tenant_id, scope) DO UPDATE SET generation = EXCLUDED.generation;
    RETURN NULL;
END
$$
"""

_OPERATIONS = {
    "insert": "NEW TABLE AS new_academic_rows",
    "update": "OLD TABLE AS old_academic_rows NEW TABLE AS new_academic_rows",
    "delete": "OLD TABLE AS old_academic_rows",
}


def upgrade() -> None:
    op.create_table(
        "academic_cache_epochs",
        sa.Column(
            "tenant_id",
            sa.Uuid(),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("scope", sa.String(90), primary_key=True),
        sa.Column("generation", sa.Uuid(), nullable=False),
    )
    op.create_table(
        "academic_cache_pending",
        sa.Column("transaction_id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("scopes", postgresql.JSONB(), nullable=False),
    )
    op.execute(_FLUSH_FN)
    op.execute(
        "CREATE CONSTRAINT TRIGGER weave_apply_academic_cache_epochs AFTER INSERT "
        "ON academic_cache_pending DEFERRABLE INITIALLY DEFERRED FOR EACH ROW "
        "EXECUTE FUNCTION weave_apply_academic_cache_epochs()"
    )
    op.execute(_CHANGE_FN)
    for table, scopes in SOURCES.items():
        for operation, references in _OPERATIONS.items():
            op.execute(
                f"CREATE TRIGGER weave_academic_cache_{operation} AFTER {operation.upper()} "
                f"ON {table} REFERENCING {references} FOR EACH STATEMENT "
                f"EXECUTE FUNCTION weave_fence_academic_cache('{','.join(scopes)}')"
            )


def downgrade() -> None:
    for table in reversed(SOURCES):
        for operation in _OPERATIONS:
            op.execute(f"DROP TRIGGER weave_academic_cache_{operation} ON {table}")
    op.execute("DROP FUNCTION weave_fence_academic_cache()")
    op.drop_table("academic_cache_pending")
    op.execute("DROP FUNCTION weave_apply_academic_cache_epochs()")
    op.drop_table("academic_cache_epochs")
