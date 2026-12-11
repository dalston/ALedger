"""receipts — EXPERIMENTAL receipt storage + OCR entry.

OCR heuristics in receipts.ocr; storage/CLI in receipts.cli
(`aledger receipt add|list`). Files live under
organizations/<id>/receipts/YYYY/, hash-deduped; journal entries
are created only on explicit --yes, tagged tag:receipt.
"""
from .ocr import (ReceiptData, ReceiptError, ocr_receipt,
                  parse_receipt_text, run_ocr, tesseract_available)

__all__ = ["ReceiptData", "ReceiptError", "ocr_receipt",
           "parse_receipt_text", "run_ocr", "tesseract_available"]
