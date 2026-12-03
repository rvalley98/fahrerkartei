# Komponenten Dritter

Die Mac- und Windows-App enthalten neben dem eigenen Code (siehe [LICENSE](LICENSE)) diese
Komponenten. Sie stehen unter ihren eigenen Lizenzen; die vollständigen Texte werden beim Bauen
gesammelt (`desktop/collect_licenses.py`) und liegen der App als „Lizenzen Dritter.txt“ bei.

| Komponente | Lizenz |
|---|---|
| Python (python-build-standalone bzw. python.org) | PSF License |
| pypdfium2 / PDFium | Apache-2.0 bzw. BSD-3-Clause |
| pi-heif (nur Lesen von HEIC, ohne den GPL-Encoder x265) | Python-Code BSD-3-Clause; Binärpaket insgesamt LGPL-3.0 wegen libheif/libde265 |
| libheif, libde265 (Teil von pi-heif, als eigene, austauschbare Bibliotheken) | LGPL-3.0 |
| FastAPI, Pydantic, openpyxl, Pillow, h11, anyio, httptools | MIT bzw. MIT-CMU |
| Starlette, Uvicorn, Jinja2, MarkupSafe, httpx, httpcore, idna, click, websockets | BSD-3-Clause |
| python-multipart | Apache-2.0 |
| certifi | MPL-2.0 |
| rumps (macOS) | BSD-3-Clause |
| pystray (Windows) | LGPL-3.0 – liegt als unveränderte, austauschbare .py-Dateien im Programmordner |
| PyInstaller-Bootloader | GPL-2.0 mit Ausnahme für gebündelte Programme |
| Ollama 0.40.17 (unverändert aus dem offiziellen Release, `desktop/fetch_ollama.py`) | MIT; enthält llama.cpp/ggml (MIT), Go-Laufzeit (BSD-3-Clause) u. a. – Texte liegen bei |
| NVIDIA CUDA 12-Laufzeitbibliotheken (Windows, Teil von Ollama) | NVIDIA CUDA Toolkit EULA (weitergabefähige Bestandteile) |
| Microsoft Visual C++-Laufzeit (Windows, Teil von Ollama) | Microsoft-Lizenz für weitergabefähigen Code |

Das Erkennungsmodell (qwen2.5vl, Apache-2.0) wird nicht mitgeliefert, sondern beim ersten Einrichten
aus der App heraus von ollama.com geladen.
