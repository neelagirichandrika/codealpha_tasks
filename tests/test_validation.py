"""Tests for Stage 1 input validation, audit logging of invalid data, and UI routes."""

import pytest


@pytest.mark.parametrize(
    "bad_payload, description",
    [
        (
            {"full_name": "A", "email": "ok@example.com", "phone": "9876543210"},
            "name too short",
        ),
        (
            {"full_name": "   ", "email": "ok@example.com", "phone": "9876543210"},
            "blank name",
        ),
        (
            {"full_name": "12345", "email": "ok@example.com", "phone": "9876543210"},
            "numeric-only name",
        ),
        (
            {"full_name": "Valid Name", "email": "not-an-email", "phone": "9876543210"},
            "malformed email",
        ),
        (
            {"full_name": "Valid Name", "email": "ok@example.com", "phone": "12345"},
            "phone too short",
        ),
        (
            {
                "full_name": "Valid Name",
                "email": "ok@example.com",
                "phone": "1234567890123456",
            },
            "phone too long",
        ),
        (
            {"full_name": "Valid Name", "email": "ok@example.com", "phone": "98765abc10"},
            "letters inside phone",
        ),
        (
            {"full_name": "Missing Email", "phone": "9876543210"},
            "missing required email",
        ),
    ],
)
def test_invalid_records_rejected_and_logged(client, bad_payload, description):
    res = client.post("/records", json=bad_payload)
    assert res.status_code == 422, f"Expected 422 for {description}, got {res.text}"
    body = res.json()
    assert body["status"] == "REJECTED_INVALID"
    assert body["reason_code"] == "VALIDATION_ERROR"

    # Nothing enters verified_records
    assert client.get("/records").json() == []

    # Failure IS captured in audit_logs
    logs = client.get("/audit-logs?event_type=REJECTED_INVALID").json()
    assert len(logs) == 1
    assert logs[0]["reason_code"] == "VALIDATION_ERROR"


def test_whitespace_trimmed_and_blank_optional_fields_become_none(client):
    res = client.post(
        "/records",
        json={
            "full_name": "   Meera   Patel   ",
            "email": "meera.patel@example.com",
            "phone": "  +91  91234-56789  ",
            "city": "   ",
            "organization": "",
        },
    )
    assert res.status_code == 201
    record = res.json()["record"]
    assert record["full_name"] == "Meera Patel"
    assert record["phone"] == "+91 91234-56789"
    assert record["city"] is None
    assert record["organization"] is None


def test_dashboard_and_static_assets_served(client):
    home = client.get("/")
    assert home.status_code == 200
    assert "Data Redundancy Removal System" in home.text

    assert client.get("/static/styles.css").status_code == 200
    assert client.get("/static/app.js").status_code == 200

    info = client.get("/api/info")
    assert info.status_code == 200
    assert info.json()["status"] == "running"
