# TADOSS

[![License: Apache 2.0](https://img.shields.io/badge/License-Apache%202.0-blue.svg)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.12-blue)](https://www.python.org/)
[![BBC TADS 0.1](https://img.shields.io/badge/BBC%20TADS-0.1-green)](https://github.com/bbc/tads)

TADOSS is a Kubernetes-native implementation of the
[BBC Time Addressable Data Store (TADS) API](https://github.com/bbc/tads),
backed by PostgreSQL. It stores payload schemas, tracks, and time-addressed
events, and installs as an operator-driven product with three infrastructure
profiles: `local-kind`, `single-server`, and `multi-server`.

The operator reconciles `Tadoss` custom resources into the API, worker,
database, schema migration, generated Secrets, routing, and optional
monitoring.

This is a pre-release project. The current contract is TADS 0.1, pinned at
`8ebbd06941341b13912a75d367ba375919cb22f6`. Runtime, schema, and operator
compatibility are recorded in [release metadata](src/app/tadoss/release.json).

## Features

- **TADS-compatible data store**: Implements the BBC TADS 0.1 API for payload
  schemas, tracks, time-addressed events, webhooks, and deletion requests.
- **Operator-managed runtime**: Reconciles API, worker, database, schema
  migration, generated Secrets, and routing from a single `Tadoss` resource.
- **Asynchronous work**: A worker delivers webhooks and completes bounded
  asynchronous deletions from a PostgreSQL-backed queue.
- **Deployment profiles**: Ships `local-kind`, `single-server`, and
  `multi-server` profiles so the same operator path works from local evaluation
  through production-shaped clusters.
- **Interchangeable platform services**: Supports managed
  [CNPG](https://cloudnative-pg.io/) or external PostgreSQL, query-token or
  OAuth2 authentication, and HTTP ingress.
- **Day-2 controls**: Managed backups, Prometheus integration, upgrade
  checks, and protected deletion.

## Quickstart

**Prerequisites:** Docker, `git`, and
[aqua](https://aquaproj.github.io/docs/install), a single-binary CLI version
manager. With aqua installed, the rest of the toolchain (`task`, `uv`, `kind`,
`kubectl`, `helm`, `helmfile`, `chainsaw`, and others) is provisioned by
`aqua install`.

Run the API locally against a Compose database:

```bash
git submodule update --init --recursive
aqua install
task setup
task dev:db
TADOSS_DEV=true uv run --project src tadoss migrate
TADOSS_DEV=true uv run --project src tadoss serve
```

Open <http://127.0.0.1:8000/docs>. Development mode permits anonymous access;
deployments require authentication. Create and query a transcript with the
[first-data walkthrough](docs/getting-started/quickstart.md#create-a-transcript).

For a disposable Kubernetes installation on [Kind](https://kind.sigs.k8s.io/):

```bash
task kind:test CLUSTER=tadoss-demo PROFILE=local-kind
credentials=$(task kind:credentials CLUSTER=tadoss-demo) && eval "$credentials"
unset credentials
kubectl get pods -n tads
```

Use a unique cluster name. `task kind:down CLUSTER=tadoss-demo` deletes that
cluster and its data.

For an existing Kubernetes cluster, copy the closest checked-in environment and
edit it:

```bash
test ! -e deploy/environments/production && \
cp -R deploy/environments/multi-server deploy/environments/production
$EDITOR deploy/environments/production/platform-values.yaml
$EDITOR deploy/environments/production/operator/defaults.yaml
task env:apply ENV=production KUBECONFIG=/path/to/cluster.yaml
```

Environments are composition roots: `platform-values.yaml` configures the
[Helmfile](https://helmfile.readthedocs.io/)-managed platform releases,
`operator/defaults.yaml` supplies shared site settings, and each directory under
`instances/` contains one namespace's Kustomize resources and `Tadoss`
resource. See [Deploy](deploy/README.md) for TLS, authentication, and the
Helmfile and kubectl commands.

## Profiles

| Profile | Use when | Default topology |
| --- | --- | --- |
| `local-kind` | You want to evaluate or develop TADOSS on Kind. | One API and one worker replica, one database instance, self-signed TLS, and [Traefik](https://traefik.io/) ingress. |
| `single-server` | You run one Kubernetes node or a small self-managed cluster. | One API and one worker replica, one database instance; platform services are selected by the environment. |
| `multi-server` | You run production-shaped self-managed Kubernetes. | Two API and two worker replicas with autoscaling, three database instances on separate nodes with synchronous replication, and a connection pooler. |

Use `multi-server` as the production reference profile. See
[Performance Qualification](docs/operations/high-load.md) for its node
requirements.

## Documentation

| Guide | Description |
| --- | --- |
| [Documentation Map](docs/README.md) | Full documentation structure |
| [Quickstart](docs/getting-started/quickstart.md) | Local development, first installation, and first data |
| [Deploy](deploy/README.md) | Platform, operator, and environment layers |
| [Architecture](docs/concepts/architecture.md) | Project groups, runtime components, and configuration flow |
| [Configuration](docs/reference/configuration.md) | Instance fields, runtime settings, and defaults |
| [Authentication](docs/operations/authentication.md) | OAuth2, TADS Checker, and secret rotation |
| [Upgrades](docs/operations/upgrades.md) | Upgrade sequence and recovery |
| [Troubleshooting](docs/operations/troubleshooting.md) | Conditions, saturation, and support bundles |
| [Contributing](CONTRIBUTING.md) | Development and contribution workflow |

## Releases

Releases are tagged `v<version>`, for example `v0.1.0-rc3`, and published on
[GitHub Releases](https://github.com/livewyer-ops/tadoss/releases) with signed
images and install assets. Versions with a prerelease suffix are published as
GitHub prereleases. Install from a release rather than from `main`; see
[Releases](docs/development/releases.md) and the [changelog](CHANGELOG.md).

## Development

For product development:

```bash
task setup
task check
```

For deployed confidence:

```bash
task kind:test PROFILE=local-kind
```

See [Contributing](CONTRIBUTING.md) and [Testing](docs/development/testing.md).

## Community

- Bug reports and feature requests: [GitHub Issues](https://github.com/livewyer-ops/tadoss/issues)
- Support expectations: see [SUPPORT.md](SUPPORT.md)
- Security vulnerabilities: see [SECURITY.md](SECURITY.md)

## Related Projects

- [BBC TADS specification](https://github.com/bbc/tads)
- [TAMOSS](https://github.com/livewyer-ops/tamoss), the TAMS media store
  TADOSS tracks can reference

## License

Licensed under the [Apache License 2.0](LICENSE).

This project implements the BBC TADS 0.1 specification. See
[src/vendor/bbc-tads/](src/vendor/bbc-tads/) for upstream license information.
