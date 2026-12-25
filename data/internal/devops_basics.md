# DevOps Basics

## What Is DevOps?
DevOps is a way of working in which the people who build software and the people who run it share the work. It combines culture, practices and tools, so that changes reach users quickly and safely. Common practices are CI/CD, infrastructure as code and monitoring.

Source: https://aws.amazon.com/devops/what-is-devops/

## What Is CI/CD?
CI/CD, also written CICD, automates the way from a code change to a running release. Explained to a non-technical person, it is an assembly line that checks every change and then ships it.

- **CI (Continuous Integration):** developers merge changes often, and each merge is built and tested automatically.
- **CD (Continuous Delivery):** every change that passes is ready to release, and a person approves the release to production.
- **CD (Continuous Deployment):** the same, but the release to production is automatic, with no approval.

Source: https://aws.amazon.com/devops/continuous-delivery/

## What Is Infrastructure as Code (IaC)?
Infrastructure as code means that servers, networks and databases are described in files and created by a tool, not by clicking in a console. The files are kept in Git, so changes can be reviewed, repeated and rolled back. Terraform and AWS CloudFormation are examples.

Source: https://docs.aws.amazon.com/whitepapers/latest/introduction-devops-aws/infrastructure-as-code.html

## What Is Terraform?
Terraform is an infrastructure as code tool from HashiCorp. You describe cloud resources in text files, `terraform plan` shows what would change, and `terraform apply` makes the change.

Source: https://developer.hashicorp.com/terraform/intro

## What Is Terraform State?
Terraform state is the record that links your Terraform code to the real resources it created. By default it is a local file named `terraform.tfstate`.

- **Don't commit it to Git,** because it can contain secrets.
- **Don't edit it by hand.** Use the `terraform state` command.
- **For a team, keep it in a shared remote backend** with locking, so two people cannot change it at the same time.

Source: https://developer.hashicorp.com/terraform/language/state

## Container vs Virtual Machine (VM)
| | Container | Virtual machine |
| --- | --- | --- |
| Contains | The app and the files it needs | A complete operating system and the app |
| Kernel | Shares the host's kernel | Has its own kernel |
| Start time | About a second | Longer, because it boots an operating system |
| Isolation | Lighter | Stronger |

Source: https://docs.docker.com/learn/content/what-is-a-container/

## What Is Docker?
Docker packages an app with everything it needs into a container, so it runs the same way on every machine that has Docker. A container is an isolated process with its own files. It shares the kernel of the machine, so it starts faster than a virtual machine.

Source: https://docs.docker.com/learn/content/what-is-a-container/

## What Is Kubernetes?
Kubernetes is an open source platform that runs and manages containers across many machines. You describe the state you want, such as "three copies of this app", and Kubernetes keeps it that way: it restarts containers that fail, scales them, and spreads traffic between them.

Source: https://kubernetes.io/docs/concepts/overview/

## Docker vs Kubernetes: What Is the Difference?
They do different jobs and are often used together.
- **Docker** builds container images and runs containers, usually on one machine.
- **Kubernetes** runs and manages containers across many machines. It restarts containers that fail, scales them and spreads traffic between them.

Images built with Docker also run on Kubernetes.

Source: https://docs.docker.com/learn/content/what-is-a-container/ and https://kubernetes.io/docs/concepts/overview/

## What Is a Container Registry?
A container registry is a central place to store and share container images. You push an image after the build, and servers pull it from there. Examples are Docker Hub, Amazon ECR and GitHub Container Registry.

Source: https://docs.docker.com/learn/content/what-is-a-container/

## What Is Git?
Git is a version control system. It records changes to files over time, so you can see who changed what and go back to an earlier version. Each commit saves a snapshot of the project, and everyone has the full history on their own computer. GitHub and GitLab are services that host Git repositories.

Source: https://git-scm.com/book/en/v2/Getting-Started-What-is-Git%3F

## What Is a Docker Image?
A Docker image is a read-only package with everything an app needs: code, libraries and settings. A container is a running copy of an image. In simple words, the image is the recipe and the container is the dish.

Images are made of layers, usually built from a `Dockerfile`, and stored in a registry such as Docker Hub or Amazon ECR.

Source: https://docs.docker.com/learn/content/what-is-a-container/

## What Is Helm?
Helm is a package manager for Kubernetes. A chart is a package of the files that describe an app. Installing a chart creates a release, which you can later upgrade or roll back:
```bash
helm install <release> <chart>
helm upgrade <release> <chart>
helm rollback <release> <revision>
```

Source: https://helm.sh/docs/intro/using_helm/

## Blue-Green vs Canary Deployment
Both release a new version with less risk.

- **Blue-green:** run the old version (blue) and the new one (green) side by side, then switch all traffic to green. To go back, switch to blue. For a while you run two full copies.
- **Canary:** send a small share of traffic to the new version, watch for errors, then raise the share step by step. Fewer users are affected if it fails.

Source: https://docs.aws.amazon.com/whitepapers/latest/overview-deployment-options/canary-deployments.html

## Monitoring vs Observability
- **Monitoring** collects metrics and tells you that something is wrong, for example that errors went above 5%.
- **Observability** helps you find out why, by following a problem through logs, metrics and traces across services.

Source: https://aws.amazon.com/compare/the-difference-between-monitoring-and-observability/

## SLI vs SLO vs SLA, and What Is an Error Budget?
- **SLI (Service Level Indicator):** what you measure, such as the share of requests that succeed.
- **SLO (Service Level Objective):** the target for it, such as 99.9% in a month.
- **SLA (Service Level Agreement):** the contract with customers, including what happens if a target is missed.
- **Error budget:** how much failure the SLO allows. With a 99.9% target, 0.1% of requests in the period may fail.

Source: https://sre.google/sre-book/service-level-objectives/

## What Is an Incident Postmortem?
A postmortem is a written record of an incident: its impact, what was done to fix it, the root cause, and the follow-up actions that stop it from happening again. Teams write postmortems to learn from failures. A good one is blameless. It looks for weak points in the system, not for a person to blame.

Source: https://sre.google/sre-book/postmortem-culture/
