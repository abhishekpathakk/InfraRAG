"""Infrastructure products, used to notice an answer that is about a different one.

The reranker scores the topic, so "drain a Docker Swarm node" gets full marks for draining a
Kubernetes node. A question that names one of these is only answered from a passage that names it too.
Left out on purpose: names that are also everyday words, and platforms the runbooks assume without
saying so (Kubernetes, Docker, Istio, GitLab, AWS, GCP, EKS and GKE).
"""

import re

# Tools that no document names and that are one letter away from a word that is there: Talos was read as "talks".
# Found by running the CNCF landscape and lists of cloud services through the spelling repair. Prefect is left out,
# because here it is more likely a typo of GitLab's Praefect
LOOKALIKES = frozenset(
    """
    aspecto authentik bootc botkube chroma clair clusternet coder composer coroot databasus distr drone encore endee
    entra eraser feast flipt garden gitness goose grain grype hango inngest instana keploy kitops koordinator kuadrant
    kraft kubero kueue logiq mirrord nacos netis nocalhost openio palette parsec perses pixie polly presto raftt sealer seata
    semaphore sensu shifu skaffold slime solaris stacker teller tracee userver vertica voltdb wasmer
    """.split()
)
PRODUCTS = LOOKALIKES | frozenset(
    """
    activemq airflow akamai aks alloydb ansible apigee argocd aurora azure bamboo bigquery bitbucket
    bigtable buildkite calico cassandra ceph certbot cilium circleci clickhouse cloudformation
    cloudflare cloudfront cockroachdb cognito cosmosdb couchbase couchdb crossplane datadog db2
    digitalocean dynamodb dynatrace ebs ecr ecs efs elasticache elasticsearch etcd eventbridge
    fargate firestore flannel fluentd fluentbit fluxcd glusterfs gluster grafana graylog hadoop haproxy
    hbase heroku influxdb jaeger jenkins kafka karpenter keda kibana kinesis kong kubevirt kyverno
    lightsail linkerd linode logstash loki longhorn lxc lxd mariadb memcached memorystore minio
    mongodb mssql mysql nagios neo4j nomad oke openebs opensearch openshift openstack openvpn oracle
    packer pagerduty podman portworx postgres prometheus proxmox pulsar pulumi rabbitmq rancher rds
    redis redshift route53 sagemaker sentry snowflake solr spanner spinnaker splunk sqs swarm
    tailscale teamcity tekton terraform terragrunt traefik vagrant varnish vault velero victoriametrics
    vmware vsphere weave wireguard zabbix zookeeper
    """.split()
) | {"app mesh", "argo rollouts", "cloud run", "cloud sql", "docker compose", "github actions", "sql server", "step functions"}
# Each is Kubernetes with its own tools around it
KUBERNETES_KINDS = {"eks", "gke", "aks", "talos", "k3s", "k0s", "rke2", "microk8s"}
# "Aurora is not covered here" names Aurora, but holds no answer about it
NOT_COVERED = re.compile(r"[^.!?\n]*\bnot covered\b[^.!?\n]*", re.IGNORECASE)
# A passage about these is about Postgres, also when it does not say so. "Postgres WAL receiver" was refused for that
POSTGRES_PARTS = re.compile(r"\b(?:patroni\w*|pgbouncer|(?:gitlab-)?psql|pg_[a-z]\w+|wal-[eg])\b", re.IGNORECASE)
ALIASES = {"postgresql": "postgres", "mongo": "mongodb", "cloudsql": "cloud sql"}


def is_product(word: str) -> bool:
    return word in PRODUCTS or word in ALIASES or word in KUBERNETES_KINDS


def named_products(text: str) -> set[str]:
    words = re.findall(r"[a-z0-9]+", text.lower())
    names = {ALIASES.get(word, word) for word in words}
    names |= {" ".join(pair) for pair in zip(words, words[1:], strict=False)}
    return names & PRODUCTS


def missing_products(question: str, passages: list[str]) -> set[str]:
    """Products the question names and no passage does."""
    quoted = NOT_COVERED.sub("", " ".join(passages))
    missing = named_products(question) - named_products(quoted)
    if POSTGRES_PARTS.search(quoted):
        missing.discard("postgres")
    # Generic steps may answer an EKS question, but steps for GKE do not
    asked, found = (KUBERNETES_KINDS & set(re.findall(r"[a-z0-9]+", text.lower())) for text in (question, quoted))
    return missing | asked if found and not asked & found else missing
