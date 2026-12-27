# Growth – Trials Health Runbook

This runbook covers the GitLab trial provisioning pipeline end-to-end: SaaS
trial creation, SM trial activation, and the Workato lead handoff to the CRM.

> **Note:** Alerts for this pipeline are generated from two SLIs on the
> `customersdot` service, `growth_trial_creation` and
> `growth_sm_trial_activation`, defined in
> [`metrics-catalog/services/customersdot.jsonnet`](../../metrics-catalog/services/customersdot.jsonnet).
> They carry the `activation` team and feature category and are non-paging (s3).
> Both SLIs are currently `experimental`: they produce recording rules only, so
> **no alerts fire yet**. The Workato lead handoff has no dedicated SLI; it is
> part of the existing `customers_dot_sidekiq_jobs` SLI.

---

## Overview

Use this runbook when GitLab trial provisioning degrades in production (`gprd`).
The pipeline spans two services:

- **CustomersDot** (`gitlab-subscriptions-prod`) handles trial creation requests
  from GitLab.com, SM activation via `cloudActivationActivate`, and the Workato
  lead handoff via `Workato::CreateLeadJob`.
- **GitLab.com Rails** handles SaaS trial registration and calls CustomersDot
  to create the trial.

Failures here mean potential customers cannot start trials, which directly
affects Growth team OKRs and revenue pipeline.

## Services

