import io
import random
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from receipt_ledger.api import startup
from receipt_ledger.config import get_settings
from receipt_ledger.database import SessionLocal
from receipt_ledger.models import IngestionStatus
from receipt_ledger.services.ingestion import ingest_bytes
from receipt_ledger.services.storage import (
    MAX_ORIGINAL_IMAGE_BYTES,
    prepare_visuals,
    receipt_image_for_storage,
    sha256_bytes,
)


def test_receipt_photo_is_stored_exactly_as_sent() -> None:
    image = Image.new("RGB", (1200, 2000), "white")
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=22)
    for index in range(65):
        draw.text(
            (40, 30 + index * 28),
            f"ITEM {index:02d}  1 x {index + 1}.50  TOTAL {index + 1}.50",
            font=font,
            fill="black",
        )
    upload = io.BytesIO()
    image.save(upload, format="JPEG", quality=94)
    original = upload.getvalue()

    startup()
    with SessionLocal() as db:
        ingestion = ingest_bytes(
            db,
            get_settings(),
            data=original,
            filename="detailed-receipt.jpg",
            claimed_mime="image/jpeg",
            source="web",
            external_id="compressed-receipt",
        )
        stored = Path(ingestion.receipt.storage_path).read_bytes()
        assert ingestion.receipt.sha256 == sha256_bytes(original)
        assert stored == original
        assert ingestion.receipt.mime_type == "image/jpeg"
        assert ingestion.receipt.original_filename == "detailed-receipt.jpg"
        assert ingestion.receipt.size_bytes == len(stored)
        pages, preview_path, page_count, _text = prepare_visuals(
            get_settings(),
            ingestion.receipt_id,
            ingestion.receipt.storage_path,
            ingestion.receipt.mime_type,
        )
        assert page_count == 1
        assert pages[0][1] == "image/jpeg"
        assert preview_path is None
        assert not (get_settings().previews_dir / f"{ingestion.receipt_id}.jpg").exists()
        duplicate = ingest_bytes(
            db,
            get_settings(),
            data=original,
            filename="another-name.jpg",
            claimed_mime="image/jpeg",
            source="web",
            external_id="compressed-receipt-duplicate",
        )
        assert duplicate.status == IngestionStatus.duplicate
        assert duplicate.receipt_id == ingestion.receipt_id


def test_pdf_bytes_are_not_changed() -> None:
    data = b"%PDF-1.4\n"
    assert receipt_image_for_storage(data, "application/pdf") == (data, "application/pdf")


def noisy_image(width: int, height: int) -> Image.Image:
    """Noise barely compresses, so the file is as large as a photo of that size can get."""
    return Image.frombytes("RGB", (width, height), random.Random(1).randbytes(width * height * 3))


def encoded(image: Image.Image, image_format: str, **options: object) -> bytes:
    output = io.BytesIO()
    image.save(output, format=image_format, **options)
    return output.getvalue()


def test_very_large_photo_is_reduced_but_stays_detailed() -> None:
    original = encoded(noisy_image(4800, 3000), "JPEG", quality=92)
    assert len(original) > MAX_ORIGINAL_IMAGE_BYTES

    stored, mime_type = receipt_image_for_storage(original, "image/jpeg")

    assert mime_type == "image/webp"
    assert len(stored) < len(original)
    with Image.open(io.BytesIO(stored)) as reduced:
        assert reduced.size == (4000, 2500)


def test_large_narrow_receipt_keeps_its_text_width() -> None:
    original = encoded(noisy_image(1000, 6000), "PNG")
    assert len(original) > MAX_ORIGINAL_IMAGE_BYTES

    stored, mime_type = receipt_image_for_storage(original, "image/png")

    assert mime_type == "image/webp"
    with Image.open(io.BytesIO(stored)) as reduced:
        assert reduced.size == (1000, 6000)


def test_iphone_photo_becomes_an_image_browsers_can_show() -> None:
    original = encoded(Image.new("RGB", (300, 400), "white"), "HEIF")

    stored, mime_type = receipt_image_for_storage(original, "image/heif")

    assert mime_type == "image/webp"
    with Image.open(io.BytesIO(stored)) as converted:
        assert converted.size == (300, 400)
