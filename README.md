# OpenLabel

> **Türkçe kullanım kılavuzu:** [docs/USAGE.tr.md](docs/USAGE.tr.md)

OpenLabel is a free, MIT-licensed, offline-first dataset annotation platform built for Windows. It runs completely locally—with no paid APIs, cloud accounts, telemetry, Docker, or WSL—so machine learning engineers can build, audit, split, and export vision datasets directly on their own machine.

## Key Features

- **Multiple Vision & Text Tasks**
  - **Object Detection & Polygon Segmentation:** Draw, select, move, and resize bounding boxes (`B`) or draw and edit multi-vertex polygons (`P`) with vertex dragging, midpoint insertion, and vertex removal.
  - **Image Classification:** Assign image-level classes with click buttons or `1`–`9` keyboard shortcuts, negative examples, and task-specific statistics/exports.
  - **Text Classification & Sentiment Analysis Template:** Import UTF-8 TXT/CSV texts, classify with `1`–`9` shortcuts, or start from the built-in **Sentiment Analysis** template (`Positive`, `Negative`, `Neutral`, displayed as `Olumlu` / `Olumsuz` / `Nötr` in Turkish and customizable in Classes).
  - **Text Span Annotation (NER):** Select words or phrases directly in the document to tag with class colors; edit span classes/boundaries or delete spans with exact **0-based Unicode code-point `[start, end)`** offsets across Python, JavaScript, Turkish letters, emojis, combining marks, and LF-normalized newlines.
- **Reliable Local Editing**
  - Precision SVG coordinate mapping with zoom/pan (`F`, `1:1`, `Space`, mouse wheel), 55-step Undo/Redo (`Ctrl+Z` / `Ctrl+Y`), revision-checked autosave (`409 Conflict` side-by-side resolution), and IndexedDB local draft recovery for both image and text editors.
- **Dataset Quality Control**
  - Perceptual hashing (64-bit DCT pHash) for images and normalized n-gram similarity for texts to detect near-duplicates.
  - Cross-split data leakage warnings when similar items land in different splits.
  - Class imbalance, unused class, missing-from-training, tiny/overlapping/near-duplicate box, whitespace/overlapping span, and inconsistent similar-item label alerts.
- **Dataset Import, Splitting & Export**
  - **Import:** Safely preview and import **YOLO Detection** / **COCO Detection** ZIP archives and **UTF-8 TXT / CSV** text files (multi-file drag-and-drop, line/document modes, CSV column selection, deduplication).
  - **Deterministic Splitting:** Seed-based training / validation / optional test splitting with preview and revision-safe atomic apply.
  - **Export:** **YOLO Detection**, **COCO Detection**, **YOLO Segmentation**, **COCO Segmentation**, **ImageFolder / YOLO Classify**, **Classification CSV + Images**, formula-injection-safe **Text CSV**, and versioned **OpenLabel JSON (`v1.0`)** ZIP archives.
- **Optional Local AI Auto-Labeling (ONNX Runtime)**
  - **Modular Architecture:** Built around a versioned manifest schema (`1.0`), pluggable `ModelAdapter` registry, bounded LRU session cache, background job runner, and unified `ai_suggestions` review workflow. Runs 100% locally with zero paid APIs, keys, cloud accounts, or telemetry.
  - **Model Manager (`#/models`):** Browse the verified 7-model ready catalog offline (`RT-DETR`, `MobileSAM`, `SAM 2.1`, `MobileNetV3`, `Multilingual MiniLM XNLI`, `Multilingual BERT NER`, `Multilingual Sentiment`), download only after explicit user confirmation with SHA-256 verification and cancel support, enable/disable/set default/delete, or import your own self-contained `.onnx` model with automated security checks and controlled test inference.
  - **Human-in-the-Loop Safety:** Pending AI suggestions appear visually distinct (dashed outlines/highlights), never overwrite manual labels, never enter exports until approved, and block stale-revision applications (`409 suggestion_stale`).
  - **Hardware Control:** Mandatory CPU support with optional Windows DirectML/CUDA selection, safe CPU fallback, memory limit (`max_loaded_models`), and explicit model unloading.
- **Accessible Bilingual UI**
  - Full **English** and **Turkish** interface (including errors, quality reports, and previews), persistent **Light & Dark theme**, and gallery/editor filtering by **status**, **split**, and **class**.

## Quick Start on Windows (x64)

OpenLabel works with both **Windows PowerShell 5.1** (built into Windows) and **PowerShell 7+**, without modifying your system execution policy.

### Option A — Easy Windows Install & Double-Click Launch (from a Release Package or Built Checkout)

