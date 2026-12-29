from __future__ import annotations

import hashlib
import io
import os
import re
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image, ImageOps
from pillow_heif import register_heif_opener

from ..config import Settings

register_heif_opener()

ALLOWED_IMAGE_MIMES = {"image/jpeg", "image/png", "image/webp", "image/heic", "image/heif"}
ALLOWED_MIMES = ALLOWED_IMAGE_MIMES | {"application/pdf"}
BROWSER_IMAGE_MIMES = {"image/jpeg", "image/png", "image/webp"}

MAX_ORIGINAL_IMAGE_BYTES = 4 * 1024 * 1024
MAX_STORED_SIDE = 4000
LEGIBLE_SHORT_SIDE = 1500
MAX_WEBP_SIDE = 16_000
STORED_IMAGE_QUALITY = 90


class InvalidReceiptFile(ValueError):
    pass


def safe_filename(filename: str) -> str:
    name = Path(filename or "receipt").name
    name = re.sub(r"[^A-Za-z0-9._ -]", "_", name).strip(" .")
    return name[:180] or "receipt"


def sniff_mime(data: bytes, claimed: str | None, filename: str) -> str:
    if data.startswith(b"%PDF-"):
        return "application/pdf"
    try:
        with Image.open(io.BytesIO(data)) as image:
            fmt = (image.format or "").upper()
        mapping = {"JPEG": "image/jpeg", "PNG": "image/png", "WEBP": "image/webp", "HEIF": "image/heif", "HEIC": "image/heic"}
        if fmt in mapping:
            return mapping[fmt]
    except Exception:
        pass
    if claimed in ALLOWED_MIMES and Path(filename).suffix.lower() in {".heic", ".heif"}:
        return claimed
    raise InvalidReceiptFile("The file is not a supported image or PDF")


def save_receipt(settings: Settings, receipt_id: str, filename: str, data: bytes) -> tuple[str, str]:
    now = datetime.now(timezone.utc)
    folder = settings.receipts_dir / f"{now:%Y}" / f"{now:%m}" / receipt_id
    folder.mkdir(parents=True, exist_ok=True)
    clean_name = safe_filename(filename)
    destination = folder / clean_name
    fd, temporary = tempfile.mkstemp(prefix=".upload-", dir=folder)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, destination)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    return str(destination.resolve()), clean_name


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def receipt_image_for_storage(data: bytes, mime_type: str) -> tuple[bytes, str]:
    """Keep an image exactly as it was sent, unless it is very large or browsers can't show it."""
    browser_can_show = mime_type in BROWSER_IMAGE_MIMES
    if mime_type not in ALLOWED_IMAGE_MIMES or (browser_can_show and len(data) <= MAX_ORIGINAL_IMAGE_BYTES):
        return data, mime_type

    try:
        with Image.open(io.BytesIO(data)) as source:
            image = ImageOps.exif_transpose(source)
            if "A" in image.getbands() or "transparency" in image.info:
                image = image.convert("RGBA")
                background = Image.new("RGB", image.size, "white")
                background.paste(image, mask=image.getchannel("A"))
                image = background
            else:
                image = image.convert("RGB")
    except (OSError, ValueError) as exc:
        raise InvalidReceiptFile("Unable to read receipt image") from exc

    # A long, narrow receipt may stay longer, so that its text keeps enough width.
    long_side, short_side = max(image.size), min(image.size)
    legible_side = round(long_side * min(1, LEGIBLE_SHORT_SIDE / short_side))
    max_side = min(MAX_WEBP_SIDE, max(MAX_STORED_SIDE, legible_side))
    image.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
    output = io.BytesIO()
    image.save(output, format="WEBP", quality=STORED_IMAGE_QUALITY, method=4)
    stored = output.getvalue()
    if browser_can_show and len(stored) >= len(data):
        return data, mime_type
    return stored, "image/webp"


def prepare_visuals(settings: Settings, receipt_id: str, storage_path: str, mime_type: str) -> tuple[list[tuple[bytes, str]], str | None, int, str]:
    """Return model-ready page images, preview path, page count, and embedded PDF text."""
    source = Path(storage_path)
    preview = settings.previews_dir / f"{receipt_id}.jpg"
    pages: list[tuple[bytes, str]] = []
    extracted_text = ""

    if mime_type == "text/plain":
        extracted_text = source.read_text(encoding="utf-8", errors="replace")[:20_000]
        return pages, None, 1, extracted_text

    if mime_type == "application/pdf":
        with tempfile.TemporaryDirectory(prefix="receipt-pdf-") as tmp:
            prefix = Path(tmp) / "page"
            result = subprocess.run(
                ["pdftoppm", "-jpeg", "-r", "150", "-f", "1", "-l", str(settings.max_pdf_pages + 1), storage_path, str(prefix)],
                capture_output=True,
                check=False,
                timeout=90,
            )
            if result.returncode != 0:
                raise InvalidReceiptFile("Unable to render PDF")
            rendered = sorted(Path(tmp).glob("page-*.jpg"))
            if len(rendered) > settings.max_pdf_pages:
                raise InvalidReceiptFile(f"PDF exceeds {settings.max_pdf_pages} pages")
            if not rendered:
                raise InvalidReceiptFile("PDF has no renderable pages")
            for page in rendered:
                pages.append((page.read_bytes(), "image/jpeg"))
            preview.write_bytes(pages[0][0])
            text_result = subprocess.run(
                ["pdftotext", "-layout", storage_path, "-"], capture_output=True, check=False, timeout=30
            )
            if text_result.returncode == 0:
                extracted_text = text_result.stdout.decode("utf-8", errors="replace")[:20_000]
            return pages, str(preview.resolve()), len(rendered), extracted_text

    with Image.open(source) as image:
        image = ImageOps.exif_transpose(image).convert("RGB")
        image.thumbnail((2400, 2400))
        model_buffer = io.BytesIO()
        image.save(model_buffer, format="JPEG", quality=88, optimize=True)
        pages.append((model_buffer.getvalue(), "image/jpeg"))
        if mime_type in BROWSER_IMAGE_MIMES:
            # The web app shows the stored file itself, at full quality.
            return pages, None, 1, ""
        image.save(preview, format="JPEG", quality=88, optimize=True)
    return pages, str(preview.resolve()), 1, ""
