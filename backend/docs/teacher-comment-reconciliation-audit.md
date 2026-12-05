# Teacher comment reconciliation: release gate
The teacher GET requests still repair demonstrated stale submitted comments, but no longer commit per classroom. The request transaction persists reconciliation only after a successful response. Keep this fallback until all mutation coverage and ordering requirements below are met.

## Original findings

This table records the initial audit. The follow-up sections below document subsequent fixes and the remaining release gate.

| Mutation | Observed behavior | Remaining gap |
| --- | --- | --- |
| Locked result reopening (single and bulk) | Calls `ReportCardService.mark_outdated_for_score_change`; marks existing submitted comments for review in the same database transaction. | A teacher submission is not serialized against every reopening entry point, and cache invalidation can occur before commit. |
| Manual score corrections; submit, approve, and lock | Ordinary edits cannot modify a locked result. Reopening is the prerequisite for correcting one. Submit/approve do not make results count as locked. Single and bulk locking now queue readiness invalidation after a successful transaction. | Locking does not independently reconcile existing comments if a different path changed their effective score or required curriculum. |
| Placement changes | Existing placement service marks affected submitted comments for review and invalidates session readiness. | Verify assignment changes, deferred placement execution, and a concurrent submission with independent sessions before relying on this alone. |
| Grading scale changes | Active ranges cannot be edited in place. Creating an active range, activation and deactivation now queue tenant-scoped cache invalidation after commit. | There is no transactional comment reconciliation for changes to the active grading map. |
| Curriculum / specialization | Some subject changes are blocked by existing results; curriculum subject and class specialization writers have their own dependency and assignment reconciliation rules. | An allowed curriculum or specialization change can alter expected subjects without invoking report-comment invalidation. |
| CBT score synchronization | Uses `mark_outdated_for_score_change` for applied score contexts before committing and refuses submitted/approved/locked canonical result writes. | Its writer uses different locks from teacher comment submission; concurrent ordering is not proven. |
| Assessment components/schemes | Component changes are restricted to draft schemes; activation has its own checks. | No common report-comment invalidation hook protects changes in the effective academic configuration. |

Do not blanket-invalidate all submitted comments on grading or curriculum edits. The existing policy compares locked readiness, weighted score, and grade. A replacement needs a bounded, tenant-scoped recomputation of affected contexts using committed data, plus transaction ordering with comment submission and a safe backfill of older stale comments. Validate with cold and warm Redis, independent transactions (mutation, teacher submission, and rollback), out-of-order submissions, and report-card generation before making GET read-only.

## Release hardening follow-up

- **Grading:** active creation, activation and deactivation now reconcile only submitted evidence for the current open period inside the changed score range for which no active grade matches the stored grade. The status update and scale change commit together. Editing or deleting inactive scales does not change the effective map.
- **Curriculum:** subject addition (including bulk and copy), activation/deactivation, elective meaning or scope edits, exact-term class specialization and level specialization-policy writes now recompute the affected current/open submitted evidence before commit. The batch resolver retains its existing weighted performance and actual score participation rule. Elective group/choice settings alone do not introduce report requirements. Copying specialization into a draft term does not affect current/open evidence.
- **Assessment:** components are editable only on draft schemes. Activating a replacement is blocked when the old active scheme has results in the open term; existing result calculations use their stored scheme ID. Neither rule requires invalidating unrelated submitted comments.
- **Cross-replica ordering:** teacher comment writes take the existing lifecycle guard and then the TMA/result-finalization guard, before reading placement, grades or scores. Bulk reopening now takes the same finalization guard as individual reopening. Curriculum, placement (including scheduled materialization), CBT ingest and rollback already use the lifecycle guard; they serialize on PostgreSQL, not Redis. Do not change this lock order without checking all call sites.
- **Redis:** submission and report-card teacher-evidence validation bypass Redis. Curriculum and grading changes schedule tenant cache invalidation after commit. Cached GET data may flag a candidate, but the fallback reacquires the existing guards, recomputes from PostgreSQL, and updates only the same submitted row version. Cache loss or a late cache writer therefore cannot by itself persist a false stale status. No Redis or database lock is added to the common no-mismatch read path.
- **Remaining release gate:** retain the legacy GET fallback. No online full-history reconciliation or multi-replica staging race test was performed. Catalogue-level subject and department lifecycle, historical term scope and older deferred evidence need an explicit reconciliation policy before removing the fallback. The current scoped mutation path intentionally does not rewrite historical/published report snapshots. Cache-hit reads can still lag until refresh/expiry when cached evidence falsely agrees with a genuinely stale submission on an uncovered mutation. No blanket status sweep is safe.

## Final staging audit

- Catalogue subject deactivation and archival cannot remove an active curriculum
  link or other live dependency. Hard deletion is limited to never-used subjects.
  Restoring a subject leaves it inactive. Activation can expose an active
  curriculum link left behind by older data: it now recomputes only the linked
  levels in the current open period, retaining score-participation rules for
  electives and the existing post-commit invalidation.
- Canonical department retirement requires disabling all active level links.
  Level-link retirement is blocked while referenced by draft/open/closing class
  assignments or active curriculum subjects. Normal configuration also requires
  an active canonical department and link. These guards make retirement of an
  unreferenced catalogue entry unrelated to current readiness. Historical
  replay still lacks versioned catalogue and grading inputs; no sweep or
  restoration of historical rows is performed.
- The teacher GET fallback now repairs only in the current open session and
  term, after the existing lifecycle lock. It still confirms candidates from
  PostgreSQL, takes the TMA/finalization guard, and matches the comment version.
  Closed-period reads never persist a repair. An active period with a cache
  that falsely agrees with a stale comment can still lag until a cache miss;
  report writes check PostgreSQL independently.
- Inactive grading edits and deletion now serialize with activation before
  rechecking state. Report generation, regeneration and publication use
  lifecycle then result-finalization ordering, before reading academic evidence.
  Publication/regeneration reload the individual report row under lock; the
  existing bounded bulk commits limit the duration of the locks. Admin
  comment overrides share the lifecycle guard. Existing published snapshots are
  not regenerated automatically.
- New scheduled cross-level moves participate in the existing durable worker
  at the effective date, without transferring results. The worker targets only
  superseded placement evidence in the current open term. Existing scheduled
  same-level jobs retain their behavior. Legacy unmarked cross-level moves are
  not backfilled; the report path independently checks current placement and
  evidence. Do not remove the live GET fallback until legacy coverage and
  historical policy are explicit.
- Release verification requires independent PostgreSQL transactions and an
  isolated live staging tenant. Local process/connection tests are not evidence
  of staging multi-replica behavior, and local query timings are not comparable
  to production HTTP latency.