- [CustomersDot service overview](https://dashboards.gitlab.net/d/customersdot-main)
- [Growth – Trials Health dashboard](https://dashboards.gitlab.net/d/customersdot-growth-trials-health)
- **Team:** Growth / Monetization — `#g_growth` on Slack
- **Error budget reports:** `#s_growth` (`activation` team)
- **Alerts channel:** `#g_growth_trials_alerts` (routed via the `activation`
  team's `slack_alerts_channel` in `services/teams.yml`)
- **CustomersDot oncall/incidents:** `#f_customersdot`

## Metrics

| SLI | Counters | Baseline (gprd) |
| --- | --- | --- |
| `growth_trial_creation` | `gitlab_sli_customers_dot_growth_trials_total` / `_error_total` `{flow="trial_creation"}` | ~3/min |
| `growth_sm_trial_activation` | `gitlab_sli_customers_dot_growth_trials_total` / `_error_total` `{flow="sm_trial_activation"}` | ~100–123/week |
| `customers_dot_sidekiq_jobs` (Workato lead handoff) | `gitlab_sli_customers_dot_sidekiq_jobs_total` / `_error_total` `{endpoint_id="Workato::CreateLeadJob"}` | Proportional to trial creation |

CustomersDot exports the `growth_trials` counters from
[customers-gitlab-com!16783](https://gitlab.com/gitlab-org/customers-gitlab-com/-/merge_requests/16783).
The dashboard's trial panels read these counters directly, in the
`Mimir - Fulfillment Platform` datasource. That way they also show the
`sm_trial_request` flow, which has no SLI or recording rules. The Workato panels
read the `customers_dot_sidekiq_jobs` and `queue_durations` recording rules. SLO targets are
under [Alert Behavior](#alert-behavior).

If the series stop appearing in Grafana, check that CustomersDot metrics are
still reaching Mimir before assuming the service is healthy. See step 4 of
[Trial creation stopped](#trial-creation-stopped).

### SM trial activations only: `source_class_name="Trial"`

`cloudActivationActivate` handles both trial and subscription activations.
`CloudActivations::ActivateService` only counts `flow="sm_trial_activation"`
when the activation's source is a `Trial`, so the SLI excludes subscription
activations.

For logs, filter on `jsonPayload.source_class_name="Trial"`. The service sets
this field via `SafeRequestStore`, and it appears in both the lograge request
log and the service log lines. It was added in
[customers-gitlab-com!15060](https://gitlab.com/gitlab-org/customers-gitlab-com/-/merge_requests/15060).
Without it, log queries mix in subscription activations.

## Alert Behavior

| SLI | Error SLO | Severity | Status | Notes |
| --- | --- | --- | --- | --- |
| `growth_trial_creation` | 99% | s3, non-paging | Experimental: recording rules only | Will alert on error-ratio burn rate and traffic cessation once it leaves experimental |
| `growth_sm_trial_activation` | 95% | s3, non-paging | Experimental: recording rules only | ~100/week is too sparse for burn-rate alerts; traffic cessation is disabled. Use the 28-day error budget |
| `customers_dot_sidekiq_jobs` (Workato lead handoff) | Existing | s3 | Alerting | `CustomersdotServiceCustomersDotSidekiqJobs*` alerts cover all CustomersDot Sidekiq jobs, not `Workato::CreateLeadJob` alone |

TODO: add the generated alert names for `growth_trial_creation` once it leaves
experimental and its alerts appear under
`mimir-rules/fulfillment-platform/customersdot/`.

Silencing: alerts can be silenced in Alertmanager during planned CustomersDot
maintenance windows or when a known incident is already being worked.

## Severities

All Growth trial SLI alerts are **s3 and non-paging**.

- **Trial creation errors or traffic cessation:** Triage within 30 minutes during
  business hours. Create an incident if the error ratio is still climbing or
  trial creation has stopped entirely. All customers attempting to start a
  GitLab.com trial are affected.

- **SM trial activation:** No burn-rate alerts. Review the error budget and the
  dashboard when investigating reports from SM customers who cannot activate
  trial licenses.

- **Workato lead handoff:** Trial creation is unaffected; only CRM data
  is impacted. Investigate within the business day. No incident required unless
  data loss is significant and unrecoverable.

## Recent changes

When an alert fires, check for recent changes that may have caused it:

- [CustomersDot recent deployments](https://gitlab.com/gitlab-com/gl-infra/k8s-workloads/gitlab-com/-/merge_requests?scope=all&state=merged&label_name[]=Service%3A%3ACustomersDot)
  — look for merges in the last 2 hours
- [gitlab-org/customers-gitlab-com recent MRs](https://gitlab.com/gitlab-org/customers-gitlab-com/-/merge_requests?scope=all&state=merged)
- [GitLab.com recent deployments](https://dashboards.gitlab.net/d/general-deployment-home)
  — when trial creation has stopped and CustomersDot is healthy

## Dependencies

The trial provisioning pipeline depends on all of the following:

| Dependency | Type | Failure symptom |
| --- | --- | --- |
| CustomersDot Rails app (`gitlab-subscriptions-prod`) | Internal | All trial SLIs |
| CustomersDot metrics → Mimir (`fulfillment-platform` tenant) | Internal | Series absent; false traffic cessation |
| `cloud_activation_key` service | Internal | SM activation failures |
| Workato API | External | `Workato::CreateLeadJob` errors only |
| GitLab.com Rails (`gprd`) | Internal | SaaS trial creation failures |

---

## Investigation

### Trial creation error spike

**SLI:** `growth_trial_creation` (s3, non-paging; experimental)
**Signal:** error ratio for `flow="trial_creation"` burning the 99% SLO.

**What it means:** CustomersDot is failing to provision SaaS trials at an elevated
rate. The baseline error ratio is near zero.

**Investigation steps:**

1. Open the dashboard panel:
   [Growth – Trials Health → Error ratio by flow](https://dashboards.gitlab.net/d/customersdot-growth-trials-health?var-environment=gprd)
   (`trial_creation` series)

2. Check GCP Logs Explorer for CustomersDot errors:

   ```
   resource.type="gce_instance"
   logName="projects/gitlab-subscriptions-prod/logs/rails.production"
   jsonPayload.type="customersdot"
   jsonPayload.severity="ERROR"
   ```

   Project: `gitlab-subscriptions-prod`

3. Check GCP Logs Explorer for trial creation server errors. Open the
   [trial creation logs](https://console.cloud.google.com/logs/query;query=resource%2Etype%3D%22gce%5Finstance%22%0AlogName%3D%22projects%2Fgitlab%2Dsubscriptions%2Dprod%2Flogs%2Frails%2Eproduction%22%0AjsonPayload%2Econtroller%3D%22Trials%3A%3AGitlabCom%3A%3AUltimatesController%22?project=gitlab-subscriptions-prod)
   (the same query as the dashboard panel's data link) and add
   `jsonPayload.status>=500`:

   ```
   resource.type="gce_instance"
   logName="projects/gitlab-subscriptions-prod/logs/rails.production"
   jsonPayload.controller="Trials::GitlabCom::UltimatesController"
   jsonPayload.status>=500
   ```

   Project: `gitlab-subscriptions-prod`

4. Check CustomersDot incident history and recent deploys in `#f_customersdot`.

5. If the spike correlates with a deploy, consider reverting via the standard
   CustomersDot rollback process.

**Resolution:** No alert fires for this SLI while it is experimental. Treat the
incident as resolved when the `trial_creation` error ratio returns to baseline.

**Possible resolutions:** No past incidents documented yet. Add links here after
the first real firing.

---

### SM trial activation failures

**SLI:** `growth_sm_trial_activation` (s3, non-paging; experimental, no burn-rate
or traffic cessation alerts)
**Signal:** error ratio for `flow="sm_trial_activation"` against the 95% SLO,
best read over the 28-day error budget.

**What it means:** Self-managed trial activations via `cloudActivationActivate` are
failing. Baseline is near zero (~100–123 SM activations/week in gprd). Any sustained
failures are notable and affect SM customers trying to activate trials.

**Investigation steps:**

1. Open the dashboard panel:
   [Growth – Trials Health → Error ratio by flow](https://dashboards.gitlab.net/d/customersdot-growth-trials-health?var-environment=gprd)
   (`sm_trial_activation` series; expect spiky ratios at this volume)

2. Check GCP Logs Explorer for SM activation failures:

   ```
   resource.type="gce_instance"
   logName="projects/gitlab-subscriptions-prod/logs/rails.production"
   jsonPayload.message="Trial creation failed"
   ```

   For a full request trace, find the `correlation_id` from a failure entry, then:

   ```
   resource.type="gce_instance"
   logName="projects/gitlab-subscriptions-prod/logs/rails.production"
   jsonPayload.correlation_id="<correlation_id>"
   ```

   Source class: `Trials::SelfManaged::BaseService` (failure) and
   `CloudActivations::ActivateService` (activation errors like expired trial,
   feature flag disabled, incompatible GitLab version).

3. Verify CustomersDot is healthy (check `#f_customersdot` for recent incidents).

4. Check if the `cloud_activation_key` service or any upstream dependency is degraded.

**Resolution:** No alert fires for this SLI. Treat the incident as resolved when
the `sm_trial_activation` error ratio returns to baseline.

**Possible resolutions:** No past incidents documented yet. Add links here after
the first real firing.

---

### Trial creation stopped

**SLI:** `growth_trial_creation` (s3, non-paging; experimental)
**Signal:** traffic cessation: `flow="trial_creation"` attempts drop to zero.

**What it means:** The trial creation pipeline appears to have stopped processing
trials entirely. Expected baseline in gprd is ~3/min.
This suggests a complete outage of trial provisioning.

**Investigation steps:**

1. Open the dashboard panel:
   [Growth – Trials Health → Attempts by flow](https://dashboards.gitlab.net/d/customersdot-growth-trials-health?var-environment=gprd)
   (`trial_creation` series)

2. Verify CustomersDot is up and responding — check the CustomersDot service
   health dashboard and `#f_customersdot`.

3. Check GCP Logs Explorer for any CustomersDot application errors:

   ```
   resource.type="gce_instance"
   logName="projects/gitlab-subscriptions-prod/logs/rails.production"
   jsonPayload.type="customersdot"
   jsonPayload.severity="ERROR"
   ```

   Project: `gitlab-subscriptions-prod`

4. Confirm the counter is still being scraped: query
   `gitlab_sli_customers_dot_growth_trials_total{flow="trial_creation"}` in the
   `Mimir - Fulfillment Platform` datasource. If the series is absent, the
   metrics pipeline may be broken rather than the trial service itself.
   Contact `#g_observability`.

5. If CustomersDot is healthy and metrics are flowing, check GitLab.com Rails
   for errors at the trial registration endpoint (`/trials`).

**Resolution:** No alert fires for this SLI while it is experimental. Treat the
incident as resolved when `trial_creation` attempts return to baseline (~3/min).

**Possible resolutions:** No past incidents documented yet. Add links here after
the first real firing.

---

### Workato lead handoff errors

**SLI:** `customers_dot_sidekiq_jobs`, `endpoint_id="Workato::CreateLeadJob"`. There is
no Workato-specific alert; the `CustomersdotServiceCustomersDotSidekiqJobs*`
alerts aggregate all CustomersDot Sidekiq jobs.

**What it means:** The `Workato::CreateLeadJob` Sidekiq worker is failing to hand
off trial leads to Workato. This does **not** block trial creation for
the end user but affects CRM / marketing data quality.

**Investigation steps:**

1. Open the dashboard panel:
   [Growth – Trials Health → Workato::CreateLeadJob error ratio](https://dashboards.gitlab.net/d/customersdot-growth-trials-health?var-environment=gprd)

2. Check GCP Logs Explorer for failed Workato jobs in CustomersDot's Sidekiq
   log. Open the
   [`Workato::CreateLeadJob` failures](https://console.cloud.google.com/logs/query;query=resource.type%3D%22gce_instance%22%0AlogName%3D%22projects%2Fgitlab-subscriptions-prod%2Flogs%2Fsidekiq.production%22%0A%22Workato%3A%3ACreateLeadJob%22%0AjsonPayload.job_status%3D%22fail%22?project=gitlab-subscriptions-prod)
   (the same query as the error panels' data link):

   ```
   resource.type="gce_instance"
   logName="projects/gitlab-subscriptions-prod/logs/sidekiq.production"
   "Workato::CreateLeadJob"
   jsonPayload.job_status="fail"
   ```

   ActiveJob logs the wrapper class as `class` and the job as `wrapped`, so
   match the job name as text rather than filtering on `jsonPayload.class`.

   The structured job logger sets `job_status` to `start`, `done` or `fail`;
   failed runs also carry `error`, `error_message` and `error_backtrace`.

   Project: `gitlab-subscriptions-prod`

3. Check if Workato's API endpoint is responding — ask in `#g_growth` for a
   Workato status check.

4. Sidekiq dead queue: check whether `Workato::CreateLeadJob` jobs are piling
   up in the dead queue in `#f_customersdot` or the CustomersDot Sidekiq dashboard.

**Resolution:** Resolved when the `Workato::CreateLeadJob` error ratio returns
to baseline.

**Possible resolutions:** No past incidents documented yet. Add links here after
the first real firing.

---

## Escalation

| Scenario | Action |
| --- | --- |
| Trial creation stopped, business hours | Triage immediately; post in `#g_growth_trials_alerts` and `#g_growth` |
| s3 alert, business hours | Triage within 30 min; post update in `#g_growth_trials_alerts` |
| s3 alert, outside business hours | Non-paging: triage next business morning unless the error ratio is still climbing |
| Workato lead handoff errors | Investigate within the business day; no page required |
| CustomersDot incident | Coordinate in `#f_customersdot` |
| Metrics pipeline broken | Contact `#g_observability` |

## Saved investigation queries

### GCP Logs Explorer

**All CustomersDot errors (last 30 min):**

```
resource.type="gce_instance"
logName="projects/gitlab-subscriptions-prod/logs/rails.production"
jsonPayload.type="customersdot"
jsonPayload.severity="ERROR"
```

Project: `gitlab-subscriptions-prod`

**SM activation — successful activations only:**

```
resource.type="gce_instance"
logName="projects/gitlab-subscriptions-prod/logs/rails.production"
jsonPayload.message="Instance successfully cloud activated"
jsonPayload.source_class_name="Trial"
```

Source: `CloudActivations::ActivateService#activate_instance` (Gitlab::Logger)
`source_class_name="Trial"` scopes to trial activations (vs subscription activations).

**SM activation — trial creation failures:**

```
resource.type="gce_instance"
logName="projects/gitlab-subscriptions-prod/logs/rails.production"
jsonPayload.message="Trial creation failed"
```

Source: `Trials::SelfManaged::BaseService#execute` (Gitlab::Logger)

**SM activation — all trial activation requests (request-level):**

```
resource.type="gce_instance"
logName="projects/gitlab-subscriptions-prod/logs/rails.production"
jsonPayload.params.value=~"cloudActivationActivate"
jsonPayload.source_class_name="Trial"
```

Source: lograge request log. `source_class_name` is set via `SafeRequestStore`
by `CloudActivations::ActivateService#execute` — null means it's a subscription
activation, not a trial. Use `jsonPayload.correlation_id` to find companion
service log lines for a specific request.

**SM activation — trial request latency (slow activations):**

```
resource.type="gce_instance"
logName="projects/gitlab-subscriptions-prod/logs/rails.production"
jsonPayload.params.value=~"cloudActivationActivate"
jsonPayload.source_class_name="Trial"
jsonPayload.duration_s > 5
```

`jsonPayload.duration_s` is the lograge request duration. There is no latency
SLI for SM trial activation; use this query to spot-check slow requests. Prior to
[customers-gitlab-com!15060](https://gitlab.com/gitlab-org/customers-gitlab-com/-/merge_requests/15060),
`source_class_name` was absent and trial/subscription latencies could not be
separated from this log.

**Trace a specific activation by correlation_id:**

```
resource.type="gce_instance"
logName="projects/gitlab-subscriptions-prod/logs/rails.production"
jsonPayload.correlation_id="<paste correlation_id here>"
```

**Note on "Trial cloud activation creation successful":** This message comes from
`Trials::SelfManaged::CreateUltimateTrialService#after_trial_creation_actions` and
fires only when the `CloudActivation` database record is persisted — it's a sub-step,
not the instance activation itself. If absent from logs, check whether
`trial.create_cloud_activation` is returning a non-persisted record.

**Trial creation server errors:**

```
resource.type="gce_instance"
logName="projects/gitlab-subscriptions-prod/logs/rails.production"
jsonPayload.controller="Trials::GitlabCom::UltimatesController"
jsonPayload.status>=500
```

Project: `gitlab-subscriptions-prod`

**Workato::CreateLeadJob failures (Sidekiq):**

```
resource.type="gce_instance"
logName="projects/gitlab-subscriptions-prod/logs/sidekiq.production"
"Workato::CreateLeadJob"
jsonPayload.job_status="fail"
```

Project: `gitlab-subscriptions-prod`

---

## Definitions

- [SLI definitions (`customersdot` service)](https://gitlab.com/gitlab-com/runbooks/-/blob/master/metrics-catalog/services/customersdot.jsonnet)
- [Generated customersdot rules](https://gitlab.com/gitlab-com/runbooks/-/tree/master/mimir-rules/fulfillment-platform/customersdot)
- [Edit this runbook](https://gitlab.com/gitlab-com/runbooks/-/edit/master/docs/growth/growth-trials-health.md)
- [Alert playbook template](../template-alert-playbook.md)

## Related Links

- [Growth – Trials Health dashboard](https://dashboards.gitlab.net/d/customersdot-growth-trials-health)
- [Growth Error Budget](https://dashboards.gitlab.net/d/stage-groups-growth)
- [CustomersDot Overview](https://dashboards.gitlab.net/d/customersdot-main)
- [Growth team handbook](https://handbook.gitlab.com/handbook/marketing/growth/)
- [gitlab-org/growth/team-tasks#958](https://gitlab.com/gitlab-org/growth/team-tasks/-/work_items/958) — parent observability issue
