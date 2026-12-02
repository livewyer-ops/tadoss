# Releasing

Edit `src/app/tadoss/release.json` and the operator catalogue together. Retain supported catalogue entries with their original immutable image references. Set the new entry's `upgradeFrom` to the predecessor releases qualified for that transition; the first release uses an empty list. Artifact generation updates only the current entry's runtime digest and preserves the other entries. Runtime package version is read from the release file. Regenerate and review the contract when changing its pinned upstream revision. Run `task release:check`, `task check`, `task security:audit` and deployed qualification before tagging.

The release workflow checks the tag, builds and scans the multi-architecture runtime image, writes its exact digest into the operator catalogue, then builds the operator image. It qualifies those digest references, assembles install YAML and compatibility metadata, and signs the images and checksum file. SBOM and provenance are attached to image builds. Release assets include the catalogue, install manifest, compatibility matrix and checksums.

GitHub Actions uses the `DOCKERHUB_USERNAME` organization variable and `DOCKERHUB_TOKEN` secret. Candidate pushes create the image repositories for the first release. Publication checks require an unused version after those pushes and again before publishing version tags or a GitHub release.

Tags use `v<version>`, matching the runtime release metadata exactly. A version with a prerelease suffix, such as `0.1.0-rc1`, is published as a GitHub prerelease.

Do not replace an existing version. Failed candidate images may remain under commit-specific candidate tags; version tags and GitHub release assets are published only after qualification. Updating a release requires a new version and tag.

Local artifact generation requires an operator built with the same runtime digest in its embedded catalogue. The artifact command refuses a catalogue mismatch or a nonempty output directory:

```sh
task release:artifacts RUNTIME_IMAGE=registry.example/api@sha256:<digest> OPERATOR_IMAGE=registry.example/operator@sha256:<digest>
```

Released migrations are immutable. `test_released_migrations_are_unchanged` pins the SHA-256 of each released migration, so editing one fails the tests; change the schema by appending a new migration, and add its digest to `RELEASED_MIGRATIONS` when it is first released. Database migrations support the current ordered schema and reject incompatible migration histories. See the [changelog](../../CHANGELOG.md) for database reset and migration prerequisites.

Qualification must run every profile against the same final runtime and operator builds, including a scheduled backup completing after Retain deletion. Rehearse each supported upgrade path with populated data and outstanding jobs, following [upgrades](../operations/upgrades.md). Native ARM64 remains a required CI check. Record local architecture, image identities and any unexecuted checks in the qualification report; a local AMD64 pass does not stand in for ARM64. Install released manifests with the [defaults overlay or explicit instance fields](../../deploy/README.md#install-a-digest-pinned-release).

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
