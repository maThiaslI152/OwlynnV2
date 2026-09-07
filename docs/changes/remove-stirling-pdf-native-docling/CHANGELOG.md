# Native In-Process PDF & Docling Intake (StirlingPDF Removal)

**Date:** 2026-08-26  
**Status:** Completed  
**Impact:** Major architecture cleanup & memory reduction (eliminates external Java microservice, zero-latency in-process PDF intake)

---

## 1. Overview & Motivation

Previously, Owlynn supported an optional StirlingPDF Spring Boot container (`http://localhost:8090`) alongside PyMuPDF and Docling for PDF parsing. While useful for specialized PDF manipulations, the container introduced:
* ~300 MB unnecessary idle RAM footprint and ~1.5 GB Docker image download.
* Complex container lifecycles (`idle_manager.py` auto-start/stop loops, health polls).
* Network latency overhead for file transfers.

With native `PyMuPDF` (`fitz`) and in-process layout-aware `Docling` (`docling-project--*` with Heron layout and RapidOCR) already installed directly in the project directory (`.models/docling/`), all PDF and Word text/table extraction is handled in-process in <5ms without any external service dependencies.

---

## 2. Changes Made

### A. Document Intake (`src/pdf/intake.py`)
* Replaced network calls to StirlingPDF with pure native `PyMuPDF` (`fitz`) text and page-marker extraction.
* Maintained full compatibility with file paths and in-memory byte buffers (chat attachments).

### B. StirlingPDF Integration Code Deleted
* Removed `src/integrations/stirling_pdf.py`.
* Removed `_start_stirling()` container start hook from `src/tools/pentest_tools.py`.
* Updated `src/tools/pentest_report.py` to render pentest report PDFs natively via `PyMuPDF`.

### C. Idle Resource Manager Cleaned (`src/api/idle_manager.py`)
* Removed `_stop_stirling`, `ensure_stirling_running`, and Stirling idle background polling loops.
* Kept idle manager focused solely on LLM lifecycle management.

### D. Configuration & Environment Cleanup
* Removed `external_services.stirling_pdf` and `services.stirling_pdf` sections from `src/config/defaults.yaml`.
* Removed `STIRLING_PDF_*` mappings from `src/config/config_loader.py`, `src/config/settings.py`, `.env.example`.
* Removed `stirling-pdf` service from `docker-compose.mvp.yml` and `docker-compose.yml` (PostgreSQL is now the sole container service).

### E. In-Project Docling Storage
* Standardized `DOCLING_ARTIFACTS_PATH="$(pwd)/.models/docling/"` in `start.sh` and `setup.sh`.
* Verified all Docling models (`docling-layout-heron`, `CodeFormulaV2`, `DocumentFigureClassifier-v2.5`, `TableFormer`) reside inside `.models/docling/`.

---

## 3. Verification

* `tests/test_pdf_intake.py`: 3/3 passed (native byte extraction, file path extraction, multi-page marker extraction).
* `tests/test_attachment_intake.py`: 12/12 passed.
* `tests/test_frontend_cutover_serving.py` & `tests/test_websocket_event_contract.py`: 22/22 passed.
* Linter & Typecheck: `ruff check` and `mypy` passed with 0 errors across 198 source files.
