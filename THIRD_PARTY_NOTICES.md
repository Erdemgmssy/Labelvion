# Third-Party Software Notices

OpenLabel itself is licensed under the [MIT License](LICENSE). OpenLabel’s MIT license does not replace the licenses of third-party runtimes and libraries used to build or run the application.

The lists below reflect the locked dependencies in `backend/requirements/windows-x64.txt` and `frontend/package-lock.json` as of Stage 6.6. When distributing binaries or bundled runtimes, include the corresponding upstream license and notice files from each package (including OpenCV’s `LICENSE.txt` and `LICENSE-3RD-PARTY.txt`, Python’s `LICENSE.txt`, and NumPy’s bundled notices).

## Runtimes

| Component | Version | License | Upstream Reference |
| --- | --- | --- | --- |
| Python (Windows x64) | 3.13.17 | PSF License Agreement (PSF-2.0) | https://docs.python.org/3/license.html |
| SQLite (`sqlite3.dll`) | 3.55.0 | Public Domain | https://www.sqlite.org/copyright.html |
| Node.js (build/dev only) | 24.24.0 | MIT (with bundled third-party components) | https://github.com/nodejs/node/blob/main/LICENSE |

## Backend Runtime Dependencies (`backend/requirements/windows-x64.txt`)

| Package | Version | License (Package Metadata) |
| --- | --- | --- |
| `annotated-doc` | 0.0.7 | MIT |
| `annotated-types` | 0.9.0 | MIT |
| `anyio` | 4.16.0 | MIT |
| `click` | 8.5.1 | BSD-3-Clause |
| `colorama` | 0.4.6 | BSD-3-Clause |
| `fastapi` | 0.170.2 | MIT |
| `h11` | 0.16.0 | MIT |
| `idna` | 3.22 | BSD-3-Clause |
| `numpy` | 2.6.0 | BSD-3-Clause AND 0BSD AND MIT AND CC0-1.0 |
| `opencv-python-headless` | 5.1.0.95 | Apache-2.0 (see bundled `LICENSE-3RD-PARTY.txt`) |
| `opentelemetry-api` | 1.46.2 | Apache-2.0 (transitive FastAPI dependency; no telemetry configured) |
| `pydantic` | 2.14.4 | MIT |
| `pydantic-core` | 2.50.5 | MIT |
| `python-multipart` | 0.0.37 | Apache-2.0 |
| `PyYAML` | 6.0.3 | MIT |
| `starlette` | 1.11.2 | BSD-3-Clause |
| `typing-extensions` | 4.16.0 | PSF-2.0 |
| `typing-inspection` | 0.4.5 | MIT |
| `uvicorn` | 0.58.0 | BSD-3-Clause |

## Frontend Runtime Dependencies (`frontend/package.json`)

| Package | Version | License |
| --- | --- | --- |
| `react` | 19.3.1 | MIT |
| `react-dom` | 19.3.1 | MIT |
| `scheduler` (transitive) | 0.27.x | MIT |

## Development & Test Tools (Not Bundled in Production Runtime)

- **Python dev/test (`backend/requirements/dev-windows-x64.txt`):** `pytest` (MIT), `httpx` (BSD-3-Clause), `httpcore` (BSD-3-Clause), `certifi` (MPL-2.0), `pluggy` (MIT), `iniconfig` (MIT), `packaging` (Apache-2.0 / BSD-2-Clause), `Pygments` (BSD-2-Clause).
- **Frontend build/test (`frontend/package-lock.json`):** `typescript` (Apache-2.0), `vite` (MIT), `@vitejs/plugin-react` (MIT), `vitest` (MIT), `@types/react` / `@types/react-dom` (MIT), and their transitive dev dependencies (Apache-2.0, BSD-3-Clause, ISC, MIT, MPL-2.0).
- **External verification tools (separate environment, never installed by OpenLabel):** `supervision` (MIT) and `pycocotools` (FreeBSD / BSD-2-Clause).
