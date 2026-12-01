# Upgrades

An upgrade moves an instance from its installed release to a newer one. Upgrade the platform and operator first, then select the new release on each instance through `spec.version`. Schema migrations only run forward and there is no in-place rollback, so take a backup before you start.

The examples use a `production` environment containing an instance named `archive` in namespace `archive`, upgrading to `0.1.0`. Substitute your own names and target release.

## Check the upgrade path

Read the target release's [changelog](../../CHANGELOG.md) entry. It lists database, platform and profile changes that need action before the upgrade, for example the node capacity that multi-server synchronous replication requires from 0.1.0-rc3.

Each catalogue entry's `upgradeFrom` lists the releases that may move directly to it. Check the target's entry in the release's `catalogue.json` asset or the [source catalogue](../../operator/internal/releases/catalogue.json). When your installed release is not listed, upgrade through an intermediate release first. The operator rejects a direct transition it does not support with `UnsupportedUpgrade`, before changing any managed resources.

## Prepare the instance

Confirm the instance has settled on its installed release: `status.currentVersion` is set, `status.pendingVersion` is empty and `Ready` is true.

```sh
kubectl -n archive get tadoss archive \
  -o jsonpath='{.status.currentVersion} {.status.pendingVersion}{"\n"}'
task env:status ENV=production KUBECONFIG=/path/to/cluster.yaml
```

Take a backup with the installed release. With [managed backups](backup-recovery.md#managed-database-backups) configured, request an on-demand CNPG backup of the instance database, named `<instance>-db`, and wait for it to complete. `BackupPolicyReady` only becomes true after the first successful backup, so a recently configured schedule may not have reported one yet.

```sh
kubectl -n archive apply -f - <<'EOF'
apiVersion: postgresql.cnpg.io/v1
kind: Backup
metadata:
  name: archive-pre-0-1-0
spec:
  cluster:
    name: archive-db
EOF
kubectl -n archive wait backup/archive-pre-0-1-0 \
  --for=jsonpath='{.status.phase}'=completed --timeout=30m
```

For an external database, ask its owner for a backup. Record the installed release and its operator and runtime image references; recovering this backup requires the same builds.

Schedule a maintenance window. Upgrading the platform and operator can restart the database Pods, for example when the CNPG version changes, and a single-instance database is unavailable while its Pod restarts. When the changelog lists schema changes, the operator also runs the schema Job before rolling the API and worker.

## Upgrade the platform and operator

Platform chart pins, the operator overlay and environment layout come from the target release's source revision. Update your environment's platform values and operator overlay from that revision and keep your own values. Keep each instance's `tadoss.yaml` as installed; the target revision's instance files name the new release, and applying them would upgrade every instance at once. When the operator overlay pins an image with `kustomize edit set image`, set it to the target release's operator image; otherwise the previous operator keeps running. For a [digest-pinned release overlay](../../deploy/README.md#install-a-digest-pinned-release), verify the target release's `install.yaml` and replace `operator/install.yaml` with it.

Leave every instance's `spec.version` unchanged, review the differences, then apply:

```sh
task env:diff ENV=production KUBECONFIG=/path/to/cluster.yaml
task env:apply ENV=production KUBECONFIG=/path/to/cluster.yaml
task env:wait ENV=production KUBECONFIG=/path/to/cluster.yaml
```

`env:apply` checks platform ownership, syncs Helmfile, applies the operator and waits for its rollout and CRD before applying instances. The new operator retains earlier supported catalogue entries, so instances stay on their installed release. It may still re-run the schema Job and roll the API and worker on the installed release's images. Confirm every instance is Ready before continuing.

The ownership check only manages Helm releases whose latest revision has the description `TADOSS-platform`, and stops on any other selected release. Releases installed by 0.1.0-rc2 or earlier have no marker. A direct sync skips the ownership check and takes over every selected release, so first set `platform.*.enabled: false` for any release another team manages. After reviewing `env:diff`, sync the rest once directly; Helmfile records the marker, and `env:apply` then proceeds:

```sh
helmfile --kubeconfig /path/to/cluster.yaml --file deploy/platform/helmfile.yaml.gotmpl \
  --state-values-file deploy/environments/production/platform-values.yaml sync
```

## Upgrade each instance

Set the target release on one instance and apply only that instance:

```sh
yq -i '.spec.version = "0.1.0"' deploy/environments/production/instances/archive/tadoss.yaml
task env:apply ENV=production INSTANCE=archive KUBECONFIG=/path/to/cluster.yaml
task env:wait ENV=production INSTANCE=archive KUBECONFIG=/path/to/cluster.yaml
```

`status.pendingVersion` records the target before installation or upgrade begins. `status.currentVersion` advances and `pendingVersion` clears only after schema migration and both workload rollouts succeed. Pausing reconciliation leaves the target recorded.

Check known schemas, tracks and event ranges through the API, using `task env:credentials` for access. Then upgrade the next instance.

## Recover from a failed upgrade

The operator retains `pendingVersion` across failures and restarts, and rejects a different target with `UpgradeInProgress`. Keep `spec.version` at the pending target, correct the failure reported in the instance conditions and let reconciliation finish. For a failed schema Job, follow [retry a failed schema Job](operations.md#retry-a-failed-schema-job).

An operator restart resumes the selected release; it does not roll back schema changes. The catalogue permits no downgrade, so setting the previous release on an upgraded instance reports `UnsupportedUpgrade`. To return to the previous release, [recover the pre-upgrade backup into a new instance](backup-recovery.md#recover-into-a-new-instance) with the previous operator and runtime builds.
