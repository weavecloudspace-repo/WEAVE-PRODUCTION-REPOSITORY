# Report-card class-period index

The `ix_report_cards_class_period_status` B-tree indexes
`(tenant_id, class_id, academic_session_id, academic_term_id, status)`.
It supplements rather than replaces the student-period, status and uniqueness
indexes. Class-scoped queries can use the four leading columns even when they
do not filter by status. The index does not replace authorization joins or
sorting, and it does not specifically optimize lists without a class filter.

## Verification

The pre-migration Railway **staging** PostgreSQL 18.6 catalogue showed no
equivalent index. It exposed existing tenant/status, tenant/student,
student-period-version uniqueness, current draft/published uniqueness and
primary-key indexes. The read-only Railway catalogue connector did not expose
arbitrary SQL or staging query plans.

Local `EXPLAIN (ANALYZE, BUFFERS)` on PostgreSQL 18.6 compared representative
query shapes before and after the index, using 82,944 synthetic report-card
rows across 12 tenants. These are **query-level local buffer accesses**, not
elapsed times, physical reads, or a claim about production workload:

| Query shape | Before | After |
| --- | ---: | ---: |
| Admin class-period list | 658 | 27 |
| Admin class-period count | 658 | 27 |
| Class overview with roster filter | 93 | 51 |
| Teacher class-filtered published list | 354 | 155 |
| Lifecycle lookup of current class-period cards | 658 | 51 |

The planner selected the new index for each tested shape; result counts were
unchanged. Smaller tables or different selectivity may favor other plans.

## Migration behavior

Railway's startup migration runner holds a PostgreSQL transaction-level
advisory lock and supplies Alembic a caller-owned transaction.
`CREATE INDEX CONCURRENTLY` cannot run inside that transaction; an Alembic
autocommit block would break the runner's transaction and lock contract.
This migration uses transactional `CREATE INDEX` instead. The index build
allows reads but can block writes to `report_cards`; schedule it in a quiet
window when the table is large. Failed builds roll back with the migration
stamp and can be retried. Downgrade drops only this index.
