# Service Definition Reference

A service definition describes one service in the Metrics-Catalog: what it is, which
SLIs measure it, and how it is alerted on, saturated and attributed. Definitions live in
[`metrics-catalog/services/*.jsonnet`](../../metrics-catalog/services) and are the input for
the generated recording rules, alerts and dashboards.

This page is a field reference. For a minimal definition to copy from, see
[`example-service-eks.jsonnet`](../../metrics-catalog/services/example-service-eks.jsonnet).

## How a definition is built

1. A service file calls `metricsCatalog.serviceDefinition({...})`, often passing an
   archetype from [`libsonnet/service-archetypes`](../../libsonnet/service-archetypes)
   (for example `k8sArchetype` or `registryArchetype`) that pre-fills a group of fields.
1. `applyServiceDefaults` merges in `serviceDefaults` and `provisioningDefaults`, and pushes
   service-level settings (`team`, `regional`, `monitoringThresholds`, ...) down to each SLI.
1. `validate` runs the validators. A failure is reported as `VALIDATION FAILURE`.

[`libsonnet/servicemetrics/service_definition.libsonnet`](../../libsonnet/servicemetrics/service_definition.libsonnet)
is the source of truth. If this page and the code disagree, the code wins: `serviceDefaults`
holds the defaults and the validators hold the allowed values. Please fix this page when you notice a difference.

All fields in the `serviceDefaults` object are optional. Only `type`, `tier` and
`serviceLevelIndicators` are required.

In the tables below, "Purpose not documented yet" means no source explains why the field exists.
The description then only says what the code does with it.

## Identity and required fields

| Field | Type and allowed values | Default | Required | What it is and why | Where to find the value |
| ----- | ----------------------- | ------- | -------- | ------------------ | ----------------------- |
| `type` | string | none | required | The service's name. It becomes the `type` label on all generated series and the key of the service in the catalog. | Pick the name used for the service's `type` label in existing metrics. It should match the service catalog entry. |
| `tier` | string. Existing services use `sv`, `db`, `inf`, `lb`, `stor` and `runners`. | none | required | The `tier` label on all generated series. | Look at similar services in `metrics-catalog/services/`. |
| `serviceLevelIndicators` | object, keyed by SLI name | none | required | The SLIs (components) that measure the service: apdex, error rate and request rate. Each entry is wrapped and given the service-level settings that are pushed down. | [`service_level_indicator_definition.libsonnet`](../../libsonnet/servicemetrics/service_level_indicator_definition.libsonnet) and the [Service-Level Monitoring](service-level-monitoring.md) notes. The SLI definition itself is not documented here. |
| `provisioning` | object `{ vms, kubernetes, runway }` of booleans | `{ vms: true, kubernetes: false, runway: false }` | optional | How the service is deployed. `kubernetes: true` also initialises `kubeConfig.labelSelectors` from `type` and `tier`, unless you supply your own. Kubernetes-provisioned services get kube-state-metrics recording rules. | Archetypes such as `runway-k8s-archetype` set this for you. |
| `shards` | array of strings | none | optional | Purpose not documented yet. The validator only checks that it is an array of strings, and `tamland.jsonnet` reads it without using it. | The shard names of the service. `sidekiq.jsonnet` takes them from its shard helper. |

## Ownership and alerting

| Field | Type and allowed values | Default | Required | What it is and why | Where to find the value |
| ----- | ----------------------- | ------- | -------- | ------------------ | ----------------------- |
| `team` | `null`, or the name of a team in the service catalog | `null` | optional | The default team that alerts for this service are routed to. It is inherited by each SLI, which can override it. | `name` of a team in [`services/teams.yml`](../../services/teams.yml). The validator reads it from `config.serviceCatalog.teams`. |
| `tags` | array of strings, stored as a set | `[]` | optional | Free-form labels. They are used by `findServicesWithTag` to select services, for example the `rails` tag selects the services that emit Rails metrics. | Look for the tags that existing services use, then grep for `findServicesWithTag` to see which ones are consumed. |
| `kubeConfig.alertTeam` | optional, a team name from the service catalog | none (`sre_reliability` is used for kube-cause alerts) | optional | The team that the generated kube-cause alerts for the service are routed to. `mimir-rules-jsonnet/kube-cause-alerts.jsonnet` falls back to `sre_reliability` when it is not set. | `name` of a team in [`services/teams.yml`](../../services/teams.yml). |
| `defaultToolingLinks` | array | `[]` | optional | Fallback tooling links for SLIs that do not define `toolingLinks` themselves. It is pushed down to each SLI. | The tooling link helpers in `libsonnet/toolinglinks`. |
| `useConfidenceLevelForSLIAlerts` | `null`, or a confidence level string such as `'98%'` | `null` | optional | Alerts on a confidence interval of the SLI instead of the raw value, which behaves better at low request rates. `null` turns it off. It is pushed down to each SLI. | `api.jsonnet` uses `'98%'`. If the aggregation set has no matching confidence-interval metric, the alert falls back to the raw SLI and logs a warning. |
| `alertWindows` | array of long-window durations | `['1h', '6h']` (`multiburnExpression.defaultWindows`) | optional | The burn-rate windows used by the multi-window, multi-burn-rate SLO alerts of the service. | [`libsonnet/mwmbr/expression.libsonnet`](../../libsonnet/mwmbr/expression.libsonnet). |
| `monitoring` | object with `component`, `shard` and `node` | see [Monitoring Overrides](monitoring-overrides.md) | optional | Per-dimension alert configuration: `alertForDuration`, `minimumSamplesForMonitoring` and `trafficCessation` overrides per SLI, per-shard SLO `thresholds`, and enabling shard-level or node-level monitoring. It is a configuration interface used by consumers outside this repository, so changes are breaking. | [Monitoring Overrides](monitoring-overrides.md), which has the full schema. |

