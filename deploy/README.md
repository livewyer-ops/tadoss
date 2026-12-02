# Deployment

`platform/helmfile.yaml.gotmpl` manages selected CNPG, Traefik and cert-manager installations, the optional issuer chart, Metrics Server and the optional monitoring stack. Shared installations can be reused without Helm changes. See the [high-load guide](../docs/operations/high-load.md) for multi-server settings, platform ownership checks and qualification. `operator/` is a native Kustomize installation. Each directory in `environments/` contains:

```text
platform-values.yaml
operator/defaults.yaml
operator/kustomization.yaml
instances/<name>/namespace.yaml
instances/<name>/tadoss.yaml
instances/<name>/kustomization.yaml
kustomization.yaml
```

Create an environment by copying the closest checked-in profile. Refuse an existing destination before copying:

```sh
test ! -e deploy/environments/production && \
cp -R deploy/environments/multi-server deploy/environments/production && \
yq -i '.baseDomain = "tads.example.com"' deploy/environments/production/operator/defaults.yaml
```

Edit the copied YAML to select the release, TLS, storage, authentication and backups. The references authenticate with a generated query token, which is a bootstrap credential; before sharing an instance, configure OAuth2 and disable the token as described in [authentication](../docs/operations/authentication.md). Kubernetes admission validates instance fields. Set prerequisite `enabled: false` values when another team owns them. An explicit instance field takes precedence over installation defaults, then its profile. Installation defaults are hashed immutable ConfigMaps; changing them rolls out the operator.

Add an instance using native configuration edits, preserving the environment's existing resources and patches:

```sh
test ! -e deploy/environments/production/instances/archive && \
cp -R deploy/environments/production/instances/tadoss deploy/environments/production/instances/archive && \
yq -i '.metadata.name = "archive" | .metadata.namespace = "archive"' deploy/environments/production/instances/archive/tadoss.yaml && \
yq -i '.metadata.name = "archive"' deploy/environments/production/instances/archive/namespace.yaml && \
(cd deploy/environments/production && kustomize edit add resource instances/archive)
```

Review `kubectl kustomize` output before applying. The operational commands are:

```sh
task env:apply ENV=production KUBECONFIG=/path/to/cluster.yaml
task env:wait ENV=production KUBECONFIG=/path/to/cluster.yaml
task env:diff ENV=production KUBECONFIG=/path/to/cluster.yaml
task env:status ENV=production KUBECONFIG=/path/to/cluster.yaml
```

`env:diff` accepts ordinary differences but fails on tool errors. Add `STRICT=true` to fail on differences too. Helmfile sync handles prerequisite dependencies on first installation; use diff before subsequent applies. All commands use the supplied kubeconfig. `INSTANCE=archive` selects one instance; selection uses rendered resources, including namespace and name transformations. To apply only an instance, run `kubectl apply --server-side -k deploy/environments/production/instances/archive` with the intended `KUBECONFIG`.

`env:status` reads no Secrets. Export access credentials for one instance:

```sh
credentials=$(task env:credentials ENV=production INSTANCE=archive KUBECONFIG=/path/to/cluster.yaml) && eval "$credentials"
unset credentials
```

The task exports `KUBECONFIG`, `TADOSS_URL` and `TADOSS_AUTH_METHOD`, then
OAuth client credentials when an issuer is configured, or `TADOSS_API_TOKEN`
for query authentication. It reads the live instance and fails without
exports when credentials are unavailable. `INSTANCE` must match the name
after environment transformations. Use `AUTH_METHOD=oauth|query` to select
explicitly and `API_URL=https://<host>:<port>` to override the advertised
endpoint for local access.

The output contains secrets; keep it out of logs and committed files.
The command evaluates exports only after retrieval succeeds. Kind provides
`task kind:credentials CLUSTER=<name> PROFILE=local-kind`, with `INSTANCE`
defaulting to `tadoss`. See [authentication](../docs/operations/authentication.md)
for the optional Authentik deployment, credential fields, TLS and TADS
Checker setup.

## Install with Helmfile and kubectl

Task is optional. After reviewing a checked-in environment, run the underlying tools directly. The example uses the local-kind environment; choose the environment and kubeconfig for your installation.

```sh
export KUBECONFIG=/path/to/cluster.yaml
helmfile --file deploy/platform/helmfile.yaml.gotmpl \
  --state-values-file deploy/environments/local-kind/platform-values.yaml sync
kubectl apply --server-side -k deploy/environments/local-kind/operator
kubectl rollout status deployment/tadoss-operator -n tadoss-system --timeout=600s
kubectl wait --for=condition=Established crd/tadosses.tadoss.livewyer.io --timeout=60s
kubectl apply --server-side -k deploy/environments/local-kind
kubectl wait --for=condition=Ready tadoss/tadoss -n tads --timeout=600s
```

For a subsequent apply, review `helmfile diff --detailed-exitcode` with the same file arguments, then `kubectl diff --server-side -k` for the operator and instance directories. A Ready condition can describe the previous rollout; confirm `status.observedGeneration` equals `metadata.generation` and `status.appliedDefaultsRevision` equals the SHA256 of `operator/defaults.yaml`. `task env:wait` performs both checks with native `kubectl wait`, then waits for Ready. `TIMEOUT=600s` applies to each wait; a failed rollout remains visible in instance conditions and `env:status`.

The [managed example](examples/managed.yaml) includes authentication, TLS, resources and backups. The [external database example](examples/external.yaml) connects to a separately managed database. Provision the referenced resources before applying these examples.

## Install a digest-pinned release

Verify the release checksums and signatures, then use its `install.yaml` as the resource in an operator Kustomize overlay. The release manifest pins the operator digest and that operator embeds the runtime digest. To pin an operator in a copied environment:

```sh
(cd deploy/environments/production/operator && \
  kustomize edit set image 'livewyer/tadoss-operator=registry.example/tadoss-operator@sha256:<64-hex-digest>')
```

Replace the digest placeholder before running. A registry port is supported, for example `registry.example:5000/team/operator:v0.1.0`. Images must have an explicit tag or a full SHA256 digest.

To use a downloaded release manifest in a copied environment, copy it to `operator/install.yaml`, change that overlay's `resources` to `[install.yaml]`, and remove its `images` override so the verified manifest selects the operator. Keep `configMapGenerator` and the mount patch.

A native `install.yaml` alone supplies no installation profile or domain. Either retain the defaults ConfigMap and mount patch in your release overlay, or set `spec.profile` and the desired ingress/domain fields on every instance. A minimal instance containing only `spec.version` needs installation defaults. Do not install the source operator alongside a release overlay; they name the same resources.

## Clean up old installation defaults

Generated ConfigMaps carry `app.kubernetes.io/name=tadoss-instance-defaults`. They are immutable and deliberately retained for rollout history. List them with:

```sh
kubectl -n tadoss-system get configmap -l app.kubernetes.io/name=tadoss-instance-defaults
kubectl -n tadoss-system get deployment,replicaset,pod -o yaml
```

Before deleting a specific old ConfigMap, check all Deployment and ReplicaSet pod templates and live Pods for references in volumes, projected volumes, `envFrom` and `env.valueFrom`. Keep every referenced revision, including ReplicaSets with zero replicas that may be used for rollback. Remove an unreferenced ConfigMap by its exact name after the rollout is stable. No automatic pruning runs.
