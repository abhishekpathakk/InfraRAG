# GKE Cluster Access via Teleport

> [!warning] Always follow the change management process
>
> CI jobs on `ops.gitlab.net` apply cluster changes. To make changes in production, open a change request in [#production](https://gitlab.enterprise.slack.com/archives/C101F3796) using `/change declare`. See the [change management process](https://handbook.gitlab.com/handbook/engineering/infrastructure-platforms/change-management/) for details.

This guide connects `kubectl` to GitLab's GKE clusters through Teleport's `tsh` command-line tool.

Teleport is the recommended, secure way to reach GKE clusters. Credentials come from Okta, last at most 12 hours, and need an approved request unless the role is standing.

## Who has access

Okta group membership decides which Teleport roles a person holds (see [Role-based access](./getting_access.md#role-based-access)). Kubernetes roles currently go to these groups only:

| Team | Okta group | Standing role | Can request and approve access to |
| ---- | ---------- | ------------- | ----------------------- |
| SRE | `app.teleport.production.sre` | `kubernetes-admin` | `prod-kubernetes-admin`, `non-prod-kubernetes-admin` |
| Infrastructure Security engineers | `app.teleport.production.infrastructure_security_engineers` | `kubernetes-admin` | `prod-kubernetes-admin`, `non-prod-kubernetes-admin` |
| DBRE | `app.teleport.production.dbre` | `kubernetes-admin` | `prod-kubernetes-admin`, `non-prod-kubernetes-admin` |
| SRE managers | `app.teleport.production.sre_managers` | None | `prod-kubernetes-admin`, `non-prod-kubernetes-admin` |
| Infrastructure Security managers | `app.teleport.production.infrastructure_security_managers` | None | `prod-kubernetes-admin`, `non-prod-kubernetes-admin` |

The group-to-role mapping is in [`groups.tf`](https://ops.gitlab.net/gitlab-com/gl-infra/config-mgmt/-/blob/main/environments/teleport-production/groups.tf), and the Kubernetes roles are defined in [`roles_kubernetes.tf`](https://ops.gitlab.net/gitlab-com/gl-infra/config-mgmt/-/blob/main/environments/teleport-production/roles_kubernetes.tf) in config-mgmt.

Members of the first three groups can log in to any enrolled cluster without an access request. SRE and Infrastructure Security managers need an approved request first, and the requestable roles only reach some clusters (see [Enrolled clusters](#enrolled-clusters)).

No other group holds a Kubernetes role. To get one, request membership in one of these Okta groups with an [Access Request (AR) issue](https://gitlab.com/gitlab-com/team-member-epics/access-requests/-/issues/new?issuable_template=Individual_Bulk_Access_Request). The team member's manager approves the AR, and the group is added in Okta. For help with the AR, mention `@gitlab-com/gl-security/product-security/infrastructure-security` in it. For questions about how roles are assigned, ask in [#security_help](https://gitlab.enterprise.slack.com/archives/C094L6F5D2A) and ping `@infrasec-team` in Slack, or mention `@gitlab-com/gl-security/product-security/infrastructure-security` in GitLab.

## Enrolled clusters

Only the regional GKE clusters are enrolled. Zonal clusters aren't, so reach them through the paths in [Kubernetes on-call setup](../kube/k8s-oncall-setup.md).

| Cluster | `environment` label | Role to request |
| ------- | ------------------- | --------------- |
| `gprd-gitlab-gke` | `gprd` | `prod-kubernetes-admin` |
| `gstg-gitlab-gke` | `gstg` | `non-prod-kubernetes-admin` |
| `pre-gitlab-gke` | `pre` | `non-prod-kubernetes-admin` |
| `prdsub-customers-gke` | `prdsub` | None (standing `kubernetes-admin` only) |
| `stgsub-customers-gke` | `stgsub` | None (standing `kubernetes-admin` only) |

Each cluster's Teleport agent is configured under [`services/teleport-agent/env/`](https://gitlab.com/gitlab-com/gl-infra/argocd/apps/-/tree/main/services/teleport-agent/env) in argocd/apps. The `environment` values each role matches are set in [`locals.tf`](https://ops.gitlab.net/gitlab-com/gl-infra/config-mgmt/-/blob/main/environments/teleport-production/locals.tf) in config-mgmt.

The requestable roles match on the `environment` label: `prod-kubernetes-admin` covers `gprd`, and `non-prod-kubernetes-admin` covers `gstg` and `pre`. Neither matches `prdsub` or `stgsub`, so the CustomersDot clusters are reachable only with the standing `kubernetes-admin` role today.

## What the roles allow

All three Kubernetes roles grant the same access and differ only in which clusters they reach. Tested with the standing `kubernetes-admin` role:

| Command | Result |
| ------- | ------ |
| `kubectl get pods`, `get deploy`, `get statefulset` | Works in any namespace |
| `kubectl get namespaces` | Works |
| `kubectl logs` | Denied (see [Troubleshooting](#kubectl-logs-returns-a-notfound-error)) |
| `kubectl exec` | Untested |

For pod logs, use the [on-call setup](../kube/k8s-oncall-setup.md) path.

## Prerequisites

- Teleport access via Okta (see [getting access](./getting_access.md)).
- `tsh` is installed (see [installation instructions](./getting_access.md#install-tsh)).
- `kubectl` is installed ([macOS](https://kubernetes.io/docs/tasks/tools/install-kubectl-macos/), [Linux](https://kubernetes.io/docs/tasks/tools/install-kubectl-linux/)).
- Membership in one of the Okta groups listed in [Who has access](#who-has-access). Without one, open an [Access Request (AR) issue](https://gitlab.com/gitlab-com/team-member-epics/access-requests/-/issues/new?issuable_template=Individual_Bulk_Access_Request) first.

## Process

### Request access

This section covers requesting temporary access (up to 12 hours) to the `prod-kubernetes-admin` or `non-prod-kubernetes-admin` role.

> [!important]
>
> When requesting access, the **Reason** field must contain a permanent link to a GitLab issue (or similar) outlining **what** access is required and **why**.
>
> Approvers reject requests without one (see [Teleport Approver Workflow](./teleport_approval_workflow.md)).

1. Log in to Teleport:

   ```bash
   tsh login --proxy=production.teleport.gitlab.net
   ```

2. Request the role that covers the target cluster. These roles reach `gprd-gitlab-gke`, `gstg-gitlab-gke`, and `pre-gitlab-gke` only; the CustomersDot clusters need the standing role (see [Enrolled clusters](#enrolled-clusters)).

   ```bash
   # gprd-gitlab-gke
   tsh request create \
     --roles=prod-kubernetes-admin \
     --reason="<GitLab issue URL>"

   # gstg-gitlab-gke, pre-gitlab-gke
   tsh request create \
     --roles=non-prod-kubernetes-admin \
     --reason="<GitLab issue URL>"
   ```

3. An automated message appears in the [#teleport-requests](https://gitlab.enterprise.slack.com/archives/C06Q2JK3YPM) Slack channel. Tag an approver: an SRE, a DBRE, an Infrastructure Security engineer, or another SRE or Infrastructure Security manager. Engineering managers outside these groups don't hold a Kubernetes approver role, so [#eng-managers](https://gitlab.enterprise.slack.com/archives/CU4RJDQTY) can't help here.

4. Once approved, the Slack bot posts a notification in [#teleport-requests](https://gitlab.enterprise.slack.com/archives/C06Q2JK3YPM).

5. `tsh request create` prints a request ID and waits for approval. If it's still running, it picks up the approved role on its own. Otherwise, log in to `tsh` again with the request ID, which is also posted in [#teleport-requests](https://gitlab.enterprise.slack.com/archives/C06Q2JK3YPM):

   ```bash
   tsh login --request-id=<request-id>
   ```

6. Confirm the role is active. The output of `tsh status` should list `prod-kubernetes-admin` or `non-prod-kubernetes-admin` under its roles:

   ```bash
   tsh status
   ```

### Log in

1. Log in to Teleport (skip this if a session is already active):

   ```bash
   tsh login --proxy=production.teleport.gitlab.net
   ```

2. List the clusters the current roles can reach:

   ```bash
   tsh kube ls
   ```

   With the standing `kubernetes-admin` role, the output looks like this:

   ```plaintext
   Kube Cluster Name    Labels                                                Scope Selected
   -------------------- ----------------------------------------------------- ----- --------
   gprd-gitlab-gke      environment=gprd,service=kubernetes,type=kubernetes
   gstg-gitlab-gke      environment=gstg,service=kubernetes,type=kubernetes
   prdsub-customers-gke environment=prdsub,service=kubernetes,type=kubernetes
   pre-gitlab-gke       environment=pre,service=kubernetes,type=kubernetes
   stgsub-customers-gke environment=stgsub,service=kubernetes,type=kubernetes
   ```

3. Log in to a cluster. This adds a context for the cluster to the local kubeconfig and makes it the current context:

   ```bash
   tsh kube login gstg-gitlab-gke
   ```

   Afterwards, `tsh status` shows `Kubernetes: enabled` and `Kubernetes groups: system:masters`.

   > [!caution]
   >
   > Sessions carry `system:masters`. Check the current context with `kubectl config current-context` before acting, especially after logging in to `gprd-gitlab-gke`.

4. Run `kubectl` commands against the cluster, for example:

   ```plaintext
   $ kubectl get pods -n teleport-agent
   NAME               READY   STATUS    RESTARTS   AGE
   teleport-agent-0   1/1     Running   0          8d
   teleport-agent-1   1/1     Running   0          8d
   ```

   `kubectl logs` is denied with the current roles (see [What the roles allow](#what-the-roles-allow)).

## Next Steps

- Sessions expire after 12 hours. Run `tsh login` again to renew a standing role. Requested roles need a new request, using the same process.
- `tsh kube login` switches the current kubeconfig context. To switch away without logging out of Teleport, run `kubectl config use-context <previous>` (or `glsh kube use-cluster` as described in [Kubernetes on-call setup](../kube/k8s-oncall-setup.md) for a VPN or SOCKS5 context). `tsh logout` ends the Teleport session.
- Tools that read the local kubeconfig, such as [k9s](https://k9scli.io/), use the Teleport context too. Log views are denied. These tools act with `system:masters` as well, so check `kubectl config current-context` before using them, especially after logging in to `gprd-gitlab-gke`.
- [Learn about tsh's features](https://goteleport.com/docs/connect-your-client/teleport-clients/tsh) in Teleport's docs.

## Support

- For help with Teleport or the approval process, ask in [#security_help](https://gitlab.enterprise.slack.com/archives/C094L6F5D2A) and ping `@infrasec-team` in Slack, or mention `@gitlab-com/gl-security/product-security/infrastructure-security` in GitLab.
- To report a Teleport bug, [open an issue](https://gitlab.com/gitlab-com/gl-security/product-security/product-security-engagements/product-security-requests/-/issues/new?description_template=infrasec-teleport) with Infrastructure Security.

## Troubleshooting

### `tsh kube ls` shows no clusters

The current roles don't match any enrolled cluster. Run `tsh status` and check the role list:

- Without `kubernetes-admin`, `prod-kubernetes-admin`, or `non-prod-kubernetes-admin`, [request access](#request-access) first.
- If a role was approved but isn't listed, log in again with `tsh login --request-id=<request-id>`.

Zonal clusters never appear here because they aren't enrolled.

### `kubectl logs` returns a NotFound error

`kubectl logs` fails with:

```plaintext
error: error from server (NotFound): Your user's Teleport role does not allow Kubernetes access. Please ask cluster administrator to ensure your role has appropriate kubernetes_groups and kubernetes_users set. in namespace "teleport-agent"
```

The current Kubernetes roles don't grant access to pod logs. This has been tested with the standing `kubernetes-admin` role on `gstg-gitlab-gke` and `gprd-gitlab-gke`. Read logs through the [on-call setup](../kube/k8s-oncall-setup.md) path instead. To ask for log access through Teleport, raise it in [#security_help](https://gitlab.enterprise.slack.com/archives/C094L6F5D2A) (ping `@infrasec-team`) or [open an issue](https://gitlab.com/gitlab-com/gl-security/product-security/product-security-engagements/product-security-requests/-/issues/new?description_template=infrasec-teleport) with Infrastructure Security and mention `@gitlab-com/gl-security/product-security/infrastructure-security` in it.

### `tsh request create` timed out

`tsh request create` waits for approval and returns once the request is approved, denied, or expires.

If it times out before a decision, check the [#teleport-requests](https://gitlab.enterprise.slack.com/archives/C06Q2JK3YPM) Slack channel or the [Teleport Web UI](https://production.teleport.gitlab.net/web/requests) for the request ID. An approved request doesn't need to be made again.

### `failed to add one or more keys to the agent`

See [getting_access.md: Troubleshooting](./getting_access.md#error-failed-to-add-one-or-more-keys-to-the-agent).

### Verbose output

```bash
tsh --debug kube login <cluster>
```
