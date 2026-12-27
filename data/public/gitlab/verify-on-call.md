# Verify On Call

The landing page for engineers on the Verify on-call rotation: what to do when paged,
where to look, what is and is not Verify's, and who to escalate to. Shared on-call and
incident policy is linked, not repeated. The schedule, roster, and timers live in
incident.io and the [rotation issue](https://gitlab.com/gitlab-org/verify-stage/-/work_items/640),
not here.

**Draft.** Items the rotation DRI and service owners have not confirmed are listed under
[Not yet confirmed](#not-yet-confirmed).

## Just got paged? Start here

1. **Acknowledge within 15 minutes**, then open the incident channel. The handbook's
   [on-call expectations](https://handbook.gitlab.com/handbook/engineering/infrastructure-platforms/incident-management/on-call/#on-call-responsibilities-and-expectations-for-both-tier-1-and-tier-2)
   apply to this rotation.
2. **Check the environment label on the alert.** `gprd` is production. Alerts from
   `ops`, `gstg`, or `pre` are rarely urgent.
3. **Check for an existing incident** in `#incidents-dotcom` or `#incidents` and join
   it. If there is none and the impact is real, declare one. The
   [alert handling process](../incident-io/oncall.md#on-call-alert-handling-process)
   has the steps.
4. **Find the alert in the [quick cards](#quick-cards-for-the-paging-alerts)** and open
   the first view. Set the dashboard's environment and datasource to match the alert
   before reading any panel.
5. **Decide what you are looking at:** CI is degraded, a dependency is failing, the
   metric is missing, or the alert is not Verify's.
6. **Not sure, or need access you lack?** Run `/inc escalate` in the incident channel
   and pick the SRE on call. Escalating early is the right call, not a failure.
7. **Post a first update** using the [template](#templates), with time-locked links.

Take only actions a playbook documents and you are authorized to take. Do not
experiment in production.

Who leads the incident: incident.io [assigns the lead](../incident-io/oncall.md)
automatically. For S3 and S4 it is the engineer on call who received the page. For S1
and S2 it is the incident manager. While the SRE on call is still first responder for
these alerts, the S3 and S4 lead is the SRE and you join as the subject expert. Once
Verify takes the pager, expect to lead the S3 and S4 incidents you are paged for.

## Quick cards for the paging alerts

One row per signal that is labelled to page in the generated rules. The runbooks
disagree on some of these severities; see [Not yet confirmed](#not-yet-confirmed).
"Open first" is on the
[Pipeline Observability dashboard](https://dashboards.gitlab.net/d/ci-orchestration-pipeline-observability)
unless it says otherwise. The linked playbook has the full steps.

| Alert signal | What users see | Open first | Then check | Escalate to |
| --- | --- | --- | --- | --- |
| Pipeline creation, queue duration ([playbook](../ci-orchestration/alerts/CiOrchestrationServicePipelineCreationSidekiqSLOViolation.md)) | Pipelines appear late after a push or merge request | Pipeline Creation section: which `CreatePipelineWorker` is slow to start | [Sidekiq queue detail](https://dashboards.gitlab.net/d/sidekiq-queue-detail): a deep queue that is draining slowly means a backlog, not a code fault. Look for one account or project creating most of the jobs. | SRE on call for Sidekiq capacity or to block an abusive account |
| Pipeline creation, execution apdex or errors ([playbook](../ci-orchestration/alerts/CiOrchestrationServicePipelineCreationSidekiqSLOViolation.md)) | Pipelines slow to create, or silently not created | Pipeline Creation section: which worker is slow or failing | Errors clustered on one project or storage node point at [Gitaly](https://dashboards.gitlab.net/d/gitaly-main). Slow across the board points at [CI Postgres](https://dashboards.gitlab.net/d/patroni-ci-main). Started right after a deploy or flag change points at CI code. | Gitaly owners, the database on call, or the owning Verify group, depending on which it is |
| Pipeline processing, queueing ([playbook](../ci-orchestration/alerts/CiOrchestrationServicePipelineProcessingSidekiqSLOViolation.md)) | Pipelines hang between stages | Pipeline Processing section: which worker is waiting | "Pipeline processing workers concurrency" panel: at the limit means jobs are being deferred. Check for an unusual jump in pipelines created, such as a mass retry. | SRE on call if capacity or limits need changing |
| Pipeline processing, execution apdex or errors ([playbook](../ci-orchestration/alerts/CiOrchestrationServicePipelineProcessingSidekiqSLOViolation.md)) | Finished jobs do not update; pipelines stall | Pipeline Processing section: which worker is slow or failing | "Pipeline processing avg DB duration" panel: high database time means contention on [CI Postgres](https://dashboards.gitlab.net/d/patroni-ci-main). Otherwise check recent deploys. | The database on call for contention; the owning Verify group for a code regression |
| Job infra failure ratio ([playbook](../ci-orchestration/alerts/CiOrchestrationServiceJobInfraFailureRatioErrorSLOViolation.md)) | Jobs on GitLab-operated runners fail for reasons outside the user's script | Job Failures section, "Job failures - system-caused - GitLab runners" panel: the top reason | `runner_system_failure`: runner fleet, Gitaly, or registry. `scheduler_failure`: Sidekiq. `data_integrity_failure`: database or a recent migration. `job_router_failure`: the job router. | Runners Platform for the fleet; otherwise the owner of the service the reason points to |
| Pipelines created, traffic cessation | No pipelines are being created at all | Pipeline Creation section: confirm the creation rate is really zero | A true zero is a strong outage signal. Check whether `PipelineCreationMetricsWorker` is running, then the creation workers. | Declare an incident and bring in the SRE on call |
| Traffic absent, on pipelines created or any signal above | Often nothing | The alert's own query: has the metric disappeared, or is it zero? | Compare with a related signal that should move with it. A vanished metric with healthy neighbours is a metrics problem. | SRE on call for metrics collection |

How the alert types differ:

- **SLO violation:** the signal is too slow or failing too often.
- **Request rate drop:** the signal fell well below its usual level, but not to zero.
- **Traffic cessation:** the signal was flowing and is now exactly zero.
- **Traffic absent:** the metric itself has disappeared.

Some alerts only post to `#s_verify_alerts` and do not page: the
[pipelines created](../ci-orchestration/alerts/CiOrchestrationServicePipelinesCreatedRequestRateDrop.md)
and [pipelines finished](../ci-orchestration/alerts/CiOrchestrationServicePipelinesFinishedRequestRateDrop.md)
rate drops, [job queue duration](../ci-orchestration/alerts/CiOrchestrationServiceJobQueueDurationApdexSLOViolation.md),
and the traffic cessation and traffic absent alerts for pipelines finished and job
queue duration. They do not open an incident for you, so declare one if the impact is
real.

Starting from a customer report instead of an alert? Use the symptom table in the
[CI Orchestration runbook](../ci-orchestration/README.md#common-customer-facing-symptoms),
which also explains which workers sit behind each signal.

## While you investigate

For the general method of working from a symptom to a cause, read
[Incident Diagnosis in a Symptom-based World](../tutorials/diagnosis.md). The notes
below are the parts specific to CI.

**What changed?** Most incidents follow a change.

- Deployments: the [deployment overview](https://dashboards.gitlab.net/d/general-deployment-home),
  the `#announcements` channel, or `/chatops run auto_deploy status`.
- Feature flags: the [feature flag log](https://gitlab.com/gitlab-com/gl-infra/feature-flag-log/-/issues),
  looking for toggles that touch CI or pipelines.
- Traffic: compare with the same hour in earlier weeks before calling a drop or spike a
  fault.

**Capture evidence that lasts.**

- Follow [Working on the alert](../incident-io/oncall.md#working-on-the-alert) for
  time-locked Grafana and Kibana links and for sourcing screenshots.
- In hand-written queries, use `sum(rate(...))`, never `rate(sum(...))`.

## Ours or not ours

A problem that hurts CI is not automatically Verify's. CI Orchestration is a virtual
service: it has no infrastructure of its own and watches signals emitted by Sidekiq, the
API, and other services.

| Component | Owner | What to do |
| --- | --- | --- |
| [CI Orchestration](../ci-orchestration/README.md) signals: pipeline creation, pipeline processing, job queueing, infra-caused job failures | Verify. The alerts carry `team: verify`; the service catalog owner is `pipeline_execution`. | Investigate using the quick cards. |
| [Pipeline authoring features](README.md): CI config, variables, inputs | Verify:Pipeline Authoring | Use the runbook for the feature, starting from [Pipeline Creation](pipeline-creation.md). |
| [CI Runners](../ci-runners/README.md): runner managers and fleets | Runners Platform, which has its own Tier 1 rotation | Escalate to Runners Platform. The [troubleshooting guide](../ci-runners/troubleshooting-guide.md) helps with read-only triage. |
| [CI Postgres](../patroni-ci/README.md) | The database team | Escalate to the database on call. The saturation alerts below reach Verify first. |
| [Sidekiq](../sidekiq/README.md), API, Web, Gitaly | Each service's owner in `services/service-catalog.yml` | Follow that service's runbook and escalate to its owner. |

Three CI Postgres saturation alerts carry the Verify team label and post to
`#s_verify_alerts` at S3:

- `PrimaryDatabaseCPUSaturation`:
  [CPU saturation runbook](../patroni/primary_db_node_cpu_saturation.md)
- `PrimaryDatabaseWALGenerationSaturationSustainedOver150MBS` and
  `PrimaryDatabaseWALGenerationSaturationSpike`:
  [WAL generation saturation runbook](../patroni/primary_db_node_wal_generation_saturation.md)

They can mean CI queries are loading the database, or that the database itself is
unhealthy. Verify looks first, using the runbook for the alert. If the evidence points
at database health, or you cannot tell, escalate to the database on call.
Whether these alerts stay with Verify was still
[under discussion](https://gitlab.com/gitlab-com/runbooks/-/merge_requests/12306) when
this page was written.

If an alert reaches Verify and the evidence points elsewhere, hand it to the owner and
open a follow-up issue. Do not change routing yourself.

### Who is paged first

The [Tier 1 handbook](https://handbook.gitlab.com/handbook/engineering/infrastructure-platforms/incident-management/on-call/tier-1/)
says the SRE on call stays first responder for a service's alerts until the owning team
takes over the pager. The [rotation issue](https://gitlab.com/gitlab-org/verify-stage/-/work_items/640)
says which phase Verify is in.

- **Before Verify takes the pager.** You are brought in by a person through the
  incident, as the subject expert.
- **After Verify takes the pager.** You are paged directly and escalate to the SRE on
  call when you need help. The SRE on call is the fallback for a missed page or a gap
  in the schedule.

The live route in incident.io has not been confirmed against this. If a page reaches
you, respond to it. Never assume someone else is covering.

## Escalating

Run `/inc escalate` in the incident channel, or use the escalate control in the
incident sidebar, and pick the team. See [how to escalate](../../on-call/README.md#how-to-escalate)
and [on-call with incident.io](../incident-io/oncall.md#manual-escalation).

| Situation | Escalate to |
| --- | --- |
| You need SRE help, or access you do not have | The SRE on call |
| The cause is a dependency | That team's on call: Runners Platform, the database team, Gitaly, and so on |
| It is wider than CI | The incident manager, through the incident |
| You cannot tell who owns it | The SRE on call. Say what you know and what you could not determine. |
| The schedule, notifications, or incident.io are not working | The rotation DRI on the [rotation issue](https://gitlab.com/gitlab-org/verify-stage/-/work_items/640). If incident.io is down, follow [What if incident.io is down?](https://handbook.gitlab.com/handbook/engineering/infrastructure-platforms/incident-management/incident-io-down/) |

**Missing access mid-incident?** Page the SRE on call, resolve the incident together,
then open a corrective action to request the access and add it to onboarding. This is
the handbook's [intended loop](https://handbook.gitlab.com/handbook/engineering/infrastructure-platforms/incident-management/on-call/tier-2-path-to-tier-1/).

**Just have a question?** Ask in `#s_verify_alerts`, then `#g_pipeline-execution` or
`#g_pipeline-authoring`. A question in a channel does not page anyone, so escalate as
soon as there is real impact.

## Updates and handoff

At shift change, hand off any incident that is still open. Post the handoff note in the
incident. The handoff is complete only when the incoming responder has accepted it
there. Until then, you still own it.

### Templates

First update, once you have looked at the alert:

```text
Alert: <alert name and link>
Impact: <who is affected and how, or "none confirmed yet">
Scope: <environment, sources, runner types, projects>
Started: <absolute time, UTC>
What I see: <one or two facts, each with a time-locked link>
Current theory: <service degraded / dependency / telemetry / misroute / unknown>
Doing next: <the next check>
Next update: <absolute time, UTC>
```

Handoff note:

```text
Handing off to: <incoming responder>
Impact now: <current impact and scope>
Evidence: <links>
Tried: <action> -> <result>, for each action
Mitigation in place: <what, since when, how to undo>
Open decisions and risks: <list>
Owner now: <who>
Next check-in: <absolute time, UTC>
```

After the incident, record follow-ups for missing documentation, noisy alerts, access
gaps, and suspected misrouting as issues linked from the incident. For reviews and
corrective actions, follow the
[incident review handbook](https://handbook.gitlab.com/handbook/engineering/infrastructure-platforms/incident-review/).

## Before your shift

- [ ] **Find your shift** on the schedule linked from the
      [rotation issue](https://gitlab.com/gitlab-org/verify-stage/-/work_items/640).
- [ ] **Need to swap a shift?** Ask in `#tier-2-devops-rotation-swaps`, the channel
      for Tier 2 swaps with peers in your timezone. Give your shift dates and times
      with the timezone, and say whether you need full or partial coverage.
- [ ] **Set up notifications and send yourself a test page** with the
      [responder quick start](../incident-io/oncall.md#responder-quick-start-guide).
      Check the test arrives with "do not disturb" on.
- [ ] **Join the channels:** `#s_verify_alerts`, `#g_pipeline-execution`,
      `#g_pipeline-authoring`, `#production`, `#incidents`, `#incidents-dotcom`,
      `#tier-2-devops-rotation-swaps`.
- [ ] **Confirm these load for you:**
  - Dashboards:
    [Pipeline Observability](https://dashboards.gitlab.net/d/ci-orchestration-pipeline-observability),
    [CI Orchestration overview](https://dashboards.gitlab.net/d/ci-orchestration-main/ci-orchestration-overview),
    [CI Runners](https://dashboards.gitlab.net/d/ci-runners-main),
    [CI Postgres](https://dashboards.gitlab.net/d/patroni-ci-main),
    [Sidekiq queue detail](https://dashboards.gitlab.net/d/sidekiq-queue-detail)
  - [Current CI Orchestration alerts](https://alerts.gitlab.net/#/alerts?filter=%7Btype%3D%22ci-orchestration%22%2C%20tier%3D%22sv%22%7D)
  - Logs in [Kibana](https://log.gprd.gitlab.net) ([guide](../elastic/kibana.md)) and
    errors in Sentry ([guide](../sentry/README.md))
- [ ] **Read the first incident** under
      [Past incidents](#past-incidents-worth-reading), and shadow a shift or do a
      tabletop if you can.

Background reading: the handbook's
[Tier 1 on-call page](https://handbook.gitlab.com/handbook/engineering/infrastructure-platforms/incident-management/on-call/tier-1/#tier-1-for-service-teams-steoc)
for what a service team on call is responsible for, and
[Your first shift](https://handbook.gitlab.com/handbook/engineering/devops/oncall/your-first-shift/),
written for the DevOps Tier 2 rotation.

## Past incidents worth reading

**Real, and a CI problem: merge request pipelines not triggering.**
[Incident review](https://gitlab.com/gitlab-com/gl-infra/production/-/work_items/22431).

- One account created a very large number of merge request pipelines and saturated the
  `urgent-ci-pipeline` Sidekiq shard, so pipelines did not start for everyone.
- Queue duration collapsed early and clearly while execution errors barely moved. Bad
  queue duration with healthy errors means a backlog, not a bug.
- The fixes were blocking the account, deleting its queued jobs, and scaling the shard.
  SRE did all three. The review lists earlier incidents with the same failure.

**Noise: two pipeline processing error spikes.**
[One during node pool upgrades](https://gitlab.com/gitlab-com/gl-infra/production/-/work_items/22501),
[one with no cause found](https://gitlab.com/gitlab-com/gl-infra/production/-/work_items/22389).

- Both were in the `ops` environment, not production, and cleared on their own.
- In one, responders lost time because the dashboard's default datasource was not the
  environment that alerted.

## Not yet confirmed

To be settled by the rotation DRI with the service owners:

- Verify's exact responsibility for each component above, in the current phase.
- The live incident.io route for the paging-labelled alerts.
- Severity: the generated rules have the pipeline creation, pipeline processing, and
  job infra failure SLO violations at S2 with a paging label, while the CI
  Orchestration runbook and those three playbooks say S3 and Slack-only. The
  [Pipeline Creation](pipeline-creation.md) runbook says the creation alerts are S2
  and page.
- Whether the CI Postgres saturation alerts stay routed to Verify.
- The shift-change handoff procedure, an open decision on the rotation issue.
- Which feature flags are safe to turn off in an incident, and how to request a
  rollback.
- Whether Verify engineers get Rails console or other production access.
- Exact team names to pick in the escalate form for Gitaly and the database team.

Still to write: playbooks for the traffic cessation and traffic absent alerts, and saved
log searches for the pipeline creation and processing workers.

## Maintaining this page

The Verify rotation DRI maintains this page. Review it when a service's ownership, an
alert's route or severity, or the rotation's phase changes, or when an incident shows
it was wrong.
