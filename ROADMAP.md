# Labelvion Roadmap

Labelvion is an open-source, MIT-licensed, local-first Windows dataset annotation platform for images and text.

## Current Release — `v1.0.0-beta.1`

- **Image Annotation:** Object Detection (bounding boxes), Polygon Segmentation, Image Classification, zoom/pan, keyboard shortcuts, Undo/Redo, revision-checked autosave, and local IndexedDB draft recovery.
- **Text Annotation:** Text Classification, built-in Sentiment Analysis template (`Positive` / `Negative` / `Neutral`), and Span Annotation (NER) using canonical 0-based Unicode code-point `[start, end)` offsets.
- **Dataset Management:** Safe YOLO/COCO Detection ZIP import, UTF-8 TXT/CSV text import, perceptual near-duplicate & cross-split leakage checks, class imbalance alerts, deterministic seed-based Train/Val/Test splitting, and exports (YOLO, COCO, ImageFolder, formula-safe CSV, versioned Labelvion JSON).
- **Optional Local AI (ONNX Runtime):** Bilingual Model Manager with 7 verified open-license ready models, consent-gated SHA-256 downloads, custom ONNX import, human-in-the-loop suggestion review, CPU support with safe GPU fallback, and a consent-gated `Install-AI-Runtime.cmd` helper with VC++ x64 verification.
- **Experience & Packaging:** English & Turkish UI, persistent Light & Dark themes, official Labelvion logo & icons, portable Windows x64 installer, Start Menu & Desktop shortcuts, and PowerShell 5.1/7+ compatibility.

## Known Beta Verification Items

- Investigating AI catalog model downloads inside clean Windows Sandbox environments (host redirects and SHA-256 checks pass; TLS diagnostic logging is included in `v1.0.0-beta.1`).
- End-to-end acceptance testing of automatic Microsoft Visual C++ Redistributable x64 installation on a clean Windows 10/11 machine.
- Physical network-off (OS-level disconnected) acceptance testing on a separate clean Windows machine.
- Expanded hardware verification for optional GPU execution providers (DirectML / CUDA).

## Potential Future Directions

*These items are ideas under consideration and do not have a committed release date.*

- Broader browser and screen-reader accessibility testing.
- Additional dataset import formats (e.g., segmentation ZIPs and pre-labeled text formats).
- Expanded optional local model adapters and community-contributed ONNX manifests.
- Cross-platform packaging exploration (Linux / macOS) after Windows `v1.0.0` stabilizes.
