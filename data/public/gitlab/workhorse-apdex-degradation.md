# Workhorse Apdex Degradation

A decrease in the [workhorse SLI apdex](https://dashboards.gitlab.net/goto/1RE_jxYNg?orgId=1) can indicate increased Rails page load times.

## Troubleshooting

- Check if the decrease is caused by a specific route by [querying request duration per route](https://dashboards.gitlab.net/goto/_GUJqxLHR?orgId=1).
- Can the decrease in apdex be be linked with a deployment?
- Can the decrease in apdex be correlated with a [feature flag change](https://gitlab.com/gitlab-com/gl-infra/feature-flag-log/-/issues/?sort=created_date&state=closed&label_name%5B%5D=host%3A%3Agitlab.com&first_page_size=50)?
- Checking stage group dashboards for a correlation can narrow down a responsible stage.

## Suspicious Traffic

- Checking the distribution of `json.remote_ip` in long running requests ([Kibana](https://log.gprd.gitlab.net/app/r/s/n9Sfy)) can reveal malicious traffic as the cause of a degraded apdex. Offending IP addresses can then be blocked.

## Git 502s / Workhorse SLO violations: Puma OOMKill and kube-dns comorbidity

Regionally-concentrated git `workhorse` / `loadbalancer` 5xx (dominated by **HTTP 502** on the smart-HTTP routes `info/refs` and `git-upload-pack`) can be driven by **two mechanisms that look almost identical on the SLI dashboards** and can co-occur. Both present as: 502s **broadly distributed** across pods/nodes (no single-pod hotspot), **no CPU saturation**, broadly flat p90 latency, and a Workhorse 502 "emitter" that is hard to pin because the failure originates *below* the app layer.

Precedents: INC-12363 (2026-07-24, git workhorse 502s in `us-east1-b`) and INC-12117 (2026-07-17..20, zone-scoped kube-dns query drops).

### Mechanism A — Puma (webservice) OOMKill

The `webservice` (Puma) container in `gitlab-webservice-git` hits its memory limit and is **OOMKilled (exit 137)**. The colocated `gitlab-workhorse` container's backend connection to Puma drops mid-request, so nginx-ingress sees `connection reset by peer` / `upstream prematurely closed connection` and synthesizes a **502**. Workhorse passes it through, the HAProxy `https_git` backend reflects it, and the git `workhorse` and `loadbalancer` SLIs fire.

Confirm:

```sh
# webservice-git pods with restarts (check the NODE column for the affected zone)
kubectl -n gitlab get pods -l app=webservice,type=git -o wide | awk 'NR==1 || $4>0'

# was the webservice container OOMKilled?
kubectl -n gitlab get pod <pod> -o jsonpath='{range .status.containerStatuses[?(@.name=="webservice")]}{.lastState.terminated.reason}{" exit="}{.lastState.terminated.exitCode}{" at="}{.lastState.terminated.finishedAt}{"\n"}{end}'

# memory vs limit (look for pods pinned at the container limit fleet-wide)
kubectl -n gitlab top pod -l app=webservice,type=git --containers | grep -E 'NAME|webservice'
```

Signature: `webservice` container `reason=OOMKilled exitCode=137`, memory pinned at the container limit fleet-wide, and restart `finishedAt` timestamps that align with the 502 re-burst windows. Stopgap is to raise git-webservice memory (limits/requests in the k8s-workloads `gprd.yaml.gotmpl`); the durable fix is for the owning application team to heap-profile / bisect the correlated release that stepped memory usage up.

### Mechanism B — kube-dns query drops

These GKE clusters run **kube-dns with NodeLocal DNSCache disabled**, so every pod lookup goes to the cluster's central kube-dns service VIP (the `nameserver` in the pod's `/etc/resolv.conf`) with no per-node cache. GitLab chart pods set `ndots:2` (`global.dnsConfig` in k8s-workloads `releases/gitlab/values/gprd.yaml.gotmpl`), so multi-dot backend FQDNs — `gitaly-NN-stor-gprd.c.gitlab-gitaly-gprd-XXXX.internal`, redis `*.c.gitlab-production.internal`, object storage, etc. — resolve directly instead of walking the search list. That keeps query volume down, but kube-dns is still a shared dependency: a single **bad or overloaded kube-dns pod dropping UDP query packets** makes clients stall on the resolver retry (glibc default `timeout:5`), producing request `duration_s` clustered at **multiples of 5s (5 / 10 / 15s)** plus intermittent name-resolution failures. On the git fetch path this surfaces as workhorse 502s that are indistinguishable from Mechanism A at the SLI level.

> [!note]
> **The kube-dns engine depends on the GKE version.** From GKE 1.36, kube-dns runs on a CoreDNS engine with no `dnsmasq` container (see `services/kube-dns/manifests/configmap.jsonnet` in [argocd/apps](https://gitlab.com/gitlab-com/gl-infra/argocd/apps)), and gprd clusters are being upgraded one at a time. Check which engine a cluster runs before relying on dnsmasq-specific metrics:
>
> ```sh
> kubectl -n kube-system get pods -l k8s-app=kube-dns -o jsonpath='{.items[0].spec.containers[*].name}'
> ```

> [!important]
> **Server-side kube-dns metrics stay clean in this failure mode.** A query dropped between the client pod and kube-dns (a cross-node / conntrack UDP drop) never reaches the server, so no server-side counter sees it, whichever engine is running. On dnsmasq-based (pre-1.36) clusters, `kubedns_dnsmasq_errors` counts only dnsmasq-to-upstream errors and the sidecar probe queries `127.0.0.1` inside each kube-dns pod, so neither helps. **Detection must be client-side, from inside an affected pod.**

Detect (count client-side timeouts from inside an affected pod — "how many times did a pod query kube-dns and time out?"):

```sh
POD=<gitlab-webservice-git-... in the affected zone>
kubectl -n gitlab exec "$POD" -c webservice -- bash -c '
  t=gitaly-01-stor-gprd.c.gitlab-gitaly-gprd-83fd.internal  # a real git fetch backend
  TIMEFORMAT=%0R
  for i in $(seq 1 100); do
    { time getent hosts "$t" >/dev/null 2>&1 || echo FAIL; } 2>&1
  done | sort -n | uniq -c'
```

The output is a histogram of whole seconds per lookup. Healthy pods put everything in the `0` bucket; counts in the `5` / `10` / `15` buckets, or any `FAIL`, mean kube-dns is dropping queries. `getent` goes through glibc, so it honours the pod's `resolv.conf` (`ndots`, search list, `timeout`, `attempts`) the same way the application does; `busybox nslookup` uses its own resolver and does not. `TIMEFORMAT=%0R` truncates to whole seconds so the 5s multiples bucket together, and it needs `bash` (dash/ash ignore `TIMEFORMAT`).

Root-cause depth — shows which names are driving kube-dns load (heavier, use sparingly, one debug/tcpdump session per node). The ephemeral container shares the pod's network namespace, so this works on either engine:

```sh
kubectl -n kube-system debug <kube-dns-pod> --image=nicolaka/netshoot -it -- \
  timeout 30 tcpdump -c 3000 -i any 'udp port 53' -l 2>/dev/null \
  | grep -oE 'A+\? \S+' | sort | uniq -c | sort -rn | head -30
```

With `ndots:2`, search-suffixed names (`<name>.gitlab.svc.cluster.local.`, `<name>.svc.cluster.local.`, `<name>.cluster.local.`, `<name>.c.<project>.internal.`) should be rare. If they dominate, look for a workload that doesn't inherit `global.dnsConfig` (and so still uses the Kubernetes default `ndots:5`) or a hostname with fewer than two dots.

Mitigation: identify and **delete the bad kube-dns pod**; if kube-dns is broadly saturated, scale it via the `kube-dns-autoscaler` ConfigMap (`coresPerReplica`, `nodesPerReplica`) in `kube-system`. Longer-term, evaluate enabling NodeLocal DNSCache, and fully qualify any hostnames that still walk the search list. If a zonal GCP DNS/networking degradation is suspected, open a Google Cloud support case (INC-12117 precedent: case 73401835).

> [!important]
> The kube-dns failure mode is **transient and pod-specific** — a bad pod gets rescheduled and the signal disappears. Run the client-side repro **during** an active 502 burst; a clean result taken hours later does not exonerate DNS for the incident window. Also cross-check the request `duration_s` distribution in Kibana for 5s-multiple clustering during the window.

### Which one is it?

Both can be true at once. Quick disambiguation during an active incident:

| Check | Points to OOM (A) | Points to DNS (B) |
| --- | --- | --- |
| `webservice` container OOMKilled / exit 137 | yes | no |
| git pod memory pinned at its limit | yes | no |
| in-pod `getent hosts` lookups stall at 5s multiples | no | yes |
| request `duration_s` at 5 / 10 / 15s buckets (Kibana) | no | yes |
| errors track a recent app/release memory step | yes | no |
| errors track a specific kube-dns pod / zone DNS | no | yes |