## Thresholds

| Field | Type and allowed values | Default | Required | What it is and why | Where to find the value |
| ----- | ----------------------- | ------- | -------- | ------------------ | ----------------------- |
| `contractualThresholds` | object. Keys read by the code: `apdexRatio`, `errorRatio` (numbers) and `alertTriggerDuration`. | none | optional | Thresholds used to calculate SLA metrics, for user-facing services only. Without it, the maturity criterion `SLA calculations driven from SLO metrics` is skipped automatically with the reason "Service is not user facing". | The agreed SLA of the service. See the example in [`metrics-catalog/README.md`](../../metrics-catalog/README.md). |
| `monitoringThresholds` | object. Keys read by the code: `apdexScore` and `errorRatio`. | none | optional | The SLO targets for the multi-window, multi-burn-rate alerts. It is copied down to every SLI, which can override it. | The SLO that the owning team has agreed. See the example in [`metrics-catalog/README.md`](../../metrics-catalog/README.md). |
| `skippedMaturityCriteria` | object: criterion name to reason string | `{}` | optional | Opts the service out of service maturity criteria that do not apply to it, with a recorded reason. | The criterion names are in [`libsonnet/service-maturity/levels.libsonnet`](../../libsonnet/service-maturity/levels.libsonnet). |

## Saturation and capacity