1. Double-click **`Install-OpenLabel.cmd`** (or run `powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\install-windows.ps1`).
   - Installs OpenLabel to `%LOCALAPPDATA%\OpenLabel\app` with a project-local Python 3.13.17 runtime and verified SQLite 3.55.0 (`WAL-reset` fix).
   - Existing user data in `%LOCALAPPDATA%\OpenLabel\data` is **preserved**, and an automatic pre-upgrade backup is created in `%LOCALAPPDATA%\OpenLabel\backups\` whenever an existing database is upgraded.
   - Pass `-CreateShortcut` to add Start Menu shortcuts.
2. Double-click **`OpenLabel.cmd`** to start the local service and open `http://127.0.0.1:8000` in your browser.
3. Double-click **`Stop-OpenLabel.cmd`** to shut down the local backend gracefully.

After initial installation, OpenLabel runs completely **offline** with no outbound network access.

### Option B — Developer Setup from Source

```powershell
# 1. Install local Python 3.13.17 + verified SQLite 3.55.0 + locked dependencies
.\scripts\setup-python.ps1

# 2. Install locked frontend dependencies (Node.js 24.x) and build
$localNode = Join-Path $PWD '.tools\node-v24.24.0-win-x64'
if (Test-Path (Join-Path $localNode 'node.exe')) { $env:Path = "$localNode;$env:Path" }
npm.cmd --prefix frontend ci
npm.cmd --prefix frontend run build

# 3. Start production mode (http://127.0.0.1:8000) or dev mode (http://127.0.0.1:5173)
.\scripts\start.ps1 -Production -OpenBrowser
# or .\scripts\start.ps1
.\scripts\stop.ps1
```

### Building a Portable Windows Release ZIP

```powershell
npm.cmd --prefix frontend run build
.\scripts\build-windows-package.ps1
# Output: dist-package\OpenLabel-windows-x64.zip (+ SHA-256 checksum)
```

## Running Tests

```powershell
# Backend tests (pytest)
Push-Location backend
try { ..\.venv\Scripts\python.exe -m pytest } finally { Pop-Location }

# Frontend tests and production build (Vitest + TypeScript + Vite)
$localNode = Join-Path $PWD '.tools\node-v24.24.0-win-x64'
if (Test-Path (Join-Path $localNode 'node.exe')) { $env:Path = "$localNode;$env:Path" }
npm.cmd --prefix frontend test
npm.cmd --prefix frontend run build
.\.venv\Scripts\python.exe -m pip check
```

## Data Location, Backup & Upgrades

- Default data directory: `%LOCALAPPDATA%\OpenLabel\data` (override with `OPENLABEL_DATA_DIR`).
- Contains `openlabel.sqlite3`, `media/`, `thumbnails/`, and `tmp/`.
- Always stop OpenLabel before copying the entire data directory for manual backups. See [MVP_RELEASE.md](MVP_RELEASE.md) and [docs/USAGE.tr.md](docs/USAGE.tr.md) for backup and restore commands.
- Sequential SQLite schema migrations run automatically on startup and preserve existing projects.

## Documentation

- [docs/USAGE.tr.md](docs/USAGE.tr.md) — Türkçe kurulum, kullanım, yükseltme ve yedekleme kılavuzu.
- [docs/AI_GUIDE.md](docs/AI_GUIDE.md) / [docs/AI_GUIDE.tr.md](docs/AI_GUIDE.tr.md) — Optional local AI auto-labeling, Model Manager, custom ONNX import, licenses, hardware requirements, and troubleshooting.
- [docs/AI_MANIFEST_SCHEMA.md](docs/AI_MANIFEST_SCHEMA.md) & [docs/AI_ADAPTER_DEVELOPMENT.md](docs/AI_ADAPTER_DEVELOPMENT.md) — Versioned manifest schema (`1.0`) and developer guide for adding new model adapters.
- [ARCHITECTURE.md](ARCHITECTURE.md) — Technical architecture, database schema, API contracts, and security boundaries.
- [ROADMAP.md](ROADMAP.md) — Development roadmap and milestones.
- [PROJECT_STATUS.md](PROJECT_STATUS.md) — Current stage status, verification log, and open items.
- [MVP_RELEASE.md](MVP_RELEASE.md) — Release verification report, benchmarks, and naming review.
- [CONTRIBUTING.md](CONTRIBUTING.md) — Contribution guidelines and testing checklist.
- [SECURITY.md](SECURITY.md) — Local security model and vulnerability reporting.
- [CHANGELOG.md](CHANGELOG.md) & [docs/RELEASE_NOTES_v1.0.0.md](docs/RELEASE_NOTES_v1.0.0.md) — Release history and v1.0.0 notes.
- [docs/MANUAL_ACCEPTANCE_TEST.tr.md](docs/MANUAL_ACCEPTANCE_TEST.tr.md) — Clean Windows 10/11 manual acceptance test checklist (Turkish).
- [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) — Third-party runtime and dependency licenses.

## License

OpenLabel is licensed under the [MIT License](LICENSE). Third-party runtimes and dependencies retain their own licenses as documented in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
