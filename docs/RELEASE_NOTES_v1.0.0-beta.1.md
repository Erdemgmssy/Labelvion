# Labelvion v1.0.0-beta.1

Labelvion is an MIT-licensed Windows x64 application for annotating image and text datasets on a local workstation. This is a beta pre-release.

## What’s included

- **Image annotation.** Draw object detection boxes and segmentation polygons, or assign a class to an image. The editor includes zoom, keyboard shortcuts, undo and redo, revision-checked autosave, and local drafts.
- **Text annotation.** Import UTF-8 TXT or CSV for text classification, sentiment labeling, or named entity recognition. Span annotations use Unicode code-point offsets.
- **Dataset review and export.** Inspect class balance, near duplicates and split leakage. Preview repeatable training, validation and test splits. Export to YOLO, COCO, ImageFolder, text CSV or versioned Labelvion JSON as supported by each task.
- **Optional local AI.** The Model Manager lists seven downloadable models. Review suggestions in the editor and approve the ones you want to save as annotations. ONNX Runtime uses CPU by default, with optional hardware acceleration on compatible systems. [AI guide](AI_GUIDE.md)
- **Windows installation.** Start, stop and update with the included launchers. Existing OpenLabel launchers and data paths remain supported. The interface is available in English and Turkish, with light and dark themes. [Installation instructions](../README.md#install-on-windows)

## Windows package

Extract `Labelvion-windows-x64.zip` and run `Install-Labelvion.cmd`. Compare the ZIP’s SHA-256 value with the matching line in the `SHA256SUMS.txt` distributed alongside it. Initial setup may require internet access to fetch the pinned Python and SQLite runtimes and Python packages. AI runtime and model weights are optional downloads.

## Local verification

- Backend pytest passed 107 tests with the optional ONNX Runtime installed. Frontend Vitest passed 44 tests, and the TypeScript check and Vite production build passed.
- Launcher path and installer recovery suites passed under Windows PowerShell 5.1 and PowerShell 7.
- `pip check` passed. `pip-audit` and `npm audit` reported zero known vulnerabilities for the environments checked.

## Known limitations

- The app runs on a single-user workstation at `127.0.0.1`. A shared server, hosted deployment and model training are outside the scope of this beta.
- Annotated dataset ZIP import supports YOLO Detection and COCO Detection. Text import supports UTF-8 TXT and CSV.
- Clean Windows machines may need the Microsoft Visual C++ Redistributable 2015–2022 (x64) for ONNX Runtime. The AI runtime installer checks for it and prompts before downloading it.
- Catalog downloads failed in a clean Windows Sandbox test. The cause is still unconfirmed. TLS and SHA-256 verification are enforced.
- Clean Windows 10/11 acceptance with the system network disabled and validation of all seven catalog models on clean machines remain pending. Local automated tests do not establish hardware-acceleration performance. [Acceptance checklist](MANUAL_ACCEPTANCE_TEST.tr.md)