| Field | Type and allowed values | Default | Required | What it is and why | Where to find the value |
| ----- | ----------------------- | ------- | -------- | ------------------ | ----------------------- |
| `saturationMetrics` | array of strings | `[]` | optional | The names of the saturation points (components) that are monitored for this service. Only the shape is validated. Whether the names exist is checked in `saturation_rules.libsonnet`. | [`libsonnet/saturation-monitoring/README.md`](../../libsonnet/saturation-monitoring/README.md), and the file names in that directory. |
| `disableHpaSaturationPoint` | boolean | `false` | optional | Drops the service from the HPA desired-replicas saturation point. Use it when the HPA pins `minReplicas == maxReplicas`: the ratio is then a constant 1.00 and carries no signal. | Check the service's HPA. |
| `disableOpenFdsSaturationPoint` | boolean | `false` | optional | Drops the service from the `open_fds` saturation point. Use it when its file-descriptor metrics arrive without a `type` label: the selector then never matches and the alert cannot fire. | Check whether the service's `process_open_fds` series carry `type`. |
| `capacityPlanning` | object. Optional keys: `strategy` (`exclude`, `quantile95_1h`, `quantile95_1w`, `quantile99_1h`, `quantile99_1w`), `forecast_days`, `historical_days`, `changepoints_count` (numbers >= 0), `saturation_dimensions` (array of `{ selector: string, label?: string }`) and `saturation_dimensions_keep_aggregate` (boolean). | `{}` | optional | Settings consumed by [Tamland](https://gitlab.com/gitlab-com/gl-infra/tamland), the capacity planning tool, for the saturation of this service. | [`libsonnet/capacity-planning/validator.libsonnet`](../../libsonnet/capacity-planning/validator.libsonnet), and the Tamland section of [`libsonnet/saturation-monitoring/README.md`](../../libsonnet/saturation-monitoring/README.md). |
| `disableOpsRatePrediction` | boolean | `false` | optional | Records `gitlab_service:mapping:disable_ops_rate_prediction` for the service, which turns off ops-rate prediction and anomaly detection. Use it for services whose ops rate is not normally distributed. | Check the ops-rate panel of the service dashboard. |

## Platform

| Field | Type and allowed values | Default | Required | What it is and why | Where to find the value |
| ----- | ----------------------- | ------- | -------- | ------------------ | ----------------------- |
| `kubeConfig` | object. `labelSelectors` (a `kubeLabelSelectors(...)` value) and `alertTeam`. | `{}` | optional | Describes how the Kubernetes resources of the service are selected, by label, for kube-state-metrics rules and dashboards. | [`libsonnet/servicemetrics/kube_label_selectors.libsonnet`](../../libsonnet/servicemetrics/kube_label_selectors.libsonnet). |
| `kubeResources` | object, keyed by resource name, with `kind` and `containers` | `{}` | optional | The Kubernetes workloads of the service. The Kubernetes dashboards draw one set of panels per entry, and the auxiliary dashboards are added when it is not empty. | Look at the Deployments of the service. `runway-k8s-archetype` is an example. |
| `regional` | boolean | `false` | optional | Marks a service that is spread over multiple regions and should be monitored as such. It is pushed down to each SLI, and enables the regional aggregation in the component mapping. | Whether the service runs in more than one region. |
| `serviceIsStageless` | boolean | `false` | optional | Set to true for services that do not have a `stage` label. Their SLI recording rules are given `stage: main`, and the dashboards omit the stage selector. | Check whether the service's metrics carry `stage`. |
| `nodeLevelMonitoring` | boolean | `false` | optional | Purpose not documented yet. Only `registry-archetype` sets it, to `false`. The code reads node-level alerting from `monitoring.node.enabled`, not from this field. | Use [`monitoring.node`](monitoring-overrides.md) instead. |
| `autogenerateRecordingRules` | boolean | `true` | optional | When false, the service is excluded from the SLO, service mapping and component mapping recording rules generated in `service-slos.libsonnet`. | Not usually needed. |
| `dangerouslyThanosEvaluated` | boolean | `false` | optional | Marks a service that is evaluated in Thanos, so its rules aggregate globally. Only intended for Thanos self-monitoring and for the Runway archetype. | Archetypes set it. Do not set it on a regular service. |
| `tenants` | array of strings. Each must be in `config.mimirTenants`. | `config.defaultMimirTenants` (`['gitlab-gprd', 'gitlab-gstg']` for GitLab.com) | optional | The Mimir tenants in which the recording rules for the service are generated. | `mimirTenants` in the metrics config, [`metrics-catalog/gitlab-metrics-config.libsonnet`](../../metrics-catalog/gitlab-metrics-config.libsonnet). |
| `defaultTenant` | optional, a member of `config.mimirTenants` | the first entry of `tenants`, or `null` if there are none | optional | The tenant used for the dashboard datasource and for the saturation manifest. | One of the service's `tenants`. |
| `tenantEnvironmentTargets` | optional, an array of strings or a map from tenant to an array of strings | none | optional | The `env` label values the generated rules apply to in each tenant. A list applies to every tenant. A map is for services whose clusters carry a different `env` label per tenant. | Check the `env` label of the service's metrics in each tenant. See `separate-mimir-recording-files.libsonnet`. |

## Cost

| Field | Type and allowed values | Default | Required | What it is and why | Where to find the value |
| ----- | ----------------------- | ------- | -------- | ------------------ | ----------------------- |
| `costAttribution` | `null`, or an object with a `model` of `direct`, `proportional`, `weighted` or `none` | `null` | optional | Declares how the service's cloud cost is split across feature categories. `null` means undeclared, which the warehouse reports as unattributed. `{ model: 'none' }` records the decision that the service has no model. | [Cost Attribution](cost-attribution.md), which has the schema and the rules for each model. |

## Out of scope and keeping this page current

These are not covered yet:

* A JSON Schema for the static shape of a service definition. The service catalog already has
  one ([`services/service-catalog-schema.json`](../../services/service-catalog-schema.json)),
  but service definitions have computed defaults and validators that depend on other
  configuration (`team`, `tenants`, shard overrides, `capacityPlanning`), so a schema would
  duplicate the validators. It could cover just the static shape later.
* A reference for the SLI-level definition, in
  [`service_level_indicator_definition.libsonnet`](../../libsonnet/servicemetrics/service_level_indicator_definition.libsonnet).
* Validation of nested definitions in general, which is tracked separately in
  [issue 161](https://gitlab.com/gitlab-com/runbooks/-/work_items/161).

When you change `serviceDefaults` or the validators in `service_definition.libsonnet`, update this
page too. `make validate-service-definition-docs` checks that every key in `serviceDefaults` is
mentioned here in backticks. It does not check the allowed values, so review those by hand.
