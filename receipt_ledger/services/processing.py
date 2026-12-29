from __future__ import annotations

import logging
import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from ..config import Settings
from ..models import (
    AppSetting,
    AuditEvent,
    Category,
    Expense,
    ExpenseScope,
    GmailMessageImport,
    GmailSenderRule,
    Ingestion,
    IngestionStatus,
    MerchantRule,
    PaymentMethod,
    OccurrenceStatus,
    RecurringOccurrence,
)
from ..schemas import ReceiptExtraction
from .codex_cli import CodexInvocationError
from .documents import move_occurrence_documents
from .extraction import ProviderNotConfigured, build_prompt, provider_for
from .fx import get_eur_rate
from .ingestion import ensure_ingestion_documents
from .storage import InvalidReceiptFile, prepare_visuals

logger = logging.getLogger(__name__)

RECEIPT_AGE_REVIEW_DAYS = 14


def normalize_merchant(value: str | None) -> str | None:
    if not value:
        return None
    normalized = re.sub(r"[^a-z0-9]+", " ", value.lower()).strip()
    suffixes = {"ltd", "limited", "inc", "llc", "plc", "gmbh", "sa", "srl"}
    tokens = [token for token in normalized.split() if token not in suffixes]
    return " ".join(tokens)[:180] or normalized[:180]


def parse_decimal(value: str | None) -> Decimal | None:
    if not value:
        return None
    text = re.sub(r"[^0-9,.-]", "", value.strip())
    if not text:
        return None
    if "," in text and "." in text:
        if text.rfind(",") > text.rfind("."):
            text = text.replace(".", "").replace(",", ".")
        else:
            text = text.replace(",", "")
    elif "," in text:
        tail = text.rsplit(",", 1)[-1]
        text = text.replace(",", ".") if len(tail) in {1, 2} else text.replace(",", "")
    try:
        return abs(Decimal(text))
    except InvalidOperation:
        return None


