# Contributing to Labelvion

Thank you for your interest in contributing to Labelvion.

Labelvion is a free, MIT-licensed, offline-first dataset annotation platform targeting Windows x64 first. Contributions should preserve local-only privacy, data integrity, backward compatibility with existing SQLite databases, and full bilingual (English + Turkish) UI support.

## Architecture & Principles

- **Stack:** Python 3.13 + FastAPI + SQLite (WAL mode) + OpenCV/NumPy on the backend; React + TypeScript + Vite on the frontend.
- **Offline-first network policy.** Keep annotation, export and inference with installed models usable offline. Dependency installation may use the network. The optional Model Manager catalog download may use the network after explicit user confirmation. Preserve its host, redirect, size and checksum checks. Do not add paid APIs, required cloud accounts or telemetry.
- **Bilingual UI:** Keep code, filenames, identifiers, and API error codes in English. Add every user-facing string to both `en` and `tr` dictionaries under `frontend/src/locales/` and keep keys matched.
- **Database migrations:** Never modify previously published migration files under `backend/labelvion/migrations/`. Add sequential `NNN_description.sql` migrations and increment `DATABASE_VERSION` in `backend/labelvion/storage/database.py`.
- **Revision safety:** Maintain optimistic concurrency (`base_revision` + `409 Conflict`) on annotation writes and split updates.
- **Synthetic test data:** Never commit user images, datasets, SQLite databases, model weights, or secrets. Generate synthetic test fixtures in code (see `backend/tests/`). If an external sample is ever needed, document its source, author, license, attribution, and redistribution rights first.
- **Windows & PowerShell compatibility:** Ensure scripts work in both Windows PowerShell 5.1 and PowerShell 7+, and handle Unicode and spaces in file paths safely.

## Local Development Setup

```powershell
# Install project-local Python 3.13.17, verified SQLite 3.55.0, and locked dev dependencies
.\scripts\setup-python.ps1

# Install the optional runtime dependencies required by the AI test suite
.\.venv\Scripts\python.exe -m pip install --only-binary=:all: -r backend/requirements/ai-windows-x64.txt

# Install locked frontend dependencies (Node.js 24.x)
$localNode = Join-Path $PWD '.tools\node-v24.24.0-win-x64'
if (Test-Path (Join-Path $localNode 'node.exe')) { $env:Path = "$localNode;$env:Path" }
npm.cmd --prefix frontend ci
```

## Verification Checklist Before Submitting a PR

1. Run backend tests and dependency check:
   ```powershell
   Push-Location backend
   try { ..\.venv\Scripts\python.exe -m pytest } finally { Pop-Location }
   .\.venv\Scripts\python.exe -m pip check
   ```
2. Run frontend tests, TypeScript typecheck, and production build:
   ```powershell
   npm.cmd --prefix frontend test
   npm.cmd --prefix frontend run build
   ```
3. If you changed export formats, verify exported ZIP packages with independent readers outside the application dependencies.
4. Update relevant documentation (`README.md`, `README.tr.md`, `docs/USAGE.tr.md`, `ARCHITECTURE.md`, `CHANGELOG.md`) when behavior or contracts change.
5. Keep commits focused and never include `.run/`, `.venv/`, `.tools/`, `frontend/dist/`, or `dist-package/`.

## Reporting Issues

Use the provided GitHub issue templates for bug reports and feature requests. Never attach private user datasets, SQLite databases, or sensitive local paths.
