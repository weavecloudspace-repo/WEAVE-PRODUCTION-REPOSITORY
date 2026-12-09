# Academic read caching and refresh signals

## Read policy

- Teacher/admin Results: 60-second Redis pages, with fresh staff role,
  current term/session, and classroom or assignment checks. Historical and
  partial scopes use the existing database read.
- Broadsheet details: 300-second locked-result snapshots. Validate current
  enrollment and (for teachers) class capability before looking in Redis.
  Resolve passport media from the authorized roster separately on every read.
- Readiness: retain the existing per-student, 120-second batch cache; capture
  the generation before reading enrollment data. Comment reconciliation and
  academic writes continue to use authoritative evidence.
- Generated report cards: eligible admin lists and authorized admin/teacher
  subject/component detail snapshots use 300-second entries. Keep mutable
  report metadata, passport URLs and branding out of Redis. Teacher published
  lists remain directly authorization-joined against PostgreSQL.
- Redis entry keys include a namespace version, tenant, resource and domain,
  authorized staff actor, query/filter identity and a durable domain generation.
  Read authorization is never cached by this feature.

## Commit ordering and coverage

PostgreSQL holds a compact generation per school and resource domain.
Statement triggers register affected domains and summarize old and new contexts,
including bulk SQL and writers still running the previous deployment revision.
One deferred constraint trigger advances generations in stable order at commit.
It consumes a transaction-local pending scope bundle, leaving no job history.
Database rollback discards the bundle, generation updates and refresh metadata.
A pre-mutation HTTP request cannot recreate the new Redis namespace even when
Redis is unavailable during the write; old cache entries expire at their normal
TTL. Generation checks add an indexed database lookup rather than substituting
Redis for PostgreSQL. Cache keys rotate by domain, not the entire tenant.

The trigger map covers score ownership, result lifecycle, enrollment,
assignments, academic catalogue/configuration, teacher comments and overrides,
and changes to report-card headers and detail rows. CBT, TMA and background
jobs are tracked via their database writes. A normal student sign-in does not
change any academic generation. The existing request and worker commit
mechanisms still own the business transaction.

The async application session publishes `academic.changed` after a successful
commit and post-commit legacy invalidation flush. It aggregates by tenant and
staff audience. The event contains domain and class/term IDs (not student
data). A missing dimension means a wider scope; teachers are selected by
tenant, membership and assignment, rather than added to an all-user broadcast.
Existing job and notification event types are unchanged.

## Frontend behavior

Subscribers use the existing singleton realtime client. Visible, matching
workspaces debounce refreshes and reconcile on WebSocket reconnect. Views
with editors reconcile fresh server data into clean fields, keep unsaved local
drafts, and surface conflicts when a dirty field's value or editability has
changed. No new sockets or continuous polling are used. The data APIs and
business write checks are unchanged.

## Operational verification

See [report-card class-period index](report-card-class-period-index.md) for
query-plan evidence and the index migration's lock behavior. CI is not a
substitute for a two-session staging test. Observe cache hit/miss behavior,
socket count, and worker/API lifecycle timing on the deployed revision.
Redis Pub/Sub messages are hints, not durable delivery. A broker-only outage
can delay a notification if the browser socket remains open; a subsequent
HTTP read still uses the new durable generation.
