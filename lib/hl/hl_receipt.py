"""hl_receipt — OCR helpers and image archival for receipt ingestion.

Wraps :mod:`pytesseract` (optional) for text extraction from receipt
image files, and provides slug/archive helpers used by the CLI and
web-API entry points.  The actual parsing of OCR text lives in
:mod:`hl.hl_receipt_parse`.

The OCR backend is imported lazily so that the rest of the receipt
machinery (parser, CLI, tests) works without ``pytesseract`` /
``Pillow`` installed.  Callers receive :class:`OCRUnavailableError`
when the dependency is missing.
"""
from __future__ import annotations

import logging
import os
import re
import shutil
import tempfile
from datetime import date as _date
from typing import Optional

logger = logging.getLogger(__name__)

__all__ = [
    "OCRUnavailableError",
    "extract_text",
    "slugify_merchant",
    "save_receipt_image",
    "RECEIPTS_SUBDIR",
    "SUPPORTED_EXTENSIONS",
]

RECEIPTS_SUBDIR = "data/receipts"
SUPPORTED_EXTENSIONS = (
    ".jpg", ".jpeg", ".png", ".pdf", ".tif", ".tiff", ".bmp", ".webp",
)


class OCRUnavailableError(RuntimeError):
    """Raised when pytesseract/Pillow are not importable."""


def extract_text(image_path: str) -> str:
    """OCR ``image_path`` via pytesseract, returning extracted text.

    Raises :class:`OCRUnavailableError` if pytesseract or Pillow are
    not installed, :class:`FileNotFoundError` if the path is missing,
    or :class:`OSError` for other I/O failures.
    """
    if not os.path.isfile(image_path):
        raise FileNotFoundError(image_path)
    try:
        import pytesseract  # type: ignore
        from PIL import Image  # type: ignore
    except ImportError as exc:
        raise OCRUnavailableError(
            "OCR backend not installed. Install with: "
            "pip install pytesseract Pillow "
            "(and apt install tesseract-ocr)"
        ) from exc

    ext = os.path.splitext(image_path)[1].lower()
    try:
        if ext == ".pdf":
            # pytesseract handles PDF via tesseract directly when available;
            # fall back to a clear error otherwise.
            try:
                return pytesseract.image_to_string(image_path) or ""
            except (pytesseract.TesseractError, OSError) as exc:
                raise OSError(
                    f"PDF OCR failed for {image_path}: {exc}. "
                    "Install pdf2image + poppler for richer PDF support."
                ) from exc
        with Image.open(image_path) as img:
            return pytesseract.image_to_string(img) or ""
    except (OSError, ValueError) as exc:
        raise OSError(f"OCR failed for {image_path}: {exc}") from exc


def slugify_merchant(name: str) -> str:
    """Return a filesystem-safe slug derived from a merchant string.

    Empty input yields ``"receipt"``.  Output is lowercase, contains
    only ``[a-z0-9-]``, has no leading/trailing dashes, and is at
    most 40 characters long.
    """
    if not name:
        return "receipt"
    s = re.sub(r"[^A-Za-z0-9]+", "-", name).strip("-").lower()
    s = s[:40].rstrip("-")
    return s or "receipt"


def _atomic_copy(src: str, dest: str) -> None:
    """Copy ``src`` to ``dest`` atomically (temp file + rename)."""
    dest_dir = os.path.dirname(os.path.abspath(dest)) or "."
    os.makedirs(dest_dir, exist_ok=True)
    tmp = tempfile.NamedTemporaryFile(
        dir=dest_dir, delete=False, suffix=".tmp",
    )
    try:
        with open(src, "rb") as fsrc:
            shutil.copyfileobj(fsrc, tmp)
        tmp.flush()
        os.fsync(tmp.fileno())
        tmp.close()
        os.rename(tmp.name, dest)
    except BaseException:
        tmp.close()
        try:
            os.unlink(tmp.name)
        except OSError:
            pass
        raise


def _journal_dir(journal_root: str) -> str:
    """Return the directory containing the user's journal tree."""
    if os.path.isdir(journal_root):
        return os.path.abspath(journal_root)
    return os.path.dirname(os.path.abspath(journal_root)) or "."


def save_receipt_image(
    src_path: str,
    journal_root: str,
    txn_date: Optional[_date],
    merchant: str,
) -> tuple[str, str]:
    """Archive ``src_path`` under ``data/receipts/<YYYY>/`` and return
    ``(absolute_path, relative_filename)``.

    ``relative_filename`` is the path relative to the journal root
    (e.g. ``data/receipts/2026/2026-04-30-walmart.jpg``); it is the
    value stored on the transaction's ``receipt:`` tag.

    A counter suffix is appended if a destination filename already
    exists.  Raises :class:`OSError` on copy failure.
    """
    if not os.path.isfile(src_path):
        raise FileNotFoundError(src_path)
    d = txn_date or _date.today()
    slug = slugify_merchant(merchant)
    ext = os.path.splitext(src_path)[1].lower() or ".jpg"
    if ext not in SUPPORTED_EXTENSIONS:
        ext = ".jpg"

    base_dir = _journal_dir(journal_root)
    year_dir = os.path.join(base_dir, RECEIPTS_SUBDIR, f"{d.year:04d}")
    os.makedirs(year_dir, exist_ok=True)

    iso = d.isoformat()
    name = f"{iso}-{slug}{ext}"
    dest = os.path.join(year_dir, name)
    counter = 2
    while os.path.exists(dest):
        name = f"{iso}-{slug}-{counter}{ext}"
        dest = os.path.join(year_dir, name)
        counter += 1
        if counter > 999:
            raise OSError(
                f"Too many existing receipts for {iso}-{slug}"
            )

    _atomic_copy(src_path, dest)
    rel = os.path.relpath(dest, base_dir)
    return dest, rel
