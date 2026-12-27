# Pulp Runbook - Package File Cache in Cloudflare

> [!NOTE]
> The cache is on only for the repos in `package_cache_repos` in `environments/<env>/pulp.tf`.
> If the list is empty or not set, the cache is off and Pulp's 302 goes to the client.

## Overview

The `packages-router-<env>` Cloudflare Worker can serve `.deb` and `.rpm` files from the
Cloudflare cache. Without the cache, Pulp answers each package file with a 302 to a signed
GCS URL, and every download is GCS internet egress.

With the cache, for each package file request:

1. The Worker sends the request to Pulp, as before. Pulp checks access.
1. Pulp returns a 302 to `https://storage.googleapis.com/<bucket>/artifact/<2 hex>/<62 hex>?<signature>`.
1. The Worker fetches that signed URL through the Cloudflare cache, and returns the file to the
   client from the packages hostname (`200` or `206`).

Details:

| Item | Value |
| --- | --- |
| Cache key | `https://storage.googleapis.com/<bucket>/artifact/<2 hex>/<62 hex>`, without the signature. Pulp stores artifacts by SHA-256, so the key is content-addressed |
| Cache tags | `pulp-artifact-<sha256>` (one file) and `pulp-package-cache` (all package files) |
| Cached responses | Only a full `200`, for `package_cache_ttl_seconds` (default 30 days). A `206` and errors are not cached |
| Fallback | If GCS fails, the Worker returns Pulp's 302, as before |
| Not cached | `HEAD` requests, clients in `package_cache_bypass_asns`, repos that are not in `package_cache_repos`, metadata |

Code and configuration:

- Worker: [`path-transformer-worker/worker.js`](https://ops.gitlab.net/gitlab-com/gl-infra/terraform-modules/applications/pulp/-/blob/main/path-transformer-worker/worker.js) in the Pulp Terraform module.
- Module inputs `package_cache_repos`, `package_cache_ttl_seconds` and `package_cache_bypass_asns`
  in `environments/<env>/pulp.tf` in [config-mgmt](https://ops.gitlab.net/gitlab-com/gl-infra/config-mgmt).
- Background: <https://gitlab.com/gitlab-org/build/team-tasks/-/work_items/304>

## Check if a file is served from the cache

Use a GET request. A `HEAD` request always returns the 302.

```shell
curl -s -o /dev/null -D - -r 0-0 \
  "https://packages.gitlab.com/gitlab/gitlab-ee/ubuntu/noble/pool/main/g/gitlab-ee/<file>.deb" \
  | grep -iE '^(HTTP|location|cf-cache-status|age)'
```

| Result | Meaning |
| --- | --- |
| `206`, `cf-cache-status: HIT` | Served from the cache |
| `206`, `cf-cache-status: MISS` | Not in the cache yet. Cloudflare fetched the file from GCS and caches the full file |
| `302`, `location: https://storage.googleapis.com/...` | The cache path is not used. Check `package_cache_repos`, the client ASN, and the Worker logs for `[PackageCache] Falling back to redirect` |
| `401`, `403` or `404` | Pulp refused the request or does not have the file. The Worker does not read the cache in this case |

## Purge the cache

**You do not need a purge after you delete a package.** The Worker asks Pulp first on every
request. After [a delete](./delete-package.md), Pulp returns 404 and the Worker does not read
the cache. A cache key is the SHA-256 of the file, so the cache cannot have other content for
that key.

Purge only in these cases:

- An object in the bucket changed in place, which Pulp does not do.
- A Worker bug cached wrong data.
- A private build (for example in `pre-release`) was pulled. Clients cannot get it, because
  Pulp refuses it. But the copy stays in the Cloudflare cache until the TTL ends. To remove it
  now, purge its `pulp-artifact-<sha256>` tag (see [Purge one file](#purge-one-file)).

**Purge by URL does not work** for these objects, because the Worker sets its own cache key.
Use purge by tag.

### Purge one file

1. Find the SHA-256 of the file. Use one of these:
   - The `SHA256:` field for the file in the `Packages` index (Debian) or `primary.xml.gz` (RPM).
   - The artifact path in the 302 `location` of a `HEAD` request: `artifact/<2 hex>/<62 hex>`.
     The SHA-256 is the two parts together, without the `/`.
1. In the Cloudflare dashboard, select the zone (`gitlab.com` for `ops`, `gitlab.net` for `pre`).
1. Go to **Caching** > **Configuration** > **Custom Purge** > **Tag**.
1. Enter `pulp-artifact-<sha256>` and purge.

With the API:

```shell
curl -s -X POST "https://api.cloudflare.com/client/v4/zones/${ZONE_ID}/purge_cache" \
  -H "Authorization: Bearer ${CLOUDFLARE_API_TOKEN}" -H "Content-Type: application/json" \
  --data '{"tags":["pulp-artifact-<sha256>"]}'
```

### Purge all package files

Purge the tag `pulp-package-cache`. This removes all package files that the Worker cached, and
does not affect other content in the zone. Do not use **Purge Everything**: in `ops` it clears
the cache for all of `gitlab.com`.

After a purge of all package files, every download is a cache miss until the cache fills again.
GCS egress goes up for some time.

Objects that the Worker cached before it set tags have no tags. They expire after the TTL.

## Turn off the cache

Set `package_cache_repos = []` in `environments/<env>/pulp.tf` in config-mgmt and apply. The
Worker then returns Pulp's 302 for all package files, as before. Cached objects stay in the
cache until the TTL ends, but the Worker no longer reads them.

To turn it off for one repo, remove that repo from the list.
