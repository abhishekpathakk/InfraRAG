---
title: Jaeger
source: https://istio.io/v1.32/docs/ops/integrations/jaeger/
license: Apache 2.0, The Istio Authors. Changed: website markup turned into plain Markdown.
---

[Jaeger](https://www.jaegertracing.io/) is an open source end to end distributed tracing system,
allowing users to monitor and troubleshoot transactions in complex distributed systems.

## Installation

### Option 1: Quick start

Istio provides a basic sample installation to quickly get Jaeger up and running:

```bash
$ kubectl apply -f https://raw.githubusercontent.com/istio/istio/release-1.32/samples/addons/jaeger.yaml
```

This will deploy Jaeger into your cluster. This is intended for demonstration only,
and is not tuned for performance or security.

### Option 2: Customizable install

Consult the [Jaeger documentation](https://www.jaegertracing.io/) to get started.
No special changes are needed for Jaeger to work with Istio.

## Usage

For information on using Jaeger, please refer to the
[Jaeger task](/docs/tasks/observability/distributed-tracing/jaeger/).
