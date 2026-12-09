# Academic read caching and refresh signals

This implementation uses Weave's native SQLAlchemy sessions, existing
transaction-aware cache events, optional Redis and shared realtime publisher.
No academic cache tables, PostgreSQL functions or triggers remain at Alembic
head. The approved report-card class-period index is retained.

- Staff Results: 60-second entries, keyed by staff role, actor, filters and
  class generation. Current assignment/class/period authorization is checked
  against PostgreSQL before cache access.
- Broadsheet details: 300-second entries, student generation and distinct
  teacher/admin scope. Current enrollment and permissions are rechecked,
  and passport URLs are resolved separately.
- Report readiness retains its existing native student-level cache and
  authoritative comment reconciliation. Generated report lists and authorized
  subject snapshots use class, unfiltered-list or student generations.
- A broad tenant/domain generation covers configuration changes. A global
  namespace is used only as a conservative fallback for unidentified bulk DML.
  Generation leases expire after 120 seconds and are not renewed on hits;
  consequently even a longer-lived payload cannot be reused after lease expiry.
- ORM events collect old/new scopes in session.info using the same event
  pattern as TMA. Explicit commit owners and request/worker boundaries flush
  queued invalidation before publishing. Bulk ORM DML without an exact scope
  invalidates the identified tenant/domain, or falls back to the global key.
  Savepoint rollback restores the prior pending change set.
- Redis is optional. Failed generation reads bypass caching. A failed
  invalidation suppresses academic refetch hints; old keys expire naturally.
  Unlike database-backed generations, Redis-only invalidation cannot
  guarantee zero stale reads after an outage where a database commit succeeds
  but Redis misses the invalidation. The non-renewing lease bounds this
  exposure. Academic writes continue to use authoritative PostgreSQL evidence
  and optimistic concurrency. Raw external maintenance SQL is not tracked by
  ORM listeners: rotate the global academic generation after such changes.
- Realtime uses the existing client, not a second socket. Manual saves carry
  a per-request identifier: the originating Results workspace ignores only
  its exact score-only echo, and other sessions still refresh. Score-only
  events do not reload the roster; enrollment/configuration changes and
  reconnects do. Pending edits are preserved.

## Staging rollout

The old cache schema revision already ran on staging. Its follow-up migration
removes its objects, preserving the report-card index. Do not run old API or
worker versions that still query the removed tables across that migration.
Verify migrations, actual cache hits, concurrent saves, worker updates,
multi-session realtime, and reconnect behavior before promoting to master.
