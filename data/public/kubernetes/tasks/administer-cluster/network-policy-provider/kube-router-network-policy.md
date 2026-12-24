---
title: Use Kube-router for NetworkPolicy
source: https://kubernetes.io/docs/tasks/administer-cluster/network-policy-provider/kube-router-network-policy/
license: CC BY 4.0, The Kubernetes Authors. Changed: website markup turned into plain Markdown.
---

This page shows how to use [Kube-router](https://github.com/cloudnativelabs/kube-router) for NetworkPolicy.

## Before you begin

You need to have a Kubernetes cluster running. If you do not already have a cluster, you can create one by using any of the cluster installers like Kops, Bootkube, Kubeadm etc.

## Installing Kube-router addon
The Kube-router Addon comes with a Network Policy Controller that watches Kubernetes API server for any NetworkPolicy and pods updated and configures iptables rules and ipsets to allow or block traffic as directed by the policies. Please follow the [trying Kube-router with cluster installers](https://www.kube-router.io/docs/user-guide/#try-kube-router-with-cluster-installers) guide to install Kube-router addon.
