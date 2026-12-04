# TADOSS Documentation

TADOSS is an operator-led Kubernetes product. Start from the outcome you need,
then follow the matching install, configuration, and operations path.

## Start Here

| Goal | Start with | Next steps |
| --- | --- | --- |
| Run TADOSS locally | [Quickstart](getting-started/quickstart.md) | [Create a transcript](getting-started/quickstart.md#create-a-transcript), [Troubleshooting](operations/troubleshooting.md) |
| Install on an existing cluster | [Deploy](../deploy/README.md) | [Configuration](reference/configuration.md), [Authentication](operations/authentication.md) |
| Configure an instance | [Configuration](reference/configuration.md) | [Architecture](concepts/architecture.md) |
| Operate an installed instance | [Instance Operations](operations/operations.md) | [Upgrades](operations/upgrades.md), [Backup and Recovery](operations/backup-recovery.md), [Troubleshooting](operations/troubleshooting.md) |
| Run with TAMOSS | [Running alongside TAMOSS](operations/with-tamoss.md) | [Authentication](operations/authentication.md), [Performance Qualification](operations/high-load.md#fresh-and-shared-platforms) |
| Qualify a multi-server installation | [Performance Qualification](operations/high-load.md) | [Testing](development/testing.md) |
| Develop, test, or release TADOSS | [Contributing](../CONTRIBUTING.md) | [Testing](development/testing.md), [Releases](development/releases.md) |

## Get Started

- [Quickstart](getting-started/quickstart.md) - local development, first
  installation, and first data.

## Concepts

- [Architecture](concepts/architecture.md) - project groups, runtime
  components, and configuration flow.
- [Decision Records](decisions/README.md) - accepted design decisions and their
  costs.

## Operations

- [Authentication](operations/authentication.md) - OAuth2, TADS Checker, and
  secret rotation.
- [Instance Operations](operations/operations.md) - scaling, pausing, release
  selection, isolation, and network policy.
- [Backup and Recovery](operations/backup-recovery.md) - managed backups and
  recovery into a new instance.
- [Performance Qualification](operations/high-load.md) - multi-server
  reference settings and qualification runs.
- [Running alongside TAMOSS](operations/with-tamoss.md) - shared cluster,
  platform, identity provider, and Source references.
- [Troubleshooting](operations/troubleshooting.md) - conditions, saturation,
  and support bundles.
- [Upgrades](operations/upgrades.md) - upgrade sequence, backups, and
  recovery from a failed upgrade.

## Reference

- [Configuration](reference/configuration.md) - instance fields, runtime
  settings, defaults, and status.

## Development

- [Contributing](../CONTRIBUTING.md) - public contribution workflow.
- [Testing](development/testing.md) - local, operator, and deployed gates.
- [Releases](development/releases.md) - release metadata and the operator
  catalogue.