def parse_date(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


def local_received_date(received_at: datetime, timezone_name: str) -> date:
    """Calendar day on which the receipt arrived, where the user lives."""
    if not received_at.tzinfo:  # SQLite returns UTC times without their zone
        received_at = received_at.replace(tzinfo=timezone.utc)
    return received_at.astimezone(ZoneInfo(timezone_name)).date()


def receipt_is_older_than_review_window(
    expense_date: date | None,
    received_at: datetime,
) -> bool:
    """Flag dates before the 14-day upload window using calendar days."""
    if expense_date is None:
        return False
    oldest_unflagged_date = received_at.date() - timedelta(
        days=RECEIPT_AGE_REVIEW_DAYS,
    )
    return expense_date < oldest_unflagged_date


def get_setting(db: Session, key: str, default: str = "") -> str:
    item = db.get(AppSetting, key)
    return item.value if item else default


def _default_payment(db: Session) -> PaymentMethod | None:
    return db.scalar(select(PaymentMethod).where(PaymentMethod.is_default.is_(True), PaymentMethod.archived.is_(False))) or db.scalar(
        select(PaymentMethod).where(PaymentMethod.archived.is_(False)).limit(1)
    )


def _payment_from_extraction(db: Session, extracted: ReceiptExtraction) -> PaymentMethod | None:
    if extracted.payment_last_four:
        match = db.scalar(
            select(PaymentMethod).where(
                PaymentMethod.last_four == extracted.payment_last_four[-4:], PaymentMethod.archived.is_(False)
            )
        )
        if match:
            return match
    if extracted.payment_method_text:
        needle = extracted.payment_method_text.lower().strip()
        methods = db.scalars(select(PaymentMethod).where(PaymentMethod.archived.is_(False))).all()
        for method in methods:
            if method.name.lower() in needle or needle in method.name.lower():
                return method
    return _default_payment(db)


def process_ingestion(db: Session, settings: Settings, ingestion_id: str) -> Ingestion:
    ingestion = db.get(Ingestion, ingestion_id)
    if not ingestion or ingestion.status not in {IngestionStatus.queued, IngestionStatus.processing}:
        return ingestion

    ingestion.status = IngestionStatus.processing
    ingestion.attempts += 1
    ingestion.provider = settings.ai_provider
    ingestion.model = settings.ai_model
    ingestion.error_code = None
    ingestion.error_message = None
    ingestion.ready_at = None
    ingestion.reprocess_requested = False
    db.commit()

    try:
        documents = ensure_ingestion_documents(db, ingestion)
        if not documents:
            raise InvalidReceiptFile("Receipt has no stored documents")
        images: list[tuple[bytes, str]] = []
        captions: list[str] = []
        embedded_sections: list[str] = []
        total_pages = 0
        for index, document in enumerate(documents, start=1):
            receipt = document.receipt
            document_images, preview_path, page_count, embedded_text = prepare_visuals(
                settings,
                receipt.id,
                receipt.storage_path,
                receipt.mime_type,
            )
            total_pages += page_count
            if total_pages > settings.max_receipt_total_pages:
                raise InvalidReceiptFile(
                    "Combined receipt documents exceed "
                    f"{settings.max_receipt_total_pages} rendered pages"
                )
            receipt.preview_path = preview_path
            receipt.page_count = page_count
            images.extend(document_images)
            if document.caption:
                captions.append(f"Document {index}: {document.caption.strip()}")
            if embedded_text:
                embedded_sections.append(f"Document {index}:\n{embedded_text.strip()}")
        categories = db.scalars(select(Category).where(Category.archived.is_(False))).all()
        prompt_categories = [(item.code, item.name, item.scope.value) for item in categories]
        combined_caption = "\n".join(captions) or ingestion.caption
        combined_text = "\n\n".join(embedded_sections)
        prompt = build_prompt(
            prompt_categories,
            combined_caption,
            combined_text,
            local_received_date(ingestion.received_at, settings.timezone),
        )
        logger.info(
            "Processing ingestion %s with %d document(s), %d rendered page(s), "
            "and %d model attachment(s)",
            ingestion.id,
            len(documents),
            total_pages,
            len(images),
        )
        extracted = provider_for(settings).extract(prompt, images)
        ingestion.raw_extraction = extracted.model_dump(mode="json")
        _create_expense(db, settings, ingestion, extracted, categories)
    except ProviderNotConfigured as exc:
        logger.warning("AI provider is not configured; creating manual-review expense")
        ingestion.error_code = "ai_not_configured"
        ingestion.error_message = str(exc)
        _create_expense(db, settings, ingestion, ReceiptExtraction(
            expense_date=None,
            merchant=None,
            original_amount=None,
            original_currency=None,
            category_code=None,
            scope="unknown",
            memo=ingestion.caption,
            confidence=0,
        ), [])
    except InvalidReceiptFile as exc:
        logger.warning(
            "Receipt document validation failed for ingestion %s: %s",
            ingestion.id,
            exc,
        )
        ingestion.status = IngestionStatus.failed
        ingestion.error_code = "invalid_document"
        ingestion.error_message = str(exc)
        ingestion.processed_at = datetime.now(timezone.utc)
        db.commit()
    except CodexInvocationError as exc:
        logger.error("Codex processing failed for ingestion %s: %s", ingestion.id, exc)
        _record_retryable_failure(db, ingestion, "codex_invocation_error", str(exc))
    except Exception as exc:  # worker boundary: retain the job and a sanitized error
        logger.exception("Receipt processing failed for ingestion %s", ingestion.id)
        _record_retryable_failure(db, ingestion, "processing_error", str(exc))
    db.refresh(ingestion)
    if ingestion.reprocess_requested and ingestion.status != IngestionStatus.failed:
        ingestion.reprocess_requested = False
        ingestion.status = IngestionStatus.queued
        ingestion.ready_at = datetime.now(timezone.utc) + timedelta(seconds=3)
        ingestion.processed_at = None
        db.commit()
        db.refresh(ingestion)
    return ingestion


def _record_retryable_failure(
    db: Session,
    ingestion: Ingestion,
    error_code: str,
    error_message: str,
) -> None:
    ingestion.error_code = error_code
    ingestion.error_message = error_message[:500]
    if ingestion.attempts >= 3:
        ingestion.status = IngestionStatus.failed
        ingestion.processed_at = datetime.now(timezone.utc)
    else:
        ingestion.status = IngestionStatus.queued
    db.commit()


def _create_expense(
    db: Session,
    settings: Settings,
    ingestion: Ingestion,
    extracted: ReceiptExtraction,
    categories: list[Category],
) -> None:
    merchant = extracted.merchant.strip()[:180] if extracted.merchant else None
    merchant_normalized = normalize_merchant(merchant)
    amount_original = parse_decimal(extracted.original_amount)
    expense_date = parse_date(extracted.expense_date)
    currency = extracted.original_currency.upper() if extracted.original_currency else None
    category = next((item for item in categories if item.code == extracted.category_code), None)
    payment = _payment_from_extraction(db, extracted)
    try:
        scope = ExpenseScope(extracted.scope)
    except ValueError:
        scope = ExpenseScope.unknown

    rule = None
    categorization_source = "ai"
    category_reason = extracted.category_reason
    if merchant_normalized:
        rule = db.scalar(
            select(MerchantRule).where(
                MerchantRule.merchant_normalized == merchant_normalized, MerchantRule.enabled.is_(True)
            )
        )
    if rule:
        categorization_source = "merchant_rule"
        category_reason = f"Matched the enabled merchant rule for {rule.merchant_display}."
        if rule.category_id:
            category = db.get(Category, rule.category_id)
        if rule.payment_method_id:
            payment = db.get(PaymentMethod, rule.payment_method_id)
        if rule.scope:
            scope = rule.scope

    if ingestion.gmail_message_import_id:
        gmail_import = db.get(GmailMessageImport, ingestion.gmail_message_import_id)
        sender_rule = (
            db.get(GmailSenderRule, gmail_import.sender_rule_id)
            if gmail_import
            else None
        )
        if sender_rule:
            if sender_rule.category_id:
                category = db.get(Category, sender_rule.category_id)
            if sender_rule.scope:
                scope = sender_rule.scope
            if sender_rule.category_id or sender_rule.scope:
                categorization_source = "gmail_sender_rule"
                category_reason = f"Matched Gmail sender rule for {sender_rule.sender_address}."

    normalized_amount = None
    conversion_rate = None
    fx_date = None
    if amount_original is not None and currency and expense_date:
        conversion_rate, fx_date = get_eur_rate(db, currency, expense_date)
        if conversion_rate is not None:
            normalized_amount = (amount_original * conversion_rate).quantize(Decimal("0.01"))

    threshold = float(get_setting(db, "confidence_threshold", str(settings.confidence_threshold)))
    review_mode = get_setting(db, "review_mode", "uncertain")
    required_complete = all([expense_date, merchant, amount_original is not None, currency, category, normalized_amount is not None])
    if review_mode == "always":
        status = IngestionStatus.needs_review
    elif review_mode == "never" and required_complete:
        status = IngestionStatus.accepted
    else:
        status = IngestionStatus.accepted if required_complete and extracted.confidence >= threshold else IngestionStatus.needs_review

    if receipt_is_older_than_review_window(expense_date, ingestion.received_at):
        status = IngestionStatus.needs_review

    existing_expense = db.get(Expense, ingestion.expense_id) if ingestion.expense_id else None
    duplicate_match = None
    if (
        not existing_expense
        and expense_date
        and merchant_normalized
        and amount_original is not None
        and currency
    ):
        duplicate_match = db.scalar(
            select(Expense).where(
                Expense.deleted_at.is_(None),
                Expense.expense_date == expense_date,
                Expense.merchant_normalized == merchant_normalized,
                Expense.original_amount == amount_original,
                Expense.original_currency == currency,
            ).limit(1)
        )
    if duplicate_match:
        status = IngestionStatus.duplicate

    if existing_expense:
        _fill_expense_gaps(
            settings,
            existing_expense,
            expense_date=expense_date,
            merchant=merchant,
            merchant_normalized=merchant_normalized,
            amount_original=amount_original,
            currency=currency,
            normalized_amount=normalized_amount,
            conversion_rate=conversion_rate,
            fx_date=fx_date,
            category=category,
            payment=payment,
            scope=scope,
            location=extracted.location,
            memo=extracted.memo or ingestion.caption,
            confidence=extracted.confidence,
            categorization_source=categorization_source,
            category_reason=category_reason,
        )
        existing_expense.status = IngestionStatus.needs_review
        if ingestion.recurring_occurrence_id:
            occurrence = db.get(
                RecurringOccurrence,
                ingestion.recurring_occurrence_id,
            )
            if occurrence:
                occurrence.actual_expense_id = existing_expense.id
        ingestion.status = IngestionStatus.needs_review
        ingestion.processed_at = datetime.now(timezone.utc)
        db.add(
            AuditEvent(
                entity_type="expense",
                entity_id=existing_expense.id,
                action="documents_reprocessed",
                details={"ingestion_id": ingestion.id},
            )
        )
        db.commit()
        return

    expense = Expense(
        expense_date=expense_date,
        merchant=merchant,
        merchant_normalized=merchant_normalized,
        original_amount=amount_original,
        original_currency=currency,
        amount=normalized_amount,
        currency=settings.base_currency,
        conversion_rate=conversion_rate,
        fx_estimated=bool(fx_date and expense_date and fx_date != expense_date),
        fx_rate_date=fx_date,
        category_id=category.id if category else None,
        payment_method_id=payment.id if payment else None,
        scope=scope,
        location=extracted.location,
        memo=extracted.memo or ingestion.caption,
        confidence=extracted.confidence,
        categorization_source=categorization_source,
        category_reason=category_reason,
        status=status,
        quickbooks_category=category.quickbooks_category if category else None,
        quickbooks_vendor=merchant,
    )
    db.add(expense)
    db.flush()
    ingestion.expense_id = expense.id
    ingestion.status = status
    ingestion.processed_at = datetime.now(timezone.utc)
    if ingestion.recurring_occurrence_id:
        occurrence = db.get(RecurringOccurrence, ingestion.recurring_occurrence_id)
        if occurrence:
            occurrence.actual_expense_id = expense.id
            if status == IngestionStatus.accepted:
                occurrence.status = OccurrenceStatus.completed
                occurrence.completed_at = datetime.now(timezone.utc)
                move_occurrence_documents(db, occurrence.id, "expense", expense.id)
    db.add(AuditEvent(entity_type="expense", entity_id=expense.id, action="created", details={"source": ingestion.source}))
    db.commit()


def _fill_expense_gaps(
    settings: Settings,
    expense: Expense,
    *,
    expense_date: date | None,
    merchant: str | None,
    merchant_normalized: str | None,
    amount_original: Decimal | None,
    currency: str | None,
    normalized_amount: Decimal | None,
    conversion_rate: Decimal | None,
    fx_date: date | None,
    category: Category | None,
    payment: PaymentMethod | None,
    scope: ExpenseScope,
    location: str | None,
    memo: str | None,
    confidence: float,
    categorization_source: str,
    category_reason: str | None,
) -> None:
    if expense.expense_date is None:
        expense.expense_date = expense_date
    if expense.merchant is None:
        expense.merchant = merchant
        expense.merchant_normalized = merchant_normalized
    if expense.original_amount is None:
        expense.original_amount = amount_original
    if expense.original_currency is None:
        expense.original_currency = currency
    if expense.amount is None:
        expense.amount = normalized_amount
        expense.conversion_rate = conversion_rate
        expense.fx_rate_date = fx_date
        expense.fx_estimated = bool(
            fx_date and expense.expense_date and fx_date != expense.expense_date
        )
    if expense.category_id is None and category:
        expense.category_id = category.id
        expense.quickbooks_category = expense.quickbooks_category or category.quickbooks_category
        expense.categorization_source = categorization_source
    if expense.payment_method_id is None and payment:
        expense.payment_method_id = payment.id
    if expense.scope == ExpenseScope.unknown and scope != ExpenseScope.unknown:
        expense.scope = scope
    if expense.location is None:
        expense.location = location
    if expense.memo is None:
        expense.memo = memo
    if not expense.category_reason:
        expense.category_reason = category_reason
    if not expense.quickbooks_vendor:
        expense.quickbooks_vendor = expense.merchant
    if not expense.confidence:
        expense.confidence = confidence
    expense.currency = expense.currency or settings.base_currency


def process_next(db: Session, settings: Settings) -> Ingestion | None:
    now = datetime.now(timezone.utc)
    ingestion = db.scalar(
        select(Ingestion)
        .where(
            Ingestion.status == IngestionStatus.queued,
            or_(Ingestion.ready_at.is_(None), Ingestion.ready_at <= now),
        )
        .order_by(Ingestion.ready_at, Ingestion.received_at)
        .limit(1)
    )
    if not ingestion:
        return None
    return process_ingestion(db, settings, ingestion.id)
