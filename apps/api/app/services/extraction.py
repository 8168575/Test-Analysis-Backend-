from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import fitz  # type: ignore[import-untyped]
import pytesseract  # type: ignore[import-untyped]
from PIL import Image

QUESTION_PATTERN = re.compile(r"(?m)^\s*(\d{1,4})[.)]\s+(.+?)(?=^\s*\d{1,4}[.)]\s+|\Z)", re.DOTALL)
OPTION_PATTERN = re.compile(r"(?m)^\s*([A-H])[.)]\s+(.+?)(?=^\s*[A-H][.)]\s+|\Z)", re.DOTALL)


def validate_file_signature(path: Path, content_type: str) -> None:
    header = path.read_bytes()[:16]
    valid = {
        "application/pdf": header.startswith(b"%PDF-"),
        "image/png": header.startswith(b"\x89PNG\r\n\x1a\n"),
        "image/jpeg": header.startswith(b"\xff\xd8\xff"),
    }
    if content_type not in valid or not valid[content_type]:
        raise ValueError("File signature does not match the declared content type")


def extract_text(path: Path, content_type: str, max_pages: int) -> tuple[str, list[dict[str, Any]]]:
    validate_file_signature(path, content_type)
    pages: list[dict[str, Any]] = []
    if content_type == "application/pdf":
        document = fitz.open(path)
        if document.page_count > max_pages:
            raise ValueError(f"PDF exceeds the {max_pages}-page limit")
        for index, page in enumerate(document):
            text = page.get_text("text").strip()
            method = "native"
            if len(text) < 30:
                pixmap = page.get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False)
                image = Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)
                text = pytesseract.image_to_string(image, lang="eng").strip()
                method = "ocr"
            pages.append({"page": index + 1, "text": text, "method": method})
    else:
        with Image.open(path) as image:
            image.verify()
        with Image.open(path) as image:
            text = pytesseract.image_to_string(image.convert("RGB"), lang="eng").strip()
        pages.append({"page": 1, "text": text, "method": "ocr"})
    return "\n\n".join(page["text"] for page in pages), pages


def parse_questions(raw_text: str) -> list[dict[str, Any]]:
    drafts: list[dict[str, Any]] = []
    for match in QUESTION_PATTERN.finditer(raw_text):
        number, block = match.groups()
        options = [
            {"id": option.group(1), "text": " ".join(option.group(2).split())}
            for option in OPTION_PATTERN.finditer(block)
        ]
        first_option = OPTION_PATTERN.search(block)
        text = block[: first_option.start()].strip() if first_option else block.strip()
        text = " ".join(text.split())
        confidence = 0.45
        if text.endswith(("?", ".")):
            confidence += 0.15
        if len(options) >= 2:
            confidence += 0.25
        if 10 <= len(text) <= 1000:
            confidence += 0.1
        drafts.append(
            {
                "source_number": int(number),
                "text": text,
                "options": options,
                "suggested_type": "mcq" if options else "subjective",
                "confidence": round(min(confidence, 0.95), 2),
                "needs_review": True,
            }
        )
    return drafts
