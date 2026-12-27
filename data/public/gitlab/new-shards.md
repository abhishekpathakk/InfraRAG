# Provisioning a new shard

This page covers the GCP side of a new Linux shard: quota, projects, networks.
The manager side (runner token, argocd/apps shard directory, first job,
capacity) is in
[kubernetes-runner-managers.md](kubernetes-runner-managers.md#adding-a-shard).

## Access requirements

- [ ]  [GPRD admin account access](https://handbook.gitlab.com/handbook/security/corporate/services/access-requests/#working-on-access-requests)
- [ ]  Write access in repos:
  - [ ]  [config-mgmt](https://ops.gitlab.net/gitlab-com/gl-infra/config-mgmt)
  - [ ]  [argocd/apps](https://gitlab.com/gitlab-com/gl-infra/argocd/apps)
  - [ ]  [infra-mgmt](https://gitlab.com/gitlab-com/gl-infra/infra-mgmt)
  - [ ]  [runbooks](https://gitlab.com/gitlab-com/runbooks)

## Quota Increases

[reference issue](https://gitlab.com/gitlab-org/ci-cd/shared-runners/infrastructure/-/issues/108)

1. Reach out to Google reps in `#ext-google-cloud` Slack channel.
   1. **NOTE:** Do this as early as possible in the process, as soon as we have an idea of many resources we’ll need, even before the projects exist. Do not assume we will have auto-approval on anything.
2. Collaborate with GCP reps on provisioning and due dates.
   1. [Planning sheet](https://docs.google.com/spreadsheets/d/11-pgtOZUS5FYkXxkY-KeN-MG5ySUoRSNM2LFsnTJJLg/edit?resourcekey=0-Sphm81BpjcG9rWqMh8y4rw#gid=633801891)
   2. [Planning doc](https://docs.google.com/document/d/1loZtcKB5XnuwS6MpnVw1qqZDwywlXpUqx6wQY0aB7G8/edit)
3. Submit standard quota increase requests in the GCP console.

:warning: If you need to increase quotas for `Heavy-weight read requests per minute`, it is possible you need to specifically increase `Heavy-weight read requests per minute per region` as seen in [this issue](https://gitlab.com/gitlab-com/gl-infra/production/-/issues/16233).

Typically, the following quotas will need to be increased:

- N2D CPUs (us-east1)
- Read requests per minute per region (us-east1)
- Heavy-weight read requests per minute per region (us-east1)
- Queries per minute per region (us-east1)
- Concurrent regional operations per project per operation type (us-east1)

Compare the settings with other existing projects and request needed adjustments.

```
https://console.cloud.google.com/iam-admin/quotas?project=gitlab-r-saas-l-m-amd64-org-1&walkthrough_id=bigquery--bigquery_quota_request&pageState=(%22allQuotasTable%22:(%22f%22:%22%255B%257B_22k_22_3A_22Name_22_2C_22t_22_3A10_2C_22v_22_3A_22_5C_22N2D%2520CPUs_5C_22_22_2C_22s_22_3Atrue_2C_22i_22_3A_22displayName_22%257D_2C%257B_22k_22_3A_22_22_2C_22t_22_3A10_2C_22v_22_3A_22_5C_22OR_5C_22_22_2C_22o_22_3Atrue%257D_2C%257B_22k_22_3A_22Name_22_2C_22t_22_3A10_2C_22v_22_3A_22_5C_22Heavy-weight%2520read%2520requests%2520per%2520minute%2520per%2520region_5C_22_22_2C_22s_22_3Atrue_2C_22i_22_3A_22displayName_22%257D_2C%257B_22k_22_3A_22_22_2C_22t_22_3A10_2C_22v_22_3A_22_5C_22OR_5C_22_22_2C_22o_22_3Atrue%257D_2C%257B_22k_22_3A_22Name_22_2C_22t_22_3A10_2C_22v_22_3A_22_5C_22Read%2520requests%2520per%2520minute%2520per%2520region_5C_22_22_2C_22s_22_3Atrue_2C_22i_22_3A_22displayName_22%257D_2C%257B_22k_22_3A_22_22_2C_22t_22_3A10_2C_22v_22_3A_22_5C_22OR_5C_22_22_2C_22o_22_3Atrue%257D_2C%257B_22k_22_3A_22Name_22_2C_22t_22_3A10_2C_22v_22_3A_22_5C_22Queries%2520per%2520minute%2520per%2520region_5C_22_22_2C_22i_22_3A_22displayName_22%257D_2C%257B_22k_22_3A_22_22_2C_22t_22_3A10_2C_22v_22_3A_22_5C_22OR_5C_22_22_2C_22o_22_3Atrue%257D_2C%257B_22k_22_3A_22Name_22_2C_22t_22_3A10_2C_22v_22_3A_22_5C_22In-use%2520IP%2520addresses_5C_22_22_2C_22i_22_3A_22displayName_22%257D_2C%257B_22k_22_3A_22_22_2C_22t_22_3A10_2C_22v_22_3A_22_5C_22OR_5C_22_22_2C_22o_22_3Atrue%257D_2C%257B_22k_22_3A_22Name_22_2C_22t_22_3A10_2C_22v_22_3A_22_5C_22Concurrent%2520regional%2520operations%2520per%2520project%2520per%2520operation%2520type_5C_22_22_2C_22s_22_3Atrue_2C_22i_22_3A_22displayName_22%257D_2C%257B_22k_22_3A_22_22_2C_22t_22_3A10_2C_22v_22_3A_22_5C_22region_3Aus-east1_5C_22_22%257D%255D%22,%22s%22:%5B(%22i%22:%22displayName%22,%22s%22:%220%22),(%22i%22:%22currentPercent%22,%22s%22:%221%22),(%22i%22:%22sevenDayPeakPercent%22,%22s%22:%220%22),(%22i%22:%22currentUsage%22,%22s%22:%221%22),(%22i%22:%22sevenDayPeakUsage%22,%22s%22:%220%22),(%22i%22:%22serviceTitle%22,%22s%22:%220%22),(%22i%22:%22displayDimensions%22,%22s%22:%220%22)%5D))
```

## Document CIDRS

[reference issue](https://gitlab.com/gitlab-org/ci-cd/shared-runners/infrastructure/-/issues/109)

1. Register unique CIDRs for ephemeral runner projects in the [Runbooks](../ci-runner-networking.md#ephemeral-runners-unique-cidrs-list)

## ****Define GCP projects in terraform****

[reference issue](https://gitlab.com/gitlab-org/ci-cd/shared-runners/infrastructure/-/issues/110)
[reference docs](https://ops.gitlab.net/gitlab-com/gl-infra/config-mgmt/-/blob/main/HOWTO.md#create-an-environment)

Create the projects for the ephemeral VMs in the [config-mgmt](https://ops.gitlab.net/gitlab-com/gl-infra/config-mgmt) repo. Each manager Deployment will point to one of the projects created here.

1. Add a new module in [environments/env-projects/saas-runners.tf](https://ops.gitlab.net/gitlab-com/gl-infra/config-mgmt/-/blob/main/environments/env-projects/saas-runners.tf)
2. Add the shard name to [atlantis.yaml](https://ops.gitlab.net/gitlab-com/gl-infra/config-mgmt/-/blob/main/atlantis.yaml)
3. Confirm projects exist
   1. May require an SRE who has permissions to check, as most devs will not have permissions for these projects until the configuration step below when we grant permissions.

## ****Configure GCP projects in terraform****

[reference issue](https://gitlab.com/gitlab-org/ci-cd/shared-runners/infrastructure/-/issues/111)

1. Run `make new-environment env=my-new-env`
2. Run `make generate-ci-config`. (This will auto-generate everything in `.gitlab/ci`)
3. Create a new shard entry under `ephemeral_project_networks` in [environments/ci/variables.tf](https://ops.gitlab.net/gitlab-com/gl-infra/config-mgmt/-/blob/main/environments/ci/variables.tf)
4. Peer the new shard's network with GPRD under `ci-gateway-network-peers` in [environments/gprd/variables.tf](https://ops.gitlab.net/gitlab-com/gl-infra/config-mgmt/-/blob/main/environments/gprd/variables.tf), and with GSTG in [environments/gstg/variables.tf](https://ops.gitlab.net/gitlab-com/gl-infra/config-mgmt/-/blob/main/environments/gstg/variables.tf) if the shard serves staging. The `ci` side alone leaves the peering `INACTIVE`: VMs then time out connecting to `ci-gateway` on 8989.
5. Add the CIDRs under `ci-gateway-allow-runners` in [environments/gprd/main.tf](https://ops.gitlab.net/gitlab-com/gl-infra/config-mgmt/-/blob/main/environments/gprd/main.tf) (and `environments/gstg/main.tf` for staging), using values set in the Document CIDRs step above
6. Add a new directory with the shard name in `environments/`
   1. This will contain the configuration for each GCP project. If we are adding a shard that is similar to another (e.g. `2XL` when we already have `XL`), copy the pre-existing shard and modify configuration as needed.
7. At the root of `config-mgmt`, run `terraform fmt -recursive`
8. Submit an MR with your changes.

## Add the shard in argocd/apps

Follow [adding a shard](kubernetes-runner-managers.md#adding-a-shard): the
runner token in Vault, the shard directory with `projectCount` set to the
number of projects created above, and the first deployment at `concurrent = 1`.
The manager clusters' pod ranges already have firewall access to every shard
network created through `ephemeral_project_networks`, so no manager-side
network work is needed.

## Add projects to the reaper

The [reaper](https://gitlab.com/gitlab-com/gl-infra/reaper) deletes orphaned
ephemeral VMs. Its project list is in
`services/reaper/manifests/main.jsonnet` in `argocd/apps`: add a family for
the new project prefix. The reaper's service account gets the `reaper` role
in every project created through the `ephemeral-vms-project` module in
config-mgmt, so no IAM change is needed.

## Add projects to cleaner

[reference issue](https://gitlab.com/gitlab-org/ci-cd/shared-runners/infrastructure/-/issues/117)

In the [infra-mgmt](https://gitlab.com/gitlab-com/gl-infra/infra-mgmt) repo:

1. add project names to `run.sh`
2. add project names to `data/gcp/impersonated-accounts.yaml`

## Define cost factor

[reference issue](https://gitlab.com/gitlab-org/ci-cd/shared-runners/infrastructure/-/issues/118)

## Raise concurrent levels

[reference issue](https://gitlab.com/gitlab-com/gl-infra/production-engineering/-/issues/24144)

Once a real job has completed on the new shard and its metrics and logs
arrive with the right `shard` and `worker` labels, raise `concurrent`,
`limit` and `IdleCount` in the shard's cluster values to the sized capacity
(see [sizing](kubernetes-runner-managers.md#layout)).

## Unpause the runner

The shard has one runner record per GitLab instance it serves, shared by all
of its deployments and replicas. Create it paused, and unpause it in the
instance's admin area (<https://gitlab.com/admin/runners> for gitlab.com)
once the shard is ready to take jobs.
