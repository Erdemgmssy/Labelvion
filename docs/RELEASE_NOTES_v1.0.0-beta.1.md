# Labelvion v1.0.0-beta.1 Release Notes (Beta Pre-release)

Labelvion is a free, MIT-licensed, offline-first dataset annotation platform built for Windows (x64) with zero paid APIs, cloud accounts, telemetry, Docker, or WSL requirements.

## Highlights

- **Image Annotation:** Bounding box Object Detection (`B`), multi-vertex Polygon Segmentation (`P`), and Image Classification (`1`–`9`), backed by precision SVG zoom/pan, 55-step Undo/Redo, revision-checked autosave (`409 Conflict`), and IndexedDB draft recovery.
- **Text Annotation:** Text Classification, built-in Sentiment Analysis template (`Positive` / `Negative` / `Neutral` with Turkish display labels), and Span Annotation (NER) using exact 0-based Unicode code-point `[start, end)` offsets across Python and JavaScript.
- **Quality Control, Splitting & Exports:** 64-bit pHash near-duplicate image checks, text n-gram similarity, cross-split leakage alerts, class imbalance reports, deterministic seed-based Train/Val/Test splitting, YOLO/COCO Detection & Segmentation, ImageFolder/CSV Classification, formula-injection-safe Text CSV, and versioned Labelvion JSON v1.0 exports.
- **Optional Local AI Auto-Labeling (ONNX Runtime):**
  - Modular ONNX Runtime architecture with a bilingual Model Manager (`#/models`), 7 verified open-license ready-catalog models (`RT-DETR`, `MobileSAM`, `SAM 2.1`, `MobileNetV3`, `Multilingual MiniLM XNLI`, `mBERT NER`, `Multilingual Sentiment`), consent-gated SHA-256 downloads, and custom ONNX import with security validation.
  - Human-in-the-loop suggestion review: unapproved suggestions stay isolated from saved annotations and exports until explicitly approved, and stale-revision suggestions are blocked (`409 suggestion_stale`).
  - Mandatory CPU support plus optional Windows DirectML GPU acceleration (verified up to 32× faster on RT-DETR and 7.4× faster on MobileSAM on an NVIDIA GeForce RTX 4050 Laptop GPU) with automatic safe fallback to CPU.
- **Bilingual & Accessible UI:** Full Turkish and English localization, persistent Light and Dark themes, keyboard shortcuts, and double-click Windows install/start/stop/`Install-AI-Runtime.cmd` scripts (with Desktop/Start Menu shortcuts and automatic launcher delegation to the installed app) compatible with Windows PowerShell 5.1 and PowerShell 7+.

## Windows Package Checksum

- **File:** `Labelvion-windows-x64.zip` (`923,194` bytes, `85` files)
- **SHA-256:** `A7BAD3DE59EA04C18E8839F2588296E64AC4F007163F4C4CDD7EC807E2AE8965`

## Known Limitations

- Single-user local workstation workflow (`127.0.0.1`); not designed for multi-user or public network exposure.
- Model training is outside the scope of `v1.0.0-beta.1`.
- On clean Windows machines, ONNX Runtime requires **Microsoft Visual C++ Redistributable 2015–2022 (x64)**; `Install-AI-Runtime.cmd` checks for it and prompts before downloading the official Microsoft-signed installer.
- **Open investigation (Windows Sandbox):** In one clean Windows Sandbox test, AI catalog downloads failed (exact Sandbox-side cause not yet confirmed; host machine verified all 7 Hugging Face URLs redirect to `us.aws.cdn.hf.co` with HTTP 200). Safe diagnostic logging and distinct `model_download_tls_error` handling were added without disabling TLS or SHA-256 checks.
- Clean-machine Windows 10/11 physical network-off acceptance testing should be completed using [docs/MANUAL_ACCEPTANCE_TEST.tr.md](MANUAL_ACCEPTANCE_TEST.tr.md).
