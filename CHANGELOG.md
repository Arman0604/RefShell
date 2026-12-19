# Changelog

## 1.2.0.dev0 - AWS development build

The `aws` extra adds read-only EC2, RDS and S3 metadata, account and
region checks and optional AWS network dependencies in project graphs.
No AWS SDK is required for existing commands. The new resource kinds
require this build or later. Back up the store before using these kinds.

## 1.1.0.dev0 · Kubernetes development build

Added read-only Kubernetes pod selection, pinning, live inspection and
explicit pod-to-image dependency discovery. Existing stores accept the
new resource kinds without a schema change. Use this build or later once
you save a pod. Keep a backup for returning to 1.0.0.

## 1.0.0 · Local build · 14 December 2026

The first complete local package combines persistent resource references,
diagnostic locations, relationship traversal, metadata, parallel commands,
tags, dependency graphs, conflict review, recorded history and the
interactive prompt. AI and tracking remain optional.

Since the 0.7 development build, the command list includes one-line help,
exit returns to the calling terminal, and the child environment filters
provider keys for standalone commands as well as prompt commands.
Output masking now covers bearer tokens and whole cookie headers.
The store rejects linked data folders and SQLite sidecars. The database
schema stays at version 10. Read the backup instructions before upgrading.

This version has not been uploaded to an index or tagged as a public release.
