# Labelvion

**Your data. Your labels. Your control.**

[Read in Turkish](README.tr.md)

Labelvion is a free, MIT-licensed Windows application for preparing image and text datasets. It runs on your machine and stores annotations and media locally.

## Screenshots

![Labelvion image annotation editor with a synthetic image and a bounding box](docs/screenshots/image-editor.png)

![Labelvion Model Manager in dark theme](docs/screenshots/model-manager.png)

## Features

- Draw object detection boxes and segmentation polygons, assign image and text classes, or annotate text spans with Unicode code-point offsets.
- Import JPG/PNG, YOLO/COCO detection ZIPs and UTF-8 TXT/CSV. Export YOLO/COCO, ImageFolder, CSV and versioned Labelvion JSON. The existing `openlabel.text.v1` data format remains compatible.
- Review annotation progress, similar items, split leakage and class balance. Preview deterministic train/validation/optional test splits.
- Work in English or Turkish with light and dark themes, revision-checked autosave, local drafts and undo/redo. Review and approve optional local AI suggestions before they become annotations.

## System requirements

- Windows 10/11 x64, a modern browser, and Windows PowerShell 5.1 or PowerShell 7. Clean-machine acceptance with the system network disabled is pending.
- The setup script installs project-local Python 3.13.17, the verified SQLite 3.55.0 runtime and locked dependencies. Building from source also requires Node.js 24.x.
- AI is optional. CPU inference uses ONNX Runtime. DirectML or CUDA requires a compatible runtime and hardware. Model sizes and hardware guidance are available in the Model Manager and [AI guide](docs/AI_GUIDE.md).

## Install and use

From an extracted Windows package, run `Install-Labelvion.cmd`, then open `Labelvion.cmd` from the installation folder. The production UI opens at `http://127.0.0.1:8000`. Use `Stop-Labelvion.cmd` to stop it.

To build from source in PowerShell, run:

```powershell
.\scripts\setup-python.ps1
npm.cmd --prefix frontend ci
npm.cmd --prefix frontend run build
.\scripts\start.ps1 -Production
```

Create a project, add classes, import data and annotate in the editor. Use Statistics, Quality Control and Dataset Split to review the dataset. Choose an exporter and check its preview before downloading. See the [Turkish step-by-step guide](docs/USAGE.tr.md).

New installations default to `%LOCALAPPDATA%\Labelvion`. An existing OpenLabel installation can be upgraded in place. The installer and backend use the legacy data directory when it contains the existing workspace and a new Labelvion database has not been created. The database filename, browser draft keys and legacy launchers remain compatible. Set `LABELVION_DATA_DIR` or `LABELVION_MODELS_DIR` for custom paths. Existing `OPENLABEL_DATA_DIR` and `OPENLABEL_MODELS_DIR` settings remain accepted. Before an upgrade, stop the app and back up the complete data directory and custom model directory if used.

## Supported models and offline use

The optional catalog includes RT-DETR for detection, MobileSAM and SAM 2.1 for prompt-based segmentation, MobileNetV3 for image classification, multilingual MiniLM XNLI for text classification, multilingual BERT for NER, and a multilingual sentiment classifier. Supported self-contained ONNX models can also be imported locally. Licenses and source attribution are listed per model. [AI guide](docs/AI_GUIDE.md) · [Third-party notices](THIRD_PARTY_NOTICES.md)

Setup may require an internet connection. Dataset editing, quality checks, exports and inference with installed models run offline. Model downloads are optional, require confirmation and verify SHA-256. A cloud account, API key, and telemetry service are not required.

## Known limitations

- Single-user, loopback-only application. It is unsuitable for shared or public network deployments.
- The ZIP importer accepts detection datasets. Segmentation export is supported.
- Custom model import checks supported operators and inputs. Accuracy and memory usage depend on the model and hardware.
- A separate clean Windows machine or VM with networking disabled still needs release acceptance. [Acceptance checklist](docs/MANUAL_ACCEPTANCE_TEST.tr.md)

## Project

[Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) · [Architecture](ARCHITECTURE.md) · [Roadmap](ROADMAP.md) · [Changelog](CHANGELOG.md)

Labelvion is licensed under the [MIT License](LICENSE). Dependencies and models retain their own licenses.
