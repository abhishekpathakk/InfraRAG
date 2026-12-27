# NamespaceStatePropagationStalePending / NamespaceStatePropagationStuckProcessing / NamespaceStatePropagationCronNotRunning

## Overview

A namespace state change is not reaching the namespace's descendants.
When a group is archived, unarchived, scheduled for deletion, or restored,
GitLab writes an outbox record to `namespace_state_propagations`, and
`Namespaces::StatePropagationWorker` applies the new state to every subgroup
and project. These alerts fire when outbox records stay unprocessed.

Three alerts share this runbook:

- **NamespaceStatePropagationStalePending** — one or more records created more
  than 15 minutes ago are still `pending`.
- **NamespaceStatePropagationStuckProcessing** — the reconciliation worker reset
  one or more `processing` records with no heartbeat (`started_at`) for more
  than 30 minutes back to `pending`.
- **NamespaceStatePropagationCronNotRunning** — the reconciliation worker,
  `Namespaces::StatePropagationCronWorker`, has not completed a run for more
  than 30 minutes. It increments the counters behind the other two alerts and
  re-enqueues lost jobs, so while it is not completing, the other alerts stay
  silent and stuck propagations are not retried.

Common causes:

- A record stays `pending` when no `Namespaces::StatePropagationWorker` job
  claims it: the job is deferred while the `namespaces` table has database
  health signals, held back by the concurrency limit of 200, lost before it
  runs, or fails before it claims the record.
- A record stays `processing` when its job is lost mid-run, for example when
  its Sidekiq process is killed. The reconciliation worker resets it to
  `pending` and re-enqueues it.
- A job that raises an error after claiming a record, for example on a
  statement timeout or a data problem in one namespace, puts the record back
  to `pending` and Sidekiq retries it. If the error repeats, the record stays
  `pending` and becomes stale.
- Records are applied oldest first across a group hierarchy. A record waits
  until every older record on its group, its ancestors, and its descendants
  completes. One stuck or failing record keeps the newer records in its
  hierarchy `pending`, so they can become stale too. Records in sibling
  subgroups do not block each other.
