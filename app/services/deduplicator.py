"""Stage 3: Duplicate detection engine (exact checks + candidate blocking + fuzzy scoring)."""

from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Literal

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.config import settings
from app.models import VerifiedRecord
from app.services.normalizer import NormalizedRecord

DecisionType = Literal["ACCEPT", "REJECT_DUPLICATE", "FLAG_REVIEW"]

# Weighted similarity formula (sums to 1.0)
NAME_WEIGHT = 0.45
EMAIL_LOCAL_WEIGHT = 0.35
CONTEXT_WEIGHT = 0.20

# Cap candidate fetch so blocking remains fast as the database grows.
MAX_CANDIDATES = 250


@dataclass(frozen=True)
class DuplicateCheckResult:
    """Outcome of comparing an incoming record against verified_records."""

    decision: DecisionType
    reason_code: str
    details: str
    matched_record: VerifiedRecord | None = None
    similarity_score: float | None = None


def _text_similarity(a: str, b: str) -> float:
    """Return normalized SequenceMatcher ratio between 0.0 and 1.0."""
    if not a and not b:
        return 0.0
    if not a or not b:
        return 0.0
    return SequenceMatcher(None, a, b).ratio()


def _email_local_part(normalized_email: str) -> str:
    return normalized_email.split("@", 1)[0]


def _phone_matches(phone_a: str, phone_b: str) -> bool:
    """Match identical digit strings OR matching last 10 digits (handles country code)."""
    if phone_a == phone_b:
        return True
    if len(phone_a) >= 10 and len(phone_b) >= 10:
        return phone_a[-10:] == phone_b[-10:]
    return False


def find_exact_duplicate(
    db: Session, incoming: NormalizedRecord
) -> tuple[VerifiedRecord | None, str | None]:
    """Check indexed UNIQUE fields for an exact hash or email match."""
    # 1. Exact SHA-256 fingerprint match (same name, email, phone, and city).
    hash_match = db.scalar(
        select(VerifiedRecord).where(VerifiedRecord.record_hash == incoming.record_hash)
    )
    if hash_match is not None:
        return hash_match, "EXACT_HASH_MATCH"

    # 2. Exact normalized email match (case-insensitive unique identifier).
    email_match = db.scalar(
        select(VerifiedRecord).where(
            VerifiedRecord.normalized_email == incoming.normalized_email
        )
    )
    if email_match is not None:
        return email_match, "EXACT_EMAIL_MATCH"

    return None, None


def find_candidates(db: Session, incoming: NormalizedRecord) -> list[VerifiedRecord]:
    """Fetch likely candidate records using blocking keys instead of a full table scan."""
    conditions = [VerifiedRecord.normalized_phone == incoming.normalized_phone]

    if len(incoming.normalized_phone) >= 10:
        last_ten = incoming.normalized_phone[-10:]
        conditions.append(VerifiedRecord.normalized_phone.like(f"%{last_ten}"))

    if len(incoming.normalized_name) >= 3:
        name_prefix = incoming.normalized_name[:3]
        conditions.append(VerifiedRecord.normalized_name.like(f"{name_prefix}%"))

    if incoming.normalized_city:
        conditions.append(func.lower(VerifiedRecord.city) == incoming.normalized_city)

    if incoming.normalized_organization:
        conditions.append(
            func.lower(VerifiedRecord.organization) == incoming.normalized_organization
        )

    stmt = select(VerifiedRecord).where(or_(*conditions)).limit(MAX_CANDIDATES)
    return list(db.scalars(stmt).all())


