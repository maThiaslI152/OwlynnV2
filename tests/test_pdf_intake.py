"""Tests for native in-process PDF intake (PyMuPDF)."""

from __future__ import annotations

import fitz

from src.pdf import intake


def _minimal_pdf_bytes(text: str = "Hello Owlynn PDF") -> bytes:
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), text)
    data = doc.tobytes()
    doc.close()
    return data


def _write_temp_pdf(tmp_path, text: str = "Hello Owlynn PDF") -> str:
    path = tmp_path / "sample.pdf"
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), text)
    doc.save(str(path))
    doc.close()
    return str(path)


def test_native_pdf_extraction_from_bytes():
    data = _minimal_pdf_bytes("Direct PDF bytes content")
    result = intake.extract_pdf_text_from_bytes(data)
    assert "Direct PDF bytes content" in result


def test_native_pdf_extraction_from_path(tmp_path):
    path = _write_temp_pdf(tmp_path, "Direct PDF file content")
    result = intake.extract_pdf_text_from_path(path)
    assert "Direct PDF file content" in result


def test_native_pdf_extraction_with_page_markers(tmp_path):
    path = tmp_path / "multi_page.pdf"
    doc = fitz.open()
    page1 = doc.new_page()
    page1.insert_text((72, 72), "Page 1 Content")
    page2 = doc.new_page()
    page2.insert_text((72, 72), "Page 2 Content")
    doc.save(str(path))
    doc.close()

    result = intake.extract_pdf_text_from_path(str(path), page_markers=True)
    assert "--- Page 1 ---" in result
    assert "Page 1 Content" in result
    assert "--- Page 2 ---" in result
    assert "Page 2 Content" in result
