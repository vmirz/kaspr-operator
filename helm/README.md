# Kaspr operator chart

The Helm chart of the Kaspr operator: the operator's Deployment, its service account, RBAC and service, and the Kaspr custom resource definitions (CRDs).

| Chart | Published at | Version |
|---|---|---|
| `charts/operator` (`kaspr-operator`) | `oci://ghcr.io/vmirz/charts/kaspr-operator` | Its own. `appVersion` is the operator version. |

## Prerequisites

- Kubernetes cluster
- Helm 3.8 or later, for charts in an OCI registry

## Install

From GHCR:

```
helm install kaspr-operator oci://ghcr.io/vmirz/charts/kaspr-operator --version <chart version> \
  -n kaspr-operator --create-namespace
```

From a clone of this repository:

```
git clone https://github.com/vmirz/kaspr-operator.git
helm install kaspr-operator kaspr-operator/helm/charts/operator -n kaspr-operator --create-namespace
```

The defaults in `charts/operator/values.yaml` suit most deployments. To change them, pass your own values file with `-f`.

## Custom resource definitions (CRDs)

The CRDs are in `charts/operator/crds/`, their only copy. Helm installs them with the chart, but never upgrades or deletes them.

- Upgrade them with the chart:
  ```
  helm show crds oci://ghcr.io/vmirz/charts/kaspr-operator --version <chart version> | kubectl apply -f -
  ```
  Or from a clone: `kubectl apply -f helm/charts/operator/crds`.
- Remove them. This deletes every Kaspr resource in the cluster, so delete those first, while the operator still runs: each carries the operator's finalizer, and without the operator neither its deletion nor the CRD's finishes.
  ```
  kubectl delete -f helm/charts/operator/crds
  ```

## Configuration

`charts/operator/values.yaml` holds every setting with its default.

- Watched namespaces:
  - Cluster-wide: `operator.watchAnyNamespace: true`, the default.
  - Specific namespaces: `operator.watchAnyNamespace: false`, and the namespaces in `operator.watchNamespaces`. The operator's own namespace is always included.
- Image: `kasprio/kaspr-operator` at the chart's `appVersion`, by default. Each release publishes the same image as `ghcr.io/vmirz/kaspr-operator`: `--set operator.image.repository=ghcr.io/vmirz/kaspr-operator`.

## Uninstall

```
helm uninstall kaspr-operator -n kaspr-operator
```

The CRDs stay. To remove them, see above.

## Releases

A tag `v<operator version>` publishes the operator image to Docker Hub and GHCR, then this chart to GHCR (`.github/workflows/release.yml`). The release's pull request changes:

| File | Change |
|---|---|
| `kaspr/__init__.py` | `__version__`: the operator version |
| `kaspr/types/config/kaspr_versions.yaml` | An entry, when the release brings a new Kaspr version |
| `helm/charts/operator/Chart.yaml` | `appVersion`: the operator version. `version`: the chart's own, bumped at every release. |

The workflow publishes nothing if the tag, `__version__` and `appVersion` are not one version, or if the chart version is already published.

## License

MIT, see [LICENSE](LICENSE).
