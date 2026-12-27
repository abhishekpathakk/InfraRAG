## Large CI pending builds

Alert Name: CICDTooManyPendingJobsPerNamespace or CICDTooManyRunningJobsPerNamespaceOnSharedRunnersGitLabOrg

The most comment problem is that we get a report that we have a large number of CI pending builds.

1. Check `CI dashboard` and verify that we have a large number of CI builds,
2. Verify graphs and potential outcomes out of the graphs as described in [CI graphs](../ci_graphs.md),
3. Verify the number of errors (the high number of errors),
4. Verify that the manager pods are creating machines,
5. Verify that docker machine valid operation,

## 1. Check `CI dashboard` and verify that we have a large number of CI builds

Look at the graph with number of CI builds:
![](../img/jobs_graph.png)

## 2. Verify graphs and potential outcomes out of the graphs as described in [CI graphs](../ci_graphs.md)

To understand what can be wrong, you need to find a cause.

1. Check runner auto-scaling: [CI auto-scaling graphs](../ci_graphs.md#runners-manager-rate-of-machine-creation-machines-operations-rates),
   and look for the `Idle` number,
2. Verify jobs queues: [CI auto-scaling graphs](../ci_graphs.md#jobs-queue).
   If you see a single namespace with a lot of builds, verify what projects are in that namespace and whether this is the abuser.
3. Verify long polling behavior (we are not yet aware of potential problems as of now),
4. Verify workhorse queueing: [Workhorse queueing graphs](../ci_graphs.md#workhorse-queueing).
   If you see a large number of requests ending up in the queue it may indicate that CI API is degraded.
   Verify the performance of `builds/register` endpoint: <https://dashboards.gitlab.net/dashboard/db/grape-endpoints?var-action=Grape%23POST%20%2Fbuilds%2Fregister&var-database=Production>,
5. Verify runners uptime. If you see that runners uptime is varying it does indicate that most likely Runners Manager does die, because of the crash. It will be shown as pod restarts (`kubectl get pods -n gitlab-runner`) and in the previous container's logs (`kubectl logs --previous`).

## 3. Verify the number of errors (the high number of errors)

Generally, it is not a big problem, but it generates a lot of noise in logs. It is safe to run that runbook.

You should also be aware that you should then cross-check state between digital ocean and runners manager as described in
that issue: <https://gitlab.com/gitlab-com/gl-infra/production-engineering/-/issues/921> (this should be moved to script and runbook).

## 5. Verify that the manager pods are creating machines

The Linux managers are pods on the `runner-managers-<env>-1` clusters, see
[access and logs](../linux/kubernetes-runner-managers.md#access-and-logs).
Pick a deployment of the affected shard and follow its logs:

```bash
glsh kube use-cluster runner-managers-gprd-1
kubectl logs -n gitlab-runner deploy/gitlab-runner-l-s-amd64-1 --since=10m -f | grep "Machine created"
```

You should see a constant stream of machines being created:

```
{"fields.time":43913563388,"level":"info","msg":"Machine created","name":"runner-j2nyww-sk-s-l-s-amd64-1759673243-5f16ceff","retries":0,"time":"2026-10-05T13:16:36Z"}
```

If you don't see it, look at the create operations:

```bash
kubectl logs -n gitlab-runner deploy/gitlab-runner-l-s-amd64-1 --since=10m | grep 'operation=create\|"operation":"create"'
```

If it fails to create you will see a message here. The same logs are in
Kibana (`pubsub-runner-inf-gprd-*`, filter on `json.shard`), and
`gitlab_runner_autoscaling_machine_creation_duration_seconds` /
`gitlab_runner_autoscaling_machine_states{state="creating"}` on the
[autoscaling dashboards](https://dashboards.gitlab.net/dashboards/f/ci-runners/)
show it per shard.

## 6. Verify that docker machine valid operation

You should try to create a machine manually from inside a manager pod, with
the `MachineOptions` of that pod's `config.toml`; see
[testing ephemeral VM creation](../linux/debugging.md#part-1-testing-ephemeral-vm-creation).

This method should succeed. If it does not. You have to verify it.

Once it is created you can log in to this created machine:

```bash
docker-machine ssh test-machine
```

And try to run some docker containers, to verify that networking, DNS does work properly.

```bash
$ docker run -it docker:git /bin/sh
# git clone https://gitlab.com/gitlab-org/gitlab.git
```

Afterward tear down the machine:

```bash
docker-machine rm test-machine
```

If it fails at any of the commands it can mean any of that:

1. there's a problem with docker-machine creating machine,
2. there's a problem with docker-engine on machine,
3. there's a problem with connectivity from docker-machine.

You may need to:

1. verify if it's a problem of `docker version`,
1. verify if it's a problem of the `runners-cos-*` image,
2. verify if it's a problem of networking out of the container: DNS?
