"""API routes for submitting and viewing verified unique records."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import JSONResponse
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import PendingReview, VerifiedRecord
from app.schemas import RecordCreate, SubmissionResponse, VerifiedRecordResponse
from app.services.audit_service import log_event
from app.services.deduplicator import check_record
from app.services.normalizer import normalize_record

router = APIRouter(prefix="/records", tags=["Records"])


@router.post(
    "",
    response_model=SubmissionResponse,
    status_code=status.HTTP_201_CREATED,
    responses={
        202: {"model": SubmissionResponse, "description": "Flagged for manual review"},
        409: {"model": SubmissionResponse, "description": "Exact duplicate rejected"},
        422: {"description": "Validation failed (logged as REJECTED_INVALID)"},
    },
)
def submit_record(payload: RecordCreate, db: Session = Depends(get_db)):
    """Validate, normalize, deduplicate, insert (or queue for review), and audit-log."""
    normalized = normalize_record(payload)
    result = check_record(db, normalized)

    # 1. Exact duplicate -> auto-reject and write audit log.
    if result.decision == "REJECT_DUPLICATE":
        log_event(
            db,
            event_type="REJECTED_DUPLICATE",
            reason_code=result.reason_code,
            payload_snapshot=normalized.to_payload_dict(),
            matched_record_id=result.matched_record.id if result.matched_record else None,
            similarity_score=result.similarity_score,
            details=result.details,
            commit=True,
        )
        body = SubmissionResponse(
            status="REJECTED_DUPLICATE",
            reason_code=result.reason_code,
            message=result.details,
            matched_record_id=result.matched_record.id if result.matched_record else None,
            similarity_score=result.similarity_score,
        )
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=body.model_dump(mode="json"),
        )

    # 2. Potential duplicate / possible false positive -> quarantine in pending_reviews.
    if result.decision == "FLAG_REVIEW" and result.matched_record is not None:
        existing_review = db.scalar(
            select(PendingReview).where(
                PendingReview.candidate_hash == normalized.record_hash
            )
        )

        # If previously rejected by a human reviewer, keep blocking it.
        if existing_review is not None and existing_review.status == "REJECTED":
            detail = "This record was previously confirmed as a duplicate in manual review."
            log_event(
                db,
                event_type="REJECTED_DUPLICATE",
                reason_code="PREVIOUSLY_REJECTED_IN_REVIEW",
                payload_snapshot=normalized.to_payload_dict(),
                matched_record_id=existing_review.matched_record_id,
                review_id=existing_review.id,
                similarity_score=existing_review.similarity_score,
                details=detail,
                commit=True,
            )
            body = SubmissionResponse(
                status="REJECTED_DUPLICATE",
                reason_code="PREVIOUSLY_REJECTED_IN_REVIEW",
                message=detail,
                matched_record_id=existing_review.matched_record_id,
                review_id=existing_review.id,
                similarity_score=existing_review.similarity_score,
            )
            return JSONResponse(
                status_code=status.HTTP_409_CONFLICT,
                content=body.model_dump(mode="json"),
            )

        # Avoid flooding pending_reviews if the exact same suspicious record is resubmitted.
        if existing_review is not None and existing_review.status == "PENDING":
            detail = "Record is already awaiting manual review in the Review Queue."
            log_event(
                db,
                event_type="FLAGGED_REVIEW",
                reason_code="ALREADY_PENDING_REVIEW",
                payload_snapshot=normalized.to_payload_dict(),
                matched_record_id=existing_review.matched_record_id,
                review_id=existing_review.id,
                similarity_score=existing_review.similarity_score,
                details=detail,
                commit=True,
            )
            body = SubmissionResponse(
                status="FLAGGED_REVIEW",
                reason_code="ALREADY_PENDING_REVIEW",
                message=detail,
                matched_record_id=existing_review.matched_record_id,
                review_id=existing_review.id,
                similarity_score=existing_review.similarity_score,
            )
            return JSONResponse(
                status_code=status.HTTP_202_ACCEPTED,
                content=body.model_dump(mode="json"),
            )

        review = PendingReview(
            incoming_payload=normalized.to_payload_dict(),
            candidate_hash=normalized.record_hash,
            matched_record_id=result.matched_record.id,
            similarity_score=result.similarity_score or 0.0,
            match_reason=f"{result.reason_code}: {result.details}"[:255],
            status="PENDING",
        )
        try:
            db.add(review)
            db.flush()
            log_event(
                db,
                event_type="FLAGGED_REVIEW",
                reason_code=result.reason_code,
                payload_snapshot=normalized.to_payload_dict(),
                matched_record_id=result.matched_record.id,
                review_id=review.id,
                similarity_score=result.similarity_score,
                details=result.details,
                commit=False,
            )
            db.commit()
            db.refresh(review)
        except IntegrityError:
            db.rollback()
            existing = db.scalar(
                select(PendingReview).where(
                    PendingReview.candidate_hash == normalized.record_hash
                )
            )
            body = SubmissionResponse(
                status="FLAGGED_REVIEW",
                reason_code="ALREADY_PENDING_REVIEW",
                message="Record is already queued for manual review.",
                matched_record_id=result.matched_record.id,
                review_id=existing.id if existing else None,
                similarity_score=result.similarity_score,
            )
            return JSONResponse(
                status_code=status.HTTP_202_ACCEPTED,
                content=body.model_dump(mode="json"),
            )

        body = SubmissionResponse(
            status="FLAGGED_REVIEW",
            reason_code=result.reason_code,
            message=result.details,
            matched_record_id=result.matched_record.id,
            review_id=review.id,
            similarity_score=result.similarity_score,
        )
        return JSONResponse(
            status_code=status.HTTP_202_ACCEPTED,
            content=body.model_dump(mode="json"),
        )

    # 3. Unique & valid -> insert into verified_records + audit log in ONE transaction.
    record = VerifiedRecord(
        full_name=normalized.full_name,
        email=normalized.email,
        phone=normalized.phone,
        city=normalized.city,
        organization=normalized.organization,
        normalized_name=normalized.normalized_name,
        normalized_email=normalized.normalized_email,
        normalized_phone=normalized.normalized_phone,
        record_hash=normalized.record_hash,
    )

    try:
        db.add(record)
        db.flush()  # Assigns record.id inside the transaction and checks UNIQUE constraints.

        log_event(
            db,
            event_type="ACCEPTED",
            reason_code=result.reason_code,
            payload_snapshot=normalized.to_payload_dict(),
            matched_record_id=record.id,
            similarity_score=result.similarity_score,
            details=result.details,
            commit=False,
        )
        db.commit()
        db.refresh(record)
    except IntegrityError:
        # Defense in depth: catches race conditions where two identical requests
        # pass the app check at the exact same millisecond.
        db.rollback()
        log_event(
            db,
            event_type="REJECTED_DUPLICATE",
            reason_code="CONCURRENT_DUPLICATE",
            payload_snapshot=normalized.to_payload_dict(),
            similarity_score=1.0,
            details="Blocked by database UNIQUE constraint (concurrent duplicate request).",
            commit=True,
        )
        body = SubmissionResponse(
            status="REJECTED_DUPLICATE",
            reason_code="CONCURRENT_DUPLICATE",
            message="Duplicate blocked by database UNIQUE constraint.",
            similarity_score=1.0,
        )
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=body.model_dump(mode="json"),
        )

    return SubmissionResponse(
        status="ACCEPTED",
        reason_code=result.reason_code,
        message="Record validated and stored in verified_records.",
        record=VerifiedRecordResponse.model_validate(record),
        similarity_score=result.similarity_score,
    )


@router.get("", response_model=list[VerifiedRecordResponse])
def list_verified_records(
    search: str | None = Query(
        default=None,
        description="Filter records by name, email, phone, city, or organization.",
    ),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
):
    """Return unique, verified records (newest first)."""
    stmt = select(VerifiedRecord).order_by(VerifiedRecord.created_at.desc()).limit(limit)

    if search and search.strip():
        pattern = f"%{search.strip()}%"
        stmt = stmt.where(
            or_(
                VerifiedRecord.full_name.ilike(pattern),
                VerifiedRecord.email.ilike(pattern),
                VerifiedRecord.phone.ilike(pattern),
                VerifiedRecord.city.ilike(pattern),
                VerifiedRecord.organization.ilike(pattern),
            )
        )

    return list(db.scalars(stmt).all())


@router.get("/{record_id}", response_model=VerifiedRecordResponse)
def get_verified_record(record_id: uuid.UUID, db: Session = Depends(get_db)):
    """Fetch a single verified record by ID."""
    record = db.get(VerifiedRecord, record_id)
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Verified record not found."
        )
    return record