def score_candidate(
    incoming: NormalizedRecord, existing: VerifiedRecord
) -> tuple[float, float, float, float, bool]:
    """Compute weighted similarity score and phone-match flag for one candidate."""
    name_score = _text_similarity(incoming.normalized_name, existing.normalized_name)
    email_score = _text_similarity(
        _email_local_part(incoming.normalized_email),
        _email_local_part(existing.normalized_email),
    )

    existing_city = (existing.city or "").strip().lower()
    existing_org = (existing.organization or "").strip().lower()

    context_parts: list[float] = []
    if incoming.normalized_city and existing_city:
        context_parts.append(_text_similarity(incoming.normalized_city, existing_city))
    if incoming.normalized_organization and existing_org:
        context_parts.append(
            _text_similarity(incoming.normalized_organization, existing_org)
        )
    context_score = sum(context_parts) / len(context_parts) if context_parts else 0.0

    weighted_score = (
        NAME_WEIGHT * name_score
        + EMAIL_LOCAL_WEIGHT * email_score
        + CONTEXT_WEIGHT * context_score
    )
    phone_match = _phone_matches(incoming.normalized_phone, existing.normalized_phone)
    return weighted_score, name_score, email_score, context_score, phone_match


def check_record(db: Session, incoming: NormalizedRecord) -> DuplicateCheckResult:
    """Run exact duplicate checks, then fuzzy similarity scoring against candidates."""
    # Stage 3a: Exact duplicate checks (hard block).
    matched, reason_code = find_exact_duplicate(db, incoming)
    if matched is not None and reason_code is not None:
        detail = (
            "Record matches an existing verified record's exact SHA-256 fingerprint."
            if reason_code == "EXACT_HASH_MATCH"
            else f"Email '{incoming.normalized_email}' already belongs to an existing verified record."
        )
        return DuplicateCheckResult(
            decision="REJECT_DUPLICATE",
            reason_code=reason_code,
            details=detail,
            matched_record=matched,
            similarity_score=1.0,
        )

    # Stage 3b: Candidate blocking + weighted fuzzy similarity scoring.
    candidates = find_candidates(db, incoming)
    best_record: VerifiedRecord | None = None
    best_score = 0.0
    best_breakdown = (0.0, 0.0, 0.0)
    shared_phone_record: VerifiedRecord | None = None
    shared_phone_score = 0.0

    for candidate in candidates:
        weighted, name_s, email_s, ctx_s, phone_match = score_candidate(
            incoming, candidate
        )
        if phone_match and (
            shared_phone_record is None or weighted > shared_phone_score
        ):
            shared_phone_record = candidate
            shared_phone_score = weighted

        if weighted > best_score:
            best_score = weighted
            best_record = candidate
            best_breakdown = (name_s, email_s, ctx_s)

    # Shared phone number -> flag for manual review (could be duplicate OR family/office line).
    if shared_phone_record is not None:
        display_score = round(max(shared_phone_score, 0.80), 2)
        return DuplicateCheckResult(
            decision="FLAG_REVIEW",
            reason_code="SHARED_PHONE_NUMBER",
            details=(
                f"Phone number matches verified record '{shared_phone_record.full_name}' "
                f"({shared_phone_record.email}). Flagged to verify whether this is a "
                "duplicate person or a legitimate shared phone number."
            ),
            matched_record=shared_phone_record,
            similarity_score=display_score,
        )

    # High fuzzy similarity -> flag for manual review (catches typos & avoids false positives).
    if best_record is not None and best_score >= settings.similarity_threshold:
        rounded_score = round(best_score, 2)
        name_s, email_s, ctx_s = best_breakdown
        return DuplicateCheckResult(
            decision="FLAG_REVIEW",
            reason_code="HIGH_SIMILARITY_MATCH",
            details=(
                f"Similarity {rounded_score:.2f} with '{best_record.full_name}' "
                f"(name: {name_s:.2f}, email: {email_s:.2f}, context: {ctx_s:.2f}) "
                f"exceeds threshold {settings.similarity_threshold:.2f}. "
                "Queued for human review."
            ),
            matched_record=best_record,
            similarity_score=rounded_score,
        )

    # Unique record -> safe to accept.
    return DuplicateCheckResult(
        decision="ACCEPT",
        reason_code="UNIQUE_RECORD",
        details="No exact or high-similarity duplicate found; record is unique and valid.",
        matched_record=None,
        similarity_score=round(best_score, 2),
    )
