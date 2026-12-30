# Security Policy

## Supported Scope

Labelvion is designed as a **single-user, local-only** annotation desktop/web tool bound to `127.0.0.1` (`localhost`). It is **not** designed to be exposed directly to untrusted networks or multi-tenant internet deployments.

## Built-In Security Controls

- **Localhost Binding & Origin Guards:** FastAPI runs behind `TrustedHostMiddleware` (`127.0.0.1`, `localhost`) and requires matching `Origin` + `X-Labelvion-Client: web` headers on all non-GET API calls.
- **No Outbound User Data or Telemetry:** Images, texts, annotations, and SQLite databases never leave your local machine.
- **Safe Archive & Media Ingestion:** ZIP imports enforce compressed/uncompressed size caps, member count limits, path-traversal/symlink/Windows-reserved-name checks, and safe YAML loading without aliases/custom tags.
- **Safe Custom ONNX Imports:** Custom user ONNX uploads are inspected at the protobuf wire level to reject non-ONNX/pickle/executable files, external disk tensor references (`data_location == EXTERNAL`), and untrusted custom operator domains before loading in ONNX Runtime.
- **Consent-Gated Model Downloads:** Catalog downloads require explicit user confirmation, enforce HTTPS + allowlisted host & redirect validation, cap stream sizes, verify SHA-256 checksums, and discard partial/corrupt files automatically.
- **CSV Formula Injection Protection:** Exported CSV cells starting with `=`, `+`, `-`, `@`, `\t`, or `\r` are safely prefixed.

## Reporting a Vulnerability

If you discover a security issue in Labelvion:

1. **Do not** open a public issue containing exploit details or sensitive user data.
2. Report it privately through GitHub Security Advisories (once the repository is published) or directly to the repository maintainer.
3. Include a minimal reproduction, affected component/version, and expected impact.

## Before Publishing

Use synthetic screenshots and examples. Keep datasets, model weights, export archives, local environments and credentials out of Git. The CI tracked-file check is a second check alongside `.gitignore`. Review historical commit author and committer metadata before a public push. Audit documents and existing commit history may contain contact information even when the current application package does not.
