"""
Unified native PDF text intake — in-process PyMuPDF (fitz) extraction.
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)


def _extract_with_pymupdf_path(path: str, *, page_markers: bool) -> str:
    import fitz

    doc = fitz.open(path)
    try:
        if page_markers:
            parts: list[str] = []
            for i, page in enumerate(doc):
                parts.append(f"--- Page {i + 1} ---\n{page.get_text()}\n")
            return "".join(parts)
        return "\n\n".join(page.get_text() for page in doc)
    finally:
        doc.close()


def _extract_with_pymupdf_bytes(data: bytes, *, page_markers: bool = False) -> str:
    import fitz

    doc = fitz.open(stream=data, filetype="pdf")
    try:
        if page_markers:
            parts: list[str] = []
            for i, page in enumerate(doc):
                parts.append(f"--- Page {i + 1} ---\n{page.get_text()}\n")
            return "".join(parts)
        return "\n\n".join(page.get_text() for page in doc)
    finally:
        doc.close()


def extract_pdf_text_from_path(path: str, *, page_markers: bool = False) -> str:
    """Extract text from a PDF file on disk using native PyMuPDF."""
    return _extract_with_pymupdf_path(path, page_markers=page_markers)


def extract_pdf_text_from_bytes(
    data: bytes, *, filename: str = "upload.pdf", page_markers: bool = False
) -> str:
    """Extract text from PDF bytes (chat attachments) using native PyMuPDF."""
    return _extract_with_pymupdf_bytes(data, page_markers=page_markers)