- A bulk archive, unarchive, or deletion of many groups can fill the
  concurrency limit and keep records `pending` while everything works. See
  [Throttled backlog](#throttled-backlog).
- A run that keeps making progress refreshes `started_at` after every batch,
  so a slow propagation is not reset.

## Services

- Team that owns this alert:
  [Organizations](https://handbook.gitlab.com/handbook/engineering/development/dev/tenant-scale/organizations/)
  (Tenant Scale section, `groups_and_projects` feature category).
- Underlying platform: the Sidekiq service
  ([Service Overview](https://dashboards.gitlab.net/d/sidekiq-main/sidekiq-overview)),
  which runs
  `Namespaces::StatePropagationWorker` and
  `Namespaces::StatePropagationCronWorker`.

## Metrics

Both counters are incremented by `Namespaces::StatePropagationCronWorker`, which
runs every 5 minutes in Sidekiq
([gitlab-org/gitlab!265352](https://gitlab.com/gitlab-org/gitlab/-/merge_requests/265352)).
See the
[metrics documentation](https://docs.gitlab.com/development/namespaces_state_propagation/#metrics).

- `gitlab_namespaces_state_propagation_stale_pending_total` — on every run, adds
  the number of `pending` records created more than 15 minutes ago. The counter
  keeps rising while a record stays stale, so its rate depends on the cron
  schedule and does not count distinct records.
- `gitlab_namespaces_state_propagation_stuck_processing_total` — the number of
  `processing` records reset to `pending` because they had no heartbeat
  (`started_at`) for more than 30 minutes.
- `gitlab_namespaces_state_propagation_failures_total` — `StatePropagationWorker`
  runs that raised an error, labeled by `target_state`. A failure before the
  record is loaded is labeled `unknown`. Not alerted on, but useful for finding
  the cause.

Every Sidekiq process creates both counters at zero when it starts
([gitlab-org/gitlab!266769](https://gitlab.com/gitlab-org/gitlab/-/merge_requests/266769)),
so `increase()` counts the first increment on each process.

The cron not running alert uses the Sidekiq execution SLI counters,
`gitlab_sli_sidekiq_execution_total` and
`gitlab_sli_sidekiq_execution_error_total`, for
`worker="Namespaces::StatePropagationCronWorker"`. A successful run is an
execution that is not an error. A run deferred by the database health signal
on `namespace_state_propagations` also counts as successful, so this alert does
not catch a cron that keeps being deferred. Check
`sidekiq_jobs_skipped_total{worker="Namespaces::StatePropagationCronWorker"}`
for deferrals.

Thresholds:

- Stale pending: `increase()` over 15 minutes is `> 0`, sustained for 10 minutes.
- Stuck processing: `increase()` over 15 minutes is `> 0`.
- Cron not running: no successful run in 30 minutes, sustained for 15 minutes.

These are starting values, see [Definitions](#definitions).

## Alert Behavior

- The stale pending and stuck processing alerts clear automatically about 15
  minutes after the outbox has no stale records. The cron not running alert
  clears after the next successful run.
- One stuck record can fire both the stuck processing and the stale pending
  alerts. A reset keeps the record's `created_at`, so if the re-enqueued job
  does not claim it quickly, it counts as stale pending. The two alerts
  describe different facts: a job got stuck, and the change still has not
  reached the descendants.
- The stuck processing alert fires once per reset. If it fires again about
  every 30 minutes, the same record keeps failing.
- Users can report propagation problems while no alert fires. Check for stale
  records in a Rails console with
  `Namespaces::StatePropagation.stale_pending(15.minutes.ago)`.
- Silencing is appropriate only during a deliberate, tracked pause of Sidekiq
  processing (for example, an open Change Request).

## Severities

- Default severity: `s3`, Slack-only (no `pager` label).
- This is not an outage. Descendants keep their previous state until
  propagation completes, so customers may report projects that are still
  active, or not scheduled for deletion, after their group changed state.
  This applies only where the `namespace_state_propagation` feature flag is
  enabled. With it disabled, an `ancestor_inherited` namespace reads its
  effective state from its closest ancestor with an explicit state.

## Verification

- Prometheus, on the affected environment at
  [dashboards.gitlab.net](https://dashboards.gitlab.net):
  - `sum(increase(gitlab_namespaces_state_propagation_stale_pending_total[15m]))`
  - `sum(increase(gitlab_namespaces_state_propagation_stuck_processing_total[15m]))`
  - `sum(increase(gitlab_namespaces_state_propagation_failures_total[1h])) by (target_state)`
  - `sum(increase(gitlab_sli_sidekiq_execution_total{worker="Namespaces::StatePropagationCronWorker"}[1h]))`,
    which stays above 0 while the cron runs
- Kibana: search the application log (`Gitlab::AppLogger`, index
  `pubsub-application-inf-gprd-*`) for the
  `Namespace state propagation failed` message, filtered by `gl_namespace_id`.
- [Organizations stage group dashboard](https://dashboards.gitlab.net/d/stage-groups-organizations)
  for the group's Sidekiq workers, including both propagation workers.

## Recent changes

- Check for recent deploys and for changes to these feature flags:
  - `namespace_state_propagation_outbox`, which controls whether a state
    change writes an outbox record at all. With it disabled, no records are
    written, so these alerts cannot fire.
  - `namespace_state_propagation`.

## Troubleshooting

1. **Find the stale records** in a Rails console:

   ```ruby
   Namespaces::StatePropagation.stale_pending(15.minutes.ago)
   Namespaces::StatePropagation.stuck_processing(30.minutes.ago)
   ```

   When the stuck processing alert fires, the cron run has already reset those
   records to `pending`, so `stuck_processing` usually returns nothing. They
   keep their `created_at`, so they show up under `stale_pending`.

   A stale record may be waiting on an older record in its hierarchy. List
   the records that block it:

   ```ruby
   record = Namespaces::StatePropagation.find(id)
   Namespaces::StatePropagation.for_self_and_hierarchy(record.namespace).where(id: ...record.id).order(:id)
   ```

   Troubleshoot the oldest blocking record first. When it completes, the
   worker enqueues jobs for the records that waited on it.

2. **Check why the worker fails.** Search the application log for
   `Namespace state propagation failed` with `gl_namespace_id` set to the
   record's `namespace_id`. A waiting record logs no failure, so search for
   the blocking record's `namespace_id` instead.
3. **Check that the worker runs.** Look for database health signal deferrals in
   `sidekiq_jobs_skipped_total{worker="Namespaces::StatePropagationWorker",reason="database_health_check"}`
   and concurrency limit throttling in
   `sidekiq_concurrency_limit_deferred_jobs_total{worker="Namespaces::StatePropagationWorker"}`.
   For the cron not running alert, check the same metrics and
   `sidekiq_jobs_failed_total` for
   `worker="Namespaces::StatePropagationCronWorker"`, and search the Sidekiq log
   for its errors.
4. **Re-run propagation** only when no job exists for the group, for example
   after a job was lost. The cron re-enqueues every group with `pending`
   records every 5 minutes, so a job usually exists already. While a job is
   queued or deferred, a manual call is deduplicated and dropped. While a job
   is running, a manual call makes it run once more after it finishes. Fix the
   cause from steps 2 and 3 first.

   ```ruby
   record = Namespaces::StatePropagation.find(id)
   Namespaces::StatePropagationWorker.perform_async(record.namespace_id)
   ```

   The worker stops without claiming a record while an older record in its
   hierarchy exists, `pending` or `processing`. Reset only a `processing`
   record that `stuck_processing(30.minutes.ago)` returns, with
   `record.release`, or leave it for the reconciliation worker to reset. A
   fresher `started_at` means a job may still be running it, and a reset can
   start a second run alongside it.
   `perform_async` keeps the database health signal deferral and concurrency
   limit, and runs the subtree walk in Sidekiq instead of the console. The
   worker deletes each record when its propagation completes. Confirm that the
   alert clears.

### Throttled backlog

A bulk archive, unarchive, or deletion of many groups can keep records
`pending` for more than 15 minutes while everything works. The backlog is
healthy and needs no action when:

- `sidekiq_concurrency_limit_deferred_jobs_total{worker="Namespaces::StatePropagationWorker"}`
  is rising,
- `gitlab_namespaces_state_propagation_failures_total` is flat, and
- `Namespaces::StatePropagation.stale_pending(15.minutes.ago).count` goes down
  between checks.

Let the backlog drain. The stale pending alert clears about 15 minutes after
the last stale record is processed.

## Escalation

- Primary contact: `#g_organizations` Slack channel
  ([team handbook](https://handbook.gitlab.com/handbook/engineering/development/dev/tenant-scale/organizations/)).
- For database-level blockers (statement timeouts, lock contention on
  `namespaces`), escalate to `#database_operations`.

## Definitions

- [Alert definition (Jsonnet source)](../../../libsonnet/alerts/namespace-state-propagation-alerts.libsonnet)
- [Generator wiring](../../../mimir-rules-jsonnet/namespace-state-propagation-alerts.jsonnet)
- Tunable values: the 15-minute `increase()` window and the 10-minute `for:`
  window on the stale pending alert, and the 30-minute window and 15-minute
  `for:` window on the cron not running alert. The 15-minute and 30-minute age
  thresholds are set in `Namespaces::StatePropagationCronWorker`.
  Check them against real data
  ([gitlab-org/gitlab#599316](https://gitlab.com/gitlab-org/gitlab/-/work_items/599316)).
- [Edit this playbook](https://gitlab.com/gitlab-com/runbooks/-/edit/master/docs/organizations/alerts/NamespaceStatePropagationStaleRecords.md)
- [Update the template used to format this playbook](https://gitlab.com/gitlab-com/runbooks/-/edit/master/docs/template-alert-playbook.md)

## Related Links

- [Related Organizations alerts](./)
- [Tracking issue: add alerts for stale propagation records](https://gitlab.com/gitlab-org/gitlab/-/work_items/599316)
- [Metric MR](https://gitlab.com/gitlab-org/gitlab/-/merge_requests/265352)
- [Namespace state propagation development docs](https://docs.gitlab.com/development/namespaces_state_propagation/)
