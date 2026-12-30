# Security Policy

## Supported Scope

The supported deployment is a single-user Windows workstation. The packaged launcher binds to `127.0.0.1`. Public or shared-network deployments are outside this scope.

## Built-In Security Controls

- **Local request checks.** FastAPI restricts accepted hosts to `127.0.0.1` and `localhost`. Mutating API requests require a matching `Origin` and one recognized client header, either `X-Labelvion-Client: web` or the legacy `X-OpenLabel-Client: web`. These checks address cross-origin browser writes. They do not authenticate a local caller.
- **Local workspace storage.** Normal editing and inference with installed models use local files and SQLite. The app does not include a telemetry or dataset upload service. Setup and user-approved catalog downloads may contact external services. Users control where exported files and backups are copied.
- **ZIP validation.** Imports check archive and expanded sizes, file count, paths, links, and Windows reserved names. The YOLO YAML reader rejects aliases and custom tags. File parsing still depends on the underlying libraries.
- **ONNX validation.** Custom model import inspects the protobuf structure and checks for external tensor files and unsupported operator domains before test inference. Use model files from sources you trust. These checks do not provide sandbox isolation or establish model safety.
- **Catalog downloads.** The workflow requires explicit confirmation and applies HTTPS host and redirect checks, download size limits, and SHA-256 checks for catalog files. Failed updates use the local recovery journal. These controls do not replace trust in the model source or protect against every network failure.
- **CSV export.** The exporter prefixes recognized formula-like text fields to reduce the chance that a spreadsheet evaluates them. Spreadsheet behavior varies. Import untrusted CSV fields as text.

## Reporting a Vulnerability

If you discover a security issue in Labelvion:

1. **Do not** open a public issue containing exploit details or sensitive user data.
2. Report it privately through GitHub Security Advisories (once the repository is published) or directly to the repository maintainer.
3. Include a minimal reproduction, affected component/version, and expected impact.

## Before Publishing

Use synthetic screenshots and examples. Keep datasets, model weights, export archives, local environments and credentials out of Git. The CI workflow includes a tracked-file check alongside `.gitignore`. Hosted CI has not run yet. Review historical commit author and committer metadata before a public push. Audit documents and existing commit history may contain contact information even when the current application package does not. [Redacted Git inventory](docs/GIT_PRIVACY_INVENTORY.md)
