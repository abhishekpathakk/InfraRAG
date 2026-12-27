# Is my endpoint being rate limited?

For a team that owns an endpoint or a feature and wants to know whether rate limiting is rejecting its traffic.
Everything here reads the [Rate limiting detail](https://dashboards.gitlab.net/d/rate-limiting-detail/rate-limiting-detail) dashboard and needs no PromQL.

For a single client or a single request, the dashboard is the wrong tool.
Go to [LabKit cohort flags](labkit-cohort-flags.md#find-the-source-of-a-429) for the log lines instead.

## Start from what you have

| You have | Where to look |
| --- | --- |
| A request path | The `Request path` variable, then **429s by request path** |
| A feature, or an `ApplicationRateLimiter` key | The `Limiter` variable, then **Selected limiter: checks by action** |
| An `endpoint_id` | The **Is my endpoint rate limited?** row, starting with **Share of blocks with no endpoint** |
| A 429 response in hand | Its `RateLimit-Name` header names the throttle, then the log lines |

Both variables list only series that have actually blocked.
A limiter or path that has never rejected anything does not appear, which is itself an answer.

## By request path

**429s by request path** counts 429s from Workhorse rather than from the limiter, so it counts every rejection whatever produced it, including Cloudflare and HAProxy.

`route` is Workhorse's own route table, which is much coarser than an endpoint.
`^/api/` is the catch-all for every API path with no Workhorse route of its own, and it carries roughly half of all 429s:

```plaintext
sum(rate(gitlab_workhorse_http_requests_total{env="gprd", code="429", route="^/api/"}[1h]))
/
sum(rate(gitlab_workhorse_http_requests_total{env="gprd", code="429"}[1h]))
```

So a REST endpoint is usually invisible inside that one series.
Use the panel to find the path worth looking at, not to prove a particular endpoint is being limited.

Web requests carry no `route` label at all and arrive as a single unlabelled series, shown as `web (no route label)`.

**Selected path: 429 share of its own traffic** divides the same recording rule by itself without the `code` filter.
The share is what a caller experiences; the raw count tells you how big the path is.

## By feature

Every `ApplicationRateLimiter` key becomes its own limiter named `applimiter_<key>`, so picking your feature's key answers the question for that feature directly.

**Selected limiter: checks by action** gives the allow and block rate.
It reads `checks_total`, which increments once per `check` call, so it is a request rate and the block fraction is meaningful.
Do not build that fraction from `rule_evaluations_total`: that one increments once per rule evaluated, so a request matching several rules is counted several times.

Rule names inside a limiter are written per limit rather than derived from the key, so they will not match the limiter name.
The one exception is `<key>_bypass`, a synthetic rule that terminates evaluation for bypass-header traffic without touching Redis.

## Which rule blocked

**Selected limiter: blocks by rule** breaks the selected limiter down by the rule that decided `block`.
The limiter panel says a caller was rejected; this one says what rejected them.

The same per-rule counting applies, so a request matching several rules appears in several series.

## By endpoint

**Top blocked endpoints**, **Share of blocks with no endpoint** and **Blocks by rule** read the `rate_limit_block_summary` log lines, not Prometheus.
The path and limiter panels below them still read Prometheus.
Each Puma worker counts its blocks per endpoint and rule, and writes one line per pair every 15 minutes.
Every panel sums `block_count`, so a number is blocked requests, not log lines.
The panels always read GitLab.com production logs, whatever the environment dropdown says.
Each panel links to all `rate_limit_block_summary` lines in Kibana.

Only blocks enforced by the LabKit Rack limiter are counted.
Blocks from Rack::Attack, Cloudflare, HAProxy or `ApplicationRateLimiter` are not in these panels.
While any of the six cohort flags is off, Rack::Attack also evaluates every throttle.
So an empty panel does not mean the endpoint is not rate limited.
See [LabKit cohort flags](labkit-cohort-flags.md#when-every-cohort-enforces).
The lines are written only while the `rate_limiter_endpoint_block_summary` feature flag is on.
At a percentage rollout, the panels count only that share of blocks.

Read the panels in this order:

1. **Share of blocks with no endpoint** shows how much of the total the ranking cannot see.
1. **Top blocked endpoints** ranks the top 25 endpoints by blocks, with up to 5 rules each.
1. **Blocks by rule** shows blocks per bucket for the 10 rules that blocked most. A bucket is at least 15 minutes, and wider on long time ranges.

**Blocks by rule** counts each blocked request once, against the rule that blocked it.
That differs from **Selected limiter: blocks by rule**, which counts per rule evaluation.

### What `other` and `unknown` mean

`other` holds blocks past the per-worker cap.
A worker keeps a named slot for only the first 5 endpoint and rule pairs it sees in a 15 minute flush.
Every later pair goes to `other`, and its rule name is dropped too.
So **Blocks by rule** can also show a rule called `other`.

`unknown` means no endpoint could be found for the blocked request.
The block runs before Rails routing, so the limiter looks the route up itself, without a database query.
A path that only a database lookup can place, such as a project, group or user path, stays `unknown`.
Paths with no route, redirects and other mounted apps also stay `unknown`.
So do API `OPTIONS` requests and API paths that only match the catch-all route.
If the lookup itself raises, the block is counted as `unknown` and the error is reported once per process.

**Top blocked endpoints** leaves both out, because they name no endpoint.
While `other` is high, the ranking under-counts.
It misses most the endpoints that start blocking late in a flush.
[gitlab#639792](https://gitlab.com/gitlab-org/gitlab/-/issues/639792) tracks this.

## Who was blocked

A client's `Rate_Limit_Block` line is written at one request past the limit, then at 2x, 4x, 8x the limit, and so on.
So counting these lines ranks clients, it does not count blocks.

For one client, and how far over the limit they were, read the `Rate_Limit_Block` line.
[LabKit cohort flags](labkit-cohort-flags.md#find-the-source-of-a-429) has its fields and the rule that decides when it is written.

## What this cannot tell you

The LabKit metrics carry no path and no endpoint.
There is no way to go from a limiter or a rule to a request path in Grafana, in either direction.
The block summary panels map a rule to an `endpoint_id`, not to a path.

A blocked request never reaches the application.
The metrics middleware wraps the limiter, so those requests are still counted in the Rails SLIs, but under `endpoint_id="unknown"` and `feature_category="unknown"`.
A per-feature view built on the Rails SLIs cannot see them.
Use the block summary panels instead, or filter their Kibana lines on `json.feature_category`.

The block summary panels cover GitLab.com only, and there is no GitLab Dedicated view yet.
On Dedicated, a tenant with the cohort flags off still enforces with Rack::Attack, so a summary there would miss those blocks.

## Asking for a limit change

If the panels show your endpoint is unduly rate limited, follow [Modifying a rate limit](README.md#modifying-a-rate-limit) in the rate limiting README.
For one customer, see the [Rate Limit bypass policy](https://handbook.gitlab.com/handbook/engineering/infrastructure-platforms/rate-limiting/bypass-policy/) instead.
Attach the panels and the Kibana link as your evidence.
