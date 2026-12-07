# Cut a TADOSS release

Use a clean checkout of `main`. You need permission to push a version tag and access to the repository's Actions runs.

Each release goes through one or more candidates. A candidate is a published prerelease, versioned with an `-rcN` suffix. The stable release ships the source of its final candidate, so a candidate is cut from a frozen commit and tested before the stable version is prepared.

## Prepare the candidate

Versions follow semantic versioning, with `-rcN` appended for a candidate. Tags are `v<version>`. Set `version` to the exact version you intend to publish and `previous` to the release it replaces:

```sh
version=0.2.0-rc1
previous=0.1.0
```

Check upstream TADS first, as described in [Following TADS](#following-tads). A pin bump merges in its own pull request before the candidate is prepared.

On a `release/<version>` branch:

1. Replace `$previous` with `$version` in every file that names the current release. `git grep -l "$previous" -- . ':!CHANGELOG.md' ':!operator/internal/releases/catalogue.json' ':!docs/development/releases.md'` lists them: `src/app/tadoss/release.json`, `compose.yaml`, the environment and example instances, the operator manifests, the Chainsaw tests and two operations guides. Leave a match that names an older release on purpose, such as an example in the upgrade guide.
2. In `operator/internal/releases/catalogue.json`, pin the previous entry's `apiImage` to its published digest, then add the new entry with `apiImage` set to `livewyer/tadoss-api:<version>` and `upgradeFrom` listing the releases it supports upgrading from. The release workflow replaces the tag with the built digest. Retain every supported entry with its original image reference.
3. Add a `## <version>` section to `CHANGELOG.md`. Open it with what an upgrade changes for an existing instance, such as rolled workloads, database or platform changes and stricter validation, then list the changes.

The published digest of the previous release is in its `release.json` asset:

```sh
gh release download "v$previous" --pattern release.json --output - | jq -r .runtimeImage
```

From the repository root, run:

```sh
task release:check
task check
task security:audit
task operator:generate
git diff --exit-code -- deploy/operator operator/config
```

Open the pull request into `main` and label it `ci/full-operator-e2e`, so it runs the full Chainsaw suite on every profile. After it merges, tag the merge commit as described in [Tag the qualified revision](#tag-the-qualified-revision).

## Promote the final candidate

A stable release ships the source of its final candidate. Promote a candidate only when:

- its **Release** workflow run passed every qualification job: local-kind, single-server and multi-server on AMD64, and single-server on ARM64
- the upgrade rehearsal below passed from every release in its `upgradeFrom` list
- `performance.yaml` shows no regression against the previous release
- it has passed the deployment test below, run over at least three working days
- `main` has no changes since that candidate apart from documentation

A blocking defect in any of these needs a fix and a new candidate, which starts the checks again.

### Rehearse the upgrade

On a disposable Kind cluster, install each release in `upgradeFrom` from its published digests and populate it: tracks with events, a webhook subscription, queued webhook deliveries, and a deferred whole-track deletion queued with the worker scaled to zero. Upgrade it to the candidate by following the [upgrade procedure](../operations/upgrades.md), then check that:

- the new operator, applied with the instance still on its previous release, keeps it on that release and Ready
- after setting the candidate version, `status.currentVersion` advances, `Ready` returns and `/service` reports the candidate
- existing data is intact, and with the worker restored the queued deletion and webhook deliveries complete
- setting the previous version again reports `UnsupportedUpgrade` and changes nothing

### Compare performance

Dispatch the performance workflow on the candidate tag and on the previous release's tag:

```sh
gh workflow run performance.yaml --ref "v$version"
gh workflow run performance.yaml --ref "v$previous"
```

Each run starts the API and worker from the tag's source on a hosted runner, with the load generator on the same machine, so its numbers say nothing about capacity. Compare the two runs workload by workload on each architecture. A clear drop in throughput, a rise in p95 latency, any non-2xx response or overload rejection, or a background job left undrained is a regression. Small gains across workloads the candidate did not change are runner variance; read them as "no slower".

### Test the candidate on a deployment

Use a long-lived deployment that already holds data from the previous stable release, on the `multi-server` profile. Until the first stable release exists, use a temporary cluster of at least three nodes, install the candidate on it, and populate it before starting; the [scale run](../operations/high-load.md) for that release uses the same cluster.

When the test starts, open the stable release pull request from `release/<stable version>` into `main` as a draft. Copy the steps below into its description as a checklist, and tick each one off with its date and result as it is done. The pull request is the record of the test.

1. Before upgrading, record a baseline on the installed release: known tracks and event counts through the API, workload CPU and memory with `kubectl top pods`, and a short `task test:cluster` run in a disposable `qual-*` namespace on the same cluster. Take a database backup ([Backup and recovery](../operations/backup-recovery.md)).
2. Upgrade the deployment to the candidate by following the [upgrade procedure](../operations/upgrades.md). The first candidate upgrades from the previous stable release; a later candidate upgrades from the one it replaces. Check that existing tracks and events read back unchanged, that webhook subscriptions still deliver, and that `Ready=True`.
3. Repeat the `task test:cluster` run with the same settings, and compare its throughput and latency, and workload CPU and memory, with the baseline.
4. Over the following days, run each operations procedure once against the candidate:
   - recover the step 1 backup into a new instance on the previous release, which proves the rollback path ([Recover into a new instance](../operations/backup-recovery.md#recover-into-a-new-instance))
   - scale the instance down and back, and pause and resume reconciliation ([Instance operations](../operations/operations.md))
   - rotate the API and database credentials ([Rotation and verification](../operations/authentication.md#rotation-and-verification))
   - delete a track's events and check that the deferred deletion completes and its webhook arrives
5. At least once during the period, someone other than the person cutting the release uses the API as a client would: create tracks, write and read events, and subscribe to webhooks.
6. Throughout the period, watch the instance conditions, metrics and alerts described in [Troubleshooting](../operations/troubleshooting.md). `Ready` stays `True` outside deliberate operations, and no workload restarts or logs errors that a procedure does not account for.
7. On the last day, repeat the step 3 comparison with the baseline.

A failed check, a procedure that does not complete as documented, a clear slowdown or rise in resource use against the baseline, or an unexplained restart or error is a defect. Record every defect in the pull request, and the maintainer classes it:

- **Blocking**: it loses or corrupts data, breaks the upgrade or the rollback path, or stops a documented workflow from completing. It needs a fix and a new candidate, and the test starts again from step 1 with the new candidate.
- **Deferred**: anything else. It stays recorded in the pull request with a link to its fix, which goes into the next release.

## Prepare the stable release

The stable release changes no code: only the version, the catalogue, the changelog and documentation. Set `version` to the stable version and `previous` to the final candidate, then on the draft pull request's branch:

1. Make the replacements from [Prepare the candidate](#prepare-the-candidate), steps 1 and 2. The new catalogue entry's `upgradeFrom` lists the final candidate and every other release the stable version supports upgrading from, including the previous stable release.
2. Add a `## <version>` section to `CHANGELOG.md` that summarises its candidates for a reader coming from the previous stable release. Keep the candidate sections below it.
3. Update documentation that the release changes, such as the measured numbers in [high-load qualification](../operations/high-load.md).

Run the checks from [Prepare the candidate](#prepare-the-candidate) and rehearse the upgrade from every release in `upgradeFrom`, with images built from the branch (`task kind:up` builds them when `RUNTIME_IMAGE` is unset). Add the final candidate's tag, the link to its tag run and the results to the draft pull request, then mark it ready for review. Merge it, then tag the merge commit on `main`.

## Tag the qualified revision

Check that `HEAD` is the merged commit on `main`. Push an annotated tag for that commit:

```sh
git fetch origin
git switch --detach origin/main
git log -1 --oneline
git tag -a "v$version" -m "v$version"
git push origin "refs/tags/v$version"
```

Follow the **Release** workflow for the tag. It runs the CI checks, then builds the multi-architecture runtime image, scans it with Trivy, writes its digest into the operator catalogue and builds and scans the operator image. It assembles the release assets, qualifies the two digests on every Kind profile including ARM64, then signs the images and checksums, tags the images with the version and publishes the GitHub release. A version with a prerelease suffix is published as a GitHub prerelease.

The workflow uses the `DOCKERHUB_USERNAME` organisation variable and the `DOCKERHUB_TOKEN` secret. Images are pushed under `candidate-<commit>` tags before qualification; version tags and the GitHub release are published only after it passes. Preflight rejects a version that already has a registry tag or a GitHub release, both before building and before publishing.

## Verify publication

```sh
gh release view "v$version" --json tagName,isDraft,isPrerelease,assets
gh release download "v$version" --dir "dist/verify-$version"
cd "dist/verify-$version"
sha256sum --check SHA256SUMS
identity="https://github.com/livewyer-ops/tadoss/.github/workflows/release.yaml@refs/tags/v$version"
issuer=https://token.actions.githubusercontent.com
cosign verify-blob --bundle SHA256SUMS.sigstore.json \
  --certificate-identity "$identity" --certificate-oidc-issuer "$issuer" SHA256SUMS
jq '{version,sourceRevision,runtimeImage,operatorImage}' release.json
git rev-parse "v$version^{commit}"
for image in $(jq -r '.runtimeImage, .operatorImage' release.json); do
  cosign verify --certificate-identity "$identity" --certificate-oidc-issuer "$issuer" "$image" > /dev/null
  docker buildx imagetools inspect "${image%@*}:$version" --format '{{.Manifest.Digest}}'
done
```

Check that the release is published with the expected prerelease status and holds `release.json`, `catalogue.json`, `compatibility.yaml`, `install.yaml`, `SHA256SUMS` and `SHA256SUMS.sigstore.json`. Check that `sourceRevision` matches the peeled tag, that the signatures verify, and that each version tag resolves to the digest in `release.json`.

For a transient failure before publication, rerun the failed jobs for the same tag. Images from a failed run stay under their `candidate-<commit>` tags. If the source needs a correction, qualify the corrected commit with a new version; a published version is never replaced.

For a stable release, then upgrade the test deployment from the final candidate to the stable release by following the [upgrade procedure](../operations/upgrades.md). Check that the instance reports the stable version in `status.currentVersion` with `Ready=True`, and record the result in the merged pull request.

## Fix a published release

A published release cannot be replaced and the catalogue permits no downgrade, so a defect found after publication is fixed forward in a candidate for the next version. An installation that cannot wait for that release recovers its pre-upgrade backup into a new instance on its previous release, as described in the [upgrade procedure](../operations/upgrades.md#recover-from-a-failed-upgrade).

## Release metadata

`src/app/tadoss/release.json` holds the version, the TADS pin, the schema target, the image repositories and the platform chart versions; the runtime reads its version from this file. `task release:check` fails when it disagrees with the runtime, the vendored contract, the operator catalogue or the platform Helmfiles.

Released migrations are immutable. `test_released_migrations_are_unchanged` pins the SHA-256 of each released migration, so editing one fails the tests; change the schema by appending a new migration, and add its digest to `RELEASED_MIGRATIONS` when it is first released. Database migrations support the current ordered schema and reject incompatible migration histories. The [changelog](../../CHANGELOG.md) lists database reset and migration prerequisites.

Local artifact generation requires an operator built with the same runtime digest in its embedded catalogue. The artifact command refuses a catalogue mismatch or a nonempty output directory:

```sh
task release:artifacts RUNTIME_IMAGE=registry.example/api@sha256:<digest> OPERATOR_IMAGE=registry.example/operator@sha256:<digest>
```

Install released manifests with the [defaults overlay or explicit instance fields](../../deploy/README.md#install-a-digest-pinned-release).

## Following TADS

TADOSS implements one pinned revision of the [BBC TADS specification](https://github.com/bbc/tads), recorded as `upstreamRevision` and `apiVersion` in `src/app/tadoss/release.json`. `task release:check` requires both to match the vendored submodule, and `/service` reports `apiVersion` as its `api_version`. TADS is in an alpha phase in which breaking changes may keep the `0` major version, so read each upstream change rather than relying on its version number.

Check upstream TADS while preparing every release. When it has moved, update the pin in its own pull request, never as a side effect of other work: check out the new submodule revision, regenerate the contract with `scripts/vendor_spec.py`, update `release.json`, the NOTICE files and the README, and review the contract diff. The requirement trace fails until `tests/tads/requirements.yaml` matches the new normative statements, so each added or reworded requirement is classified and traced before the bump merges.

Classify the upstream change and version TADOSS to match:

| Upstream change | Example | TADOSS release |
| --- | --- | --- |
| Editorial: wording only, no behaviour change | Correcting a description | The next release of any kind |
| Additive: a new endpoint, filter or optional property | A new collection filter | The next minor release |
| Breaking: a removal, rename or behaviour change, including a new TADS `apiVersion` | TADS 0.1 to 0.2 | The next minor release while TADOSS is 0.x, then the next major release; the changelog lists the changes under "Contract changes" |

Each TADOSS release implements exactly one TADS revision; TADOSS does not serve several TADS versions side by side. Clients that need the previous contract stay on the previous TADOSS release, which the catalogue keeps on its supported upgrade path.

Implement the specification as written. When a statement looks wrong, raise an issue upstream and record it on the statement's entry in `tests/tads/requirements.yaml` as `upstream: <issue URL>`, rather than deviating in code or tests. The next pin bump after upstream resolves the issue adopts the fix and removes the note.
