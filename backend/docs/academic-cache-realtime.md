# Academic caching architecture cleanup (intermediate)

This change removes the PostgreSQL-backed cache generation and pending scope
tables, their statement/constraint triggers and functions, and the custom
SQLAlchemy session classes. The existing readiness cache and native session
factory are restored. Staff Results, Broadsheet details and generated report
reads use the established authorized database path until the replacement
Redis-based invalidation is wired and verified across every commit owner.

The approved report-card class/period index, optimistic score and comment
concurrency checks, frontend draft preservation, shared realtime subscription
hook, passport-only retrieval and filter persistence are retained.

The original migration already ran on staging. Its revision stays immutable;
the follow-up migration reverses only its operational cache schema. Old API
or worker replicas still using the removed tables must not run across this
migration. Coordinate the staging rollout and verify all services use the
new revision before applying it. No direct production database changes.

Remaining work before merging: reconnect the new read caches and academic
refresh events through the existing Redis generation and transaction-aware
event infrastructure, explicitly cover direct SQL and all worker commits,
scope result invalidation, verify Redis failure behavior and prevent
self-originated full roster refetches. The removal of the unsafe dependency
is not a completed replacement for the caching feature.
