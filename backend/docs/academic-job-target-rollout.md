# Deferred result-transition targets

Submit, Approve, and Lock jobs can freeze their targets when the worker first
admits them, rather than when the API queues them. The worker still enforces
school/class/session/term ordering and revalidates the original scope and actor.
The target rows and running status commit together. A retry after that commit
uses the same target rows; a failure before that commit leaves selection pending.
A completed transition with zero targets changes no records.

## Enable per environment

1. Apply `20261207_academic_job_targets`. Existing rows keep their old targets.
2. Deploy the new API and **all** Heavy worker replicas. Verify the migration
   and worker rollout before enabling the API feature flag.
3. Set `ACADEMIC_JOB_DEFER_RESULT_TARGETS=true` on that environment's API
   service. Check that new result transitions are queued with
   `targets_pending=true`, and their totals are filled after admission.

Disable the API flag first if rolling back, and keep compatible workers online
until all pending snapshots have been processed or explicitly resolved. The
database rejects claims by an old worker that would skip target selection. Do
not downgrade the migration while any job still has pending targets.
