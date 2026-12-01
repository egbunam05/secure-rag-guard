"""ingest/extract.py - PDF text extraction + OCR fallback (Termux-friendly).

Priority:
  1. PyMuPDF direct text extraction      (pip install pymupdf)
  2. pytesseract OCR on rendered pages     (pkg install tesseract; pip install pytesseract)
  3. Plain-text passthrough for .txt/.md

Every extraction also returns a minimal provenance dict for the audit log.
"""
import os
import tempfile


def _import_fitz():
    try:
        import fitz  # PyMuPDF
        return fitz
    except ImportError:
        return None


def _import_pytesseract():
    try:
        import pytesseract
        return pytesseract
    except ImportError:
        return None


def extract_pdf_text(pdf_path: str) -> str:
    """Direct text layer extraction. Returns '' if unavailable or empty."""
    fitz = _import_fitz()
    if fitz is None:
        raise RuntimeError("PyMuPDF not installed - run: pip install pymupdf")
    doc = fitz.open(pdf_path)
    text = "\n".join(page.get_text() for page in doc)
    doc.close()
    return text


def ocr_pdf(pdf_path: str) -> str:
    """Render each page to PNG and OCR it. Needs tesseract + pymupdf."""
    fitz = _import_fitz()
    pytesseract = _import_pytesseract()
    if fitz is None or pytesseract is None:
        raise RuntimeError("OCR needs: pkg install tesseract && pip install pymupdf pytesseract")
    doc = fitz.open(pdf_path)
    parts = []
    with tempfile.TemporaryDirectory() as tmp:
        for i, page in enumerate(doc):
            pix = page.get_pixmap(dpi=200)
            img = os.path.join(tmp, f"page_{i}.png")
            pix.save(img)
            parts.append(pytesseract.image_to_string(img))
    doc.close()
    return "\n".join(parts)


def extract(pdf_path: str, min_chars: int = 50) -> dict:
    """Extract from a PDF: direct text first, OCR fallback if text layer is thin."""
    prov = {"path": pdf_path, "method": None}
    text = ""
    try:
        text = extract_pdf_text(pdf_path)
        if len(text.strip()) >= min_chars:
            prov["method"] = "pymupdf"
    except RuntimeError:
        pass
    if len(text.strip()) < min_chars:
        text = ocr_pdf(pdf_path)
        prov["method"] = "ocr"
    prov["n_chars"] = len(text)
    return {"text": text, "provenance": prov}


def extract_any(path: str) -> dict:
    """Dispatch by extension: .pdf -> extract(); anything else -> read as text."""
    if path.lower().endswith(".pdf"):
        return extract(path)
    with open(path, encoding="utf-8") as f:
        text = f.read()
    return {"text": text, "provenance": {"path": path, "method": "plain_text", "n_chars": len(text)}}


if __name__ == "__main__":
    import argparse, json
    ap = argparse.ArgumentParser()
    ap.add_argument("file")
    ap.add_argument("--audit", default="data/logs/extract_audit.jsonl")
    args = ap.parse_args()
    out = extract_any(args.file)
    os.makedirs(os.path.dirname(args.audit), exist_ok=True)
    with open(args.audit, "a", encoding="utf-8") as f:
        f.write(json.dumps(out["provenance"]) + "\n")
    print(out["text"][:500])
