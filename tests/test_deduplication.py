"""Tests for exact/fuzzy deduplication, review queue, audit logs, and DB constraints."""

import csv
from pathlib import Path
from unittest.mock import patch

import pytest
from sqlalchemy.exc import IntegrityError

from app.models import VerifiedRecord
from app.services.deduplicator import DuplicateCheckResult
from app.services.normalizer import normalize_record
from app.schemas import RecordCreate


def test_exact_duplicate_after_normalization_blocked(client, rahul_payload):
    first = client.post("/records", json=rahul_payload)
    assert first.status_code == 201
    assert first.json()["status"] == "ACCEPTED"

    dup = {
        "full_name": "rahul    sharma",
        "email": "RAHUL.SHARMA@GMAIL.COM",
        "phone": "919876543210",
        "city": "pune",
        "organization": "CodeAlpha",
    }
    second = client.post("/records", json=dup)
    assert second.status_code == 409
    assert second.json()["status"] == "REJECTED_DUPLICATE"
    assert second.json()["reason_code"] == "EXACT_HASH_MATCH"
    assert second.json()["matched_record_id"] == first.json()["record"]["id"]
    assert len(client.get("/records").json()) == 1


def test_exact_email_duplicate_with_different_fields_blocked(client, rahul_payload):
    assert client.post("/records", json=rahul_payload).status_code == 201

    other = {
        "full_name": "Different Person",
        "email": "RAHUL.SHARMA@gmail.com",
        "phone": "9998887776",
        "city": "Delhi",
        "organization": "Other Co",
    }
    res = client.post("/records", json=other)
    assert res.status_code == 409
    assert res.json()["reason_code"] == "EXACT_EMAIL_MATCH"
    assert len(client.get("/records").json()) == 1


def test_fuzzy_typo_flagged_rejected_and_blocked_on_resubmit(client, rahul_payload):
    assert client.post("/records", json=rahul_payload).status_code == 201

    typo = {
        "full_name": "Rahul Shrama",
        "email": "rahul.sharma2@gmail.com",
        "phone": "9876543211",
        "city": "Pune",
        "organization": "CodeAlpha",
    }
    res1 = client.post("/records", json=typo)
    assert res1.status_code == 202
    assert res1.json()["reason_code"] == "HIGH_SIMILARITY_MATCH"
    assert res1.json()["similarity_score"] >= 0.72
    review_id = res1.json()["review_id"]

    # Resubmitting while pending must NOT duplicate the queue item.
    res2 = client.post("/records", json=typo)
    assert res2.status_code == 202
    assert res2.json()["reason_code"] == "ALREADY_PENDING_REVIEW"
    assert res2.json()["review_id"] == review_id
    assert len(client.get("/reviews?status=PENDING").json()) == 1

    # Confirm duplicate in manual review.
    reject = client.post(
        f"/reviews/{review_id}/reject",
        json={"reviewed_by": "QA Reviewer", "note": "Same person with typo"},
    )
    assert reject.status_code == 200
    assert reject.json()["status"] == "REJECTED"
    assert len(client.get("/records").json()) == 1

    # Re-resolving must fail with 409.
    assert client.post(f"/reviews/{review_id}/approve").status_code == 409

    # Resubmitting after rejection must be auto-blocked.
    res3 = client.post("/records", json=typo)
    assert res3.status_code == 409
    assert res3.json()["reason_code"] == "PREVIOUSLY_REJECTED_IN_REVIEW"


def test_shared_phone_false_positive_approved_into_verified(client, rahul_payload):
    assert client.post("/records", json=rahul_payload).status_code == 201

    family_member = {
        "full_name": "Priya Sharma",
        "email": "priya.sharma@gmail.com",
        "phone": "9876543210",  # Matches last 10 digits of +91 98765-43210
        "city": "Pune",
        "organization": "Family",
    }
    flagged = client.post("/records", json=family_member)
    assert flagged.status_code == 202
    assert flagged.json()["reason_code"] == "SHARED_PHONE_NUMBER"
    review_id = flagged.json()["review_id"]

    # Side-by-side endpoint returns matched existing record
    review_item = client.get(f"/reviews/{review_id}").json()
    assert review_item["matched_record"]["full_name"] == "Rahul Sharma"

    # Approve as legitimate unique person (false positive)
    approved = client.post(
        f"/reviews/{review_id}/approve",
        json={"reviewed_by": "QA Reviewer", "note": "Shared home phone"},
    )
    assert approved.status_code == 200
    assert approved.json()["status"] == "APPROVED"

    verified = client.get("/records").json()
    assert len(verified) == 2
    assert {r["full_name"] for r in verified} == {"Rahul Sharma", "Priya Sharma"}

    # Audit log tracks both reviewer decision and original flagging
    audit_events = [l["event_type"] for l in client.get("/audit-logs").json()]
    assert "REVIEW_APPROVED" in audit_events
    assert "FLAGGED_REVIEW" in audit_events


def test_db_unique_constraint_prevents_direct_duplicate_insert(db_session, rahul_payload):
    norm = normalize_record(RecordCreate.model_validate(rahul_payload))
    row1 = VerifiedRecord(
        full_name=norm.full_name,
        email=norm.email,
        phone=norm.phone,
        city=norm.city,
        organization=norm.organization,
        normalized_name=norm.normalized_name,
        normalized_email=norm.normalized_email,
        normalized_phone=norm.normalized_phone,
        record_hash=norm.record_hash,
    )
    db_session.add(row1)
    db_session.commit()

    # Attempt bypassing application checks with identical email & hash
    row2 = VerifiedRecord(
        full_name=norm.full_name,
        email=norm.email,
        phone=norm.phone,
        city=norm.city,
        organization=norm.organization,
        normalized_name=norm.normalized_name,
        normalized_email=norm.normalized_email,
        normalized_phone=norm.normalized_phone,
        record_hash=norm.record_hash,
    )
    db_session.add(row2)
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()


def test_concurrent_duplicate_caught_by_integrity_error(client, rahul_payload):
    assert client.post("/records", json=rahul_payload).status_code == 201

    # Simulate a race condition where check_record() returned ACCEPT right before
    # another request committed the same email/hash.
    fake_accept = DuplicateCheckResult(
        decision="ACCEPT",
        reason_code="UNIQUE_RECORD",
        details="Simulated race condition.",
        similarity_score=0.0,
    )
    with patch("app.routers.records.check_record", return_value=fake_accept):
        res = client.post("/records", json=rahul_payload)

    assert res.status_code == 409
    assert res.json()["status"] == "REJECTED_DUPLICATE"
    assert res.json()["reason_code"] == "CONCURRENT_DUPLICATE"
    assert len(client.get("/records").json()) == 1

    logs = client.get("/audit-logs?event_type=REJECTED_DUPLICATE").json()
    assert logs[0]["reason_code"] == "CONCURRENT_DUPLICATE"


def test_search_filter_and_demo_csv_end_to_end(client):
    csv_path = Path(__file__).resolve().parent.parent / "sample_data" / "demo_records.csv"
    with csv_path.open(newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            client.post("/records", json=row)

    stats = client.get("/stats").json()
    assert stats["verified_records"] == 3
    assert stats["accepted_count"] == 3
    assert stats["rejected_duplicate_count"] == 2
    assert stats["flagged_review_count"] == 2
    assert stats["pending_reviews_count"] == 2
    assert stats["rejected_invalid_count"] == 1
    assert stats["total_events"] == 8

    mumbai = client.get("/records?search=Mumbai").json()
    assert len(mumbai) == 1
    assert mumbai[0]["full_name"] == "Anita Verma"
