# Kubernetes: Namespace Stuck Terminating and PVC Pending

## Namespace Stuck in Terminating: Find What Blocks the Delete
A namespace stays in `Terminating` while something inside it still has a finalizer. A finalizer is a key that tells Kubernetes to wait until a controller has cleaned up. Running the delete again does not help.

First read the conditions. `NamespaceContentRemaining` and `NamespaceFinalizersRemaining` name what is left:
```bash
kubectl get namespace <namespace> -o yaml
```
Then list everything still in the namespace:
```bash
kubectl api-resources --verbs=list --namespaced -o name \
  | xargs -n 1 kubectl get --show-kind --ignore-not-found -n <namespace>
```
Fix or restart the controller that owns the finalizer. The namespace goes away by itself once the finalizers are gone.

**Remove a finalizer by hand only as a last resort.** It skips the clean-up, so do that clean-up yourself first.

Source: https://kubernetes.io/docs/concepts/overview/working-with-objects/finalizers/

## PVC Stuck in Pending: Find Out Why
A PersistentVolumeClaim (PVC) stays `Pending` until a matching volume exists. The events at the end of `describe` usually give the reason:
```bash
kubectl describe pvc <pvc-name> -n <namespace>
kubectl get storageclass
kubectl get pv
```
- **No matching volume:** a 100Gi claim cannot use a 50Gi volume. Add a volume that fits, or let a StorageClass create one.
- **No StorageClass:** the claim names none and the cluster has no default one, or the name is wrong.
- **`WaitForFirstConsumer`:** this is normal. The volume is created only when a Pod uses the claim.

Source: https://kubernetes.io/docs/concepts/storage/persistent-volumes/ and https://kubernetes.io/docs/concepts/storage/storage-classes/
