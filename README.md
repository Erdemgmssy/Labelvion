<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/brand/labelvion-logo-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="docs/brand/labelvion-logo-light.svg">
  <img src="docs/brand/labelvion-logo-light.svg" width="320" alt="Labelvion — Your data. Your labels. Your control.">
</picture>

# Labelvion

[![MIT License](docs/badges/mit.svg)](LICENSE) [![Windows 10/11 x64](docs/badges/windows.svg)](#system-requirements) [![Windows CI](https://github.com/Erdemgmssy/Labelvion/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Erdemgmssy/Labelvion/actions/workflows/ci.yml) [![Beta v1.0.0-beta.1](https://img.shields.io/badge/release-v1.0.0--beta.1-8b5cf6)](https://github.com/Erdemgmssy/Labelvion/releases/tag/v1.0.0-beta.1)

**Your data. Your labels. Your control.**

[Read in Turkish](README.tr.md)

Labelvion is an open-source Windows app for annotating images and text, reviewing datasets, and exporting them for machine learning. Projects, media, and annotations are stored locally.

![Labelvion project dashboard with image and text projects](docs/screenshots/01-projects-home.png)

[What’s in v1.0.0-beta.1](docs/RELEASE_NOTES_v1.0.0-beta.1.md) · [Install on Windows](#install-on-windows) · [Quick start](#quick-start)

## Features

### Image annotation

Draw object detection boxes and segmentation polygons, or assign a class to the whole image. Use zoom, keyboard shortcuts, and undo/redo while editing.

| [Object detection](docs/screenshots/02-object-detection.png) | [Polygon segmentation](docs/screenshots/03-polygon-segmentation.png) | [Image classification](docs/screenshots/04-image-classification.png) |
| --- | --- | --- |
| ![Bounding boxes on a street scene](docs/screenshots/02-object-detection.png) | ![Vehicle annotated with a polygon](docs/screenshots/03-polygon-segmentation.png) | ![Cat image with its assigned class](docs/screenshots/04-image-classification.png) |

### Text annotation

Import UTF-8 TXT/CSV for classification, sentiment labeling or span annotation. Span offsets use Unicode code points so text stays aligned across the editor and export.

| [Text classification](docs/screenshots/05-text-classification.png) | [Named entity recognition](docs/screenshots/06-text-ner.png) |
| --- | --- |
| ![News sample assigned a topic](docs/screenshots/05-text-classification.png) | ![Text with color-coded entity spans](docs/screenshots/06-text-ner.png) |

### Local AI

Use optional ONNX models to generate suggestions on your computer. Review, edit or reject predictions. Approved suggestions become annotations and can be exported.

<a href="docs/screenshots/09-model-manager.png"><img src="docs/screenshots/09-model-manager.png" width="560" alt="Local model catalog in the Labelvion Model Manager"></a>

### Dataset management

Import JPG/PNG and YOLO/COCO detection ZIPs. Review annotation progress, related examples, split leakage and class balance. Preview reproducible training, validation and optional test splits. Export YOLO/COCO, ImageFolder, CSV or versioned Labelvion JSON (`openlabel.text.v1`). Both language options and themes support revision-checked autosave and local drafts.

| [Dataset statistics](docs/screenshots/07-dataset-statistics.png) | [Export preview](docs/screenshots/08-export.png) |
| --- | --- |
| ![Annotation progress and class distribution](docs/screenshots/07-dataset-statistics.png) | ![Text export preview and excluded items](docs/screenshots/08-export.png) |

## System requirements

- Windows 10/11 x64, a modern browser, and Windows PowerShell 5.1 or PowerShell 7. Clean-machine acceptance with the system network disabled is pending.
- The setup script installs project-local Python 3.13.17, the verified SQLite 3.55.0 runtime and locked dependencies. Building from source also requires Node.js 24.x.
- AI is optional. CPU inference uses ONNX Runtime. DirectML or CUDA requires a compatible runtime and hardware. Model sizes and hardware guidance are available in the Model Manager and [AI guide](docs/AI_GUIDE.md).

## Install on Windows

### From a Windows package

[Download the Windows x64 beta package and SHA-256 checksum](https://github.com/Erdemgmssy/Labelvion/releases/tag/v1.0.0-beta.1).

1. Extract `Labelvion-windows-x64.zip` and run `Install-Labelvion.cmd`.
2. Open Labelvion from the Desktop or Start menu, or run `Labelvion.cmd`. It opens at `http://127.0.0.1:8000`. To stop it, run `Stop-Labelvion.cmd`.
3. For optional AI suggestions, run `Install-AI-Runtime.cmd` and confirm the ONNX Runtime installation.

### From a source checkout

Install Node.js 24.x and run these commands from the repository root in PowerShell.

```powershell
.\scripts\setup-python.ps1 -RuntimeOnly
npm.cmd --prefix frontend ci
npm.cmd --prefix frontend run build
.\scripts\start.ps1 -Production -OpenBrowser
```

## Quick start

1. Create a project and choose an image or text annotation task.
2. Add classes and import images, a detection ZIP, or text files for that task.
3. Annotate items in the editor. If you use AI suggestions, review and approve the ones you want to keep.
4. Open Statistics, Quality Control or Dataset Split to check the dataset. Preview the export before downloading it.

[Step-by-step guide in Turkish](docs/USAGE.tr.md)

### Upgrading from OpenLabel

New installations default to `%LOCALAPPDATA%\Labelvion`. An existing OpenLabel installation can be upgraded in place. The installer and backend use the legacy data directory when it contains the existing workspace and a new Labelvion database has not been created. The database filename, browser draft keys and legacy launchers remain compatible. Set `LABELVION_DATA_DIR` or `LABELVION_MODELS_DIR` for custom paths. Existing `OPENLABEL_DATA_DIR` and `OPENLABEL_MODELS_DIR` settings remain accepted. Before an upgrade, stop the app and back up the complete data directory and custom model directory if used.

## Ready-to-download models

| Model | Task | Weight license |
| --- | --- | --- |
| RT-DETR R18VD (INT8) | Object detection | Apache-2.0 |
| MobileSAM ViT-Tiny | Point- or box-prompted image segmentation | Apache-2.0 |
| SAM 2.1 Hiera Tiny (INT8) | Point- or box-prompted image segmentation | Apache-2.0 |
| MobileNetV3 Small (ImageNet-1K) | Image classification | Apache-2.0 |
| Multilingual MiniLMv2 XNLI (INT8) | Zero-shot text classification | MIT |
| Multilingual BERT NER (INT8) | Named entity span suggestions | AFL-3.0 |
| Multilingual DistilBERT Sentiment (INT8) | Sentiment classification | Apache-2.0 |

Select a model in Model Manager and confirm its download. You can also import a supported self-contained ONNX model from disk. [AI setup guide](docs/AI_GUIDE.md) · [Model sources and licenses](THIRD_PARTY_NOTICES.md)

## Offline use

Setup may require an internet connection. Dataset editing, quality checks, exports and inference with installed models run offline. Model downloads are optional, require confirmation and verify SHA-256. A cloud account, API key, and telemetry service are not required.

## Known limitations (`v1.0.0-beta.1`)

- Single-user, loopback-only application. It is unsuitable for shared or public network deployments.
- Annotated dataset ZIP import supports YOLO Detection and COCO Detection. Segmentation and ImageFolder are export formats. Text import accepts UTF-8 TXT and CSV.
- On clean Windows installations, ONNX Runtime requires **Microsoft Visual C++ Redistributable 2015–2022 (x64)**. `Install-AI-Runtime.cmd` checks for it and prompts before downloading and verifying the official Microsoft-signed installer.
- Catalog model downloads failed in a clean Windows Sandbox test. The cause remains unconfirmed. TLS and checksum verification are enforced.
- Custom model import checks supported operators and inputs. Accuracy and memory usage depend on the model and hardware.
- Physical network-off and clean-machine acceptance tests remain open. [Acceptance checklist](docs/MANUAL_ACCEPTANCE_TEST.tr.md)

## Project

[Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) · [Architecture](ARCHITECTURE.md) · [Roadmap](ROADMAP.md) · [Changelog](CHANGELOG.md)

Labelvion is licensed under the [MIT License](LICENSE). Dependencies and models retain their own licenses.
