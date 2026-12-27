# CI partition sync lock contention on `p_ci_builds`

## Overview

GitLab creates the next CI partition (for example `ci_builds_118`) ahead of time, through the dynamic partition sync
(`Gitlab::Database::Partitioning.sync_partitions`). Because of foreign keys, each `ATTACH PARTITION` needs a
`SHARE ROW EXCLUSIVE` lock on other tables (see [the lock rule](#which-tables-an-attach-locks)). That lock conflicts
with every `INSERT`, `UPDATE` and `DELETE` on them:

- The attaches for the tables that point at `p_ci_builds` lock `p_ci_builds` and every one of its partitions, the
  busiest table on the CI database.
- The attach on `p_ci_builds` itself locks the tables it points at, `p_ci_pipelines`, `p_ci_stages` and
  `ci_resource_groups`, with all their partitions. It also locks the tables that point at it, such as
  `ci_pending_builds` and `ci_running_builds`.

While an attach waits for the lock, every new writer on the locked tables queues behind it. Runner traffic
(`POST /api/:version/jobs/request`, `PUT /api/:version/jobs/:id`, artifact uploads) and CI Sidekiq jobs stall, and the
`rails_primary_sql` Apdex of `patroni-ci` drops. Each attempt gives up after at most 1 s, so a single attempt is
short. The damage comes from many attempts in a row, and from several processes attempting at the same time.

This page covers how to recognise it, how to stop it, and how to get the partition created safely afterwards.

Incidents:

- [INC-15918](https://app.incident.io/gitlab/incidents/15918) /
  [production#23392](https://gitlab.com/gitlab-com/gl-infra/production/-/work_items/23392): partition 118 could not
  attach, and the `rails_primary_sql` Apdex of `patroni-ci` fell to 98.80%.
- [INC-16026](https://app.incident.io/gitlab/incidents/16026): the first syncs after re-enabling the flag. They ran
  one at a time, and the Apdex still fell to about 91%.
- [INC-643](https://app.incident.io/gitlab/incidents/643): automatic CI partition creation deadlocked against the live
  workload.

## Symptoms

- `rails_primary_sql` Apdex alerts for `patroni-ci`, in short dips that come back, often during deployments.
- On the primary, bursts of dozens to hundreds of backends waiting on a `Lock` / `relation` wait event, all blocked by
  one session running `ALTER TABLE ... ATTACH PARTITION` or `LOCK TABLE p_ci_builds ...`.
- `pg_locks_count` on `patroni-ci` shows `sharerowexclusivelock` and `accessexclusivelock` rising during each burst
  and returning to 0 between them. `ShareRowExclusiveLock` is the lock the writers queue behind: on `p_ci_builds`
  and its partitions for most attaches, and on `p_ci_pipelines`, `p_ci_stages` and the tables that point at
  `p_ci_builds` during the attach on `p_ci_builds` itself. Slow writes to pipelines and stages, not only builds, point
  to that attach.
  `AccessExclusiveLock` is taken on the brand-new partition tables while each attempt creates and attaches them. It
  blocks nothing on its own, but it is a reliable sign that an attempt is running.
- In Kibana (Rails logs): `Failed to create / detach partition(s)` with `AttemptsExhaustedError`, for CI tables.

## How the sync works

What one attempt does:

- `PartitionManager#create` creates the new partition tables and attaches them in one transaction, inside
  [`WithPartitioningLockRetries`](https://gitlab.com/gitlab-org/gitlab/-/blob/master/lib/gitlab/database/partitioning/with_partitioning_lock_retries.rb).
- That makes 20 attempts per table. The `lock_timeout` is 0.1–1 s per attempt, with sleeps of 0.05–5 s in between:
  about 30 s of waiting per table, plus the time the statements themselves take. When all 20 fail, it raises
  `AttemptsExhaustedError` and moves on to the next table. In INC-16026, a pass over all 11 tables took about 8
  minutes.

### Which tables an attach locks

Attaching a partition to a table `T` copies `T`'s foreign keys onto the new partition
([`CloneForeignKeyConstraints`](https://github.com/postgres/postgres/blob/REL_17_STABLE/src/backend/commands/tablecmds.c)).
On PostgreSQL 17 it takes:

1. `SHARE UPDATE EXCLUSIVE` on `T` itself.
2. For every table `T` points at: `SHARE ROW EXCLUSIVE` on that table **and on every one of its partitions**
   (`CloneFkReferencing`).
3. For every table that points at `T`: `SHARE ROW EXCLUSIVE` on that table, and on its parent only when it is
   partitioned (`CloneFkReferenced`).

For the CI sync this means:

- **Most of the 11 tables point at `p_ci_builds`.** Their attaches lock `p_ci_builds` and every `ci_builds_1xx`
  partition. How many do changes over time: the foreign key from `p_ci_build_trace_metadata` to `p_ci_builds` was
  removed in 19.6 (`20261105091331_remove_fk_from_p_ci_build_trace_metadata_to_p_ci_builds.rb`). That table now
  points at `p_ci_job_artifacts`, so its attach locks every `ci_job_artifacts_1xx` partition instead.
- **`p_ci_builds` itself** points at `p_ci_pipelines` (three foreign keys), `p_ci_stages` and `ci_resource_groups`.
  Its attach locks those and every `ci_pipelines_1xx` and `ci_stages_1xx` partition, then each table that points at
  `p_ci_builds`. On `p_ci_builds` it takes only `SHARE UPDATE EXCLUSIVE`.

Query 3 lists both directions for any table.

### What starts a sync

- `db:migrate` during every deployment, in the migrations pods.
- `Database::PartitionManagementWorker`, every 6 hours.
- Application boot, and anyone running the sync by hand, for example a `kubectl exec` into a toolbox pod.

These all call the same function. Before
[gitlab!267572](https://gitlab.com/gitlab-org/gitlab/-/merge_requests/267572), the only guard was a lease per table.
Two processes syncing *different* CI tables therefore still competed for the same `p_ci_builds` lock. In INC-15918,
three syncs overlapped and caused the worst dip.

### Other work that queues on the same locks

- `Database::FinalizePendingDetachPartitionsWorker` runs
  `LOCK TABLE p_ci_builds, p_ci_job_artifacts IN SHARE ROW EXCLUSIVE MODE`, at `:05` and `:45` from 23:05 to 04:45
  UTC. Its longer lock waits are gated by `ci_finalize_pending_detach_partitions_daily`
  ([gitlab!267391](https://gitlab.com/gitlab-org/gitlab/-/merge_requests/267391)). Lease guards for it are tracked in
  [gitlab#637975](https://gitlab.com/gitlab-org/gitlab/-/work_items/637975).
- Autovacuum takes `SHARE UPDATE EXCLUSIVE` on the table it is working on, which conflicts with `SHARE ROW
  EXCLUSIVE`. Following [the lock rule](#which-tables-an-attach-locks), an attach is blocked by autovacuum on any
  partition of a table it points at, and on any non-partitioned table that points at it. For the CI sync that is
  `ci_builds_1xx`, `ci_pipelines_1xx`, `ci_stages_1xx` and `ci_job_artifacts_1xx` partitions, `ci_resource_groups`,
  and plain tables such as `ci_pending_builds` and `ci_running_builds`. Autovacuum never processes a partitioned
  parent, so the partitioned tables that point at `p_ci_builds` do not block it. PostgreSQL only cancels a blocking
  regular autovacuum once the waiter runs its deadlock check, after `deadlock_timeout` (5 s on our clusters). The
  partition manager gives up after at most 1 s, so autovacuum never steps aside for it, and an anti-wraparound
  autovacuum never steps aside at all.

Slow partition creation on its own is not new: in earlier months the attach failed for days without causing an
incident. Concurrent syncs, the finalizer's longer waits, and long autovacuums together are what turned it into one.
Running one sync at a time is not enough on its own: in INC-16026 the syncs did not overlap, but anti-wraparound
autovacuums were running on several `ci_builds_1xx` partitions, and every pass queued 300 or more backends.

## Diagnose

Run these on the `patroni-ci` primary. Find it with `gitlab-patronictl list`, then open `sudo gitlab-psql` on that
node. All queries are read-only.

### 1. Watch for attach sessions and the queue behind them

```sql
SELECT now(),
       count(*) FILTER (WHERE query ILIKE '%ATTACH PARTITION%')        AS attach_sessions,
       count(*) FILTER (WHERE cardinality(pg_blocking_pids(pid)) > 0)  AS blocked_backends,
       count(*) FILTER (WHERE wait_event_type = 'Lock')                AS lock_waiters,
       string_agg(DISTINCT CASE WHEN query ILIKE '%ATTACH PARTITION%'
                  THEN pid || ' started ' || to_char(backend_start, 'HH24:MI:SS') || ' ' || substring(query from 'ALTER TABLE "?([a-z_]+)')
                  END, ', ')                                           AS attach_detail
FROM pg_stat_activity
WHERE pid <> pg_backend_pid();
\watch 2
```

During a burst, `attach_sessions` is 1 or more and `blocked_backends` jumps from about 0 to tens or hundreds.
`attach_detail` names the table being attached. More than one attach session at the same time means several syncs
are running together.

### 2. See what the attach waits on, and what blocks it

```sql
SELECT a.pid, substring(a.query from 'ALTER TABLE "?([a-z_]+)') AS attaching,
       l.relation::regclass AS waiting_on, l.mode
FROM pg_stat_activity a JOIN pg_locks l ON l.pid = a.pid AND NOT l.granted
WHERE (a.query ILIKE '%ATTACH PARTITION%' OR a.query ILIKE 'LOCK TABLE%')
  AND a.pid <> pg_backend_pid();
\watch 1
```

You should see `ShareRowExclusiveLock` on one of the tables from [the lock rule](#which-tables-an-attach-locks).
For the tables that point at `p_ci_builds`, that is `p_ci_builds` or one of its `ci_builds_1xx` partitions. For the
attach on `p_ci_builds` itself, it is usually `p_ci_pipelines`, `p_ci_stages` or one of their `_1xx` partitions,
because those are locked first, and otherwise one of the tables that point at `p_ci_builds`. To see which sessions it
waits for, check
`pg_blocking_pids(<pid>)` against `pg_stat_activity`, and look for `autovacuum:` entries in `backend_type` and
`query`:

```sql
SELECT p.pid, now() - a.xact_start AS age, p.relid::regclass, p.phase, left(a.query, 80)
FROM pg_stat_progress_vacuum p JOIN pg_stat_activity a USING (pid);
```

The Postgres log does not record these waits. `log_lock_waits` only logs waits longer than `deadlock_timeout` (5 s),
and every attempt here gives up after 1 s or less.

### 3. Check how far the next partition got

```sql
SELECT id, status, current_from, current_until FROM ci_partitions ORDER BY id DESC LIMIT 3;
```

Status `2` (current) is the partition CI writes to now, and `0` (preparing) is the next one. The next partition only
moves to `1` (ready) once every table has it
([`Ci::Partitions::SyncService`](https://gitlab.com/gitlab-org/gitlab/-/blob/master/app/services/ci/partitions/sync_service.rb)),
so CI keeps writing to the current partition until then.

List the tables still missing the next partition. Replace `117` and `118` with the current and next partition IDs:

```sql
SELECT p.relname AS parent_missing_next
FROM pg_partitioned_table pt JOIN pg_class p ON p.oid = pt.partrelid
WHERE p.relname LIKE 'p\_ci\_%'
  AND EXISTS     (SELECT 1 FROM pg_inherits i JOIN pg_class c ON c.oid = i.inhrelid
                  WHERE i.inhparent = p.oid AND c.relname LIKE '%\_117')
  AND NOT EXISTS (SELECT 1 FROM pg_inherits i JOIN pg_class c ON c.oid = i.inhrelid
                  WHERE i.inhparent = p.oid AND c.relname LIKE '%\_118')
ORDER BY 1;
```

If the list is `p_ci_builds` and tables that point at it, this page applies. To see every table an attach on one of
them locks, list its foreign keys in both directions. Set `t` to the table that is missing the partition:

```sql
\set t p_ci_builds
SELECT CASE WHEN k.conrelid = :'t'::regclass THEN 'points at' ELSE 'pointed at by' END AS direction,
       CASE WHEN k.conrelid = :'t'::regclass THEN k.confrelid ELSE k.conrelid END::regclass AS other_table,
       k.conname
FROM pg_constraint k
WHERE k.contype = 'f' AND k.conparentid = 0
  AND (k.conrelid = :'t'::regclass OR k.confrelid = :'t'::regclass)
ORDER BY 1, 2;
```

`points at` rows are locked together with every one of their partitions, and `pointed at by` rows are locked on the
parent only ([the lock rule](#which-tables-an-attach-locks)).

### 4. Find what starts the syncs

`client_addr` in `pg_stat_activity` shows a PgBouncer or pod address, not the job. To find the source, search the
Rails logs in Kibana for `Syncing dynamic postgres partitions` around each burst, and check the pod name. For
`kubectl exec` sessions, the GKE audit logs (`pubsub-gke-audit-inf-gprd`) show who ran the exec and when.

## Mitigate

Disable the partition sync. The `partition_manager_sync_partitions` ops flag makes `sync_partitions` return early
([`partitioning.rb`](https://gitlab.com/gitlab-org/gitlab/-/blob/master/lib/gitlab/database/partitioning.rb)), for
deployments, the cron worker and manual runs alike:

```shell
/chatops gitlab run feature set partition_manager_sync_partitions false
/chatops gitlab run feature get partition_manager_sync_partitions
```

A sync that is already running is not stopped. It finishes its remaining attempts, about 30 s of waiting per table plus
the statements themselves, and then exits. With all 11 tables still to attach, that can be 6–8 minutes after you
disable the flag (a pass took about 8 minutes in INC-16026), so attach sessions in that time do not mean the flag
failed. Watch query 1 until `attach_sessions` stays at 0 through the next deployment window.

If the bursts come from `LOCK TABLE` statements by the finalizer instead, also disable its flag:

```shell
/chatops gitlab run feature set ci_finalize_pending_detach_partitions_daily false
```

Do not terminate an anti-wraparound autovacuum (`autovacuum: VACUUM ... (to prevent wraparound)`) to make room for the
attach. Transaction ID wraparound is a far worse outage. See [check_wraparound](../patroni/check_wraparound.md).

### What disabling the flag affects

The flag also stops `drop_detached_partitions` and `finalize_pending_detach_partitions`. It applies to every
partitioned table on every database, not only CI.

- **CI writes are not affected.** The next CI partition stays in preparing, and CI keeps writing to the current one.
  The current partition grows past its usual size until the next one is ready.
- **Time-based partitions have headroom.** Monthly partitions are created 6 months ahead and daily partitions 28 days
  ahead. Turn the sync back on well within the 28 days.
- **Retention stops.** Old partitions are not detached or dropped, so disk use grows. Tables that rotate to a new
  partition when the current one is done keep growing on their current partition.

## Re-enable and create the partition

Do not re-enable the flag without a plan. The first sync retries the same attaches and can bring the bursts straight
back.

1. Make sure only one process can sync each database at a time
   ([gitlab!267572](https://gitlab.com/gitlab-org/gitlab/-/merge_requests/267572) must be deployed to gprd).
2. Keep `ci_finalize_pending_detach_partitions_daily` disabled until
   [gitlab#637975](https://gitlab.com/gitlab-org/gitlab/-/work_items/637975) is deployed.
3. Pick a low-traffic window outside the finalizer schedule (23:05–04:45 UTC). Before you start, check query 2's
   vacuum query: no autovacuum should be running on any partition of a table that the attaching tables point at, or on
   a non-partitioned table that points at them (query 3 lists both). For the CI sync that is `ci_builds_1xx`,
   `ci_pipelines_1xx`, `ci_stages_1xx` and `ci_job_artifacts_1xx` partitions, `ci_resource_groups`, and plain tables
   such as `ci_pending_builds` and `ci_running_builds`.
4. Tell the EOC, re-enable the flag, and watch query 1 on the primary:

   ```shell
   /chatops gitlab run feature set partition_manager_sync_partitions true
   ```

5. If `blocked_backends` climbs into the tens and stays there for more than a few seconds, disable the flag again.
6. When query 3 returns no rows, every table has the next partition, and the next CI partition can become ready.
   Leave the flag on.

## Related

- [PostgreSQL locking](../patroni/postgresql-locking.md)
- [Postgres maintenance and the DDL feature flags](../patroni/postgres-maintenance.md)
- [Rails SQL Apdex alerts](../patroni/rails-sql-apdex-slow.md)
- [PatroniDeadlocksDetected](../patroni/alerts/PatroniDeadlocksDetected.md)
