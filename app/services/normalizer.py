"""Stage 2: Text normalization and SHA-256 record fingerprinting."""

import hashlib
import re
from dataclasses import asdict, dataclass

from app.schemas import RecordCreate


def normalize_whitespace(value: str) -> str:
    """Trim leading/trailing whitespace and collapse internal spaces to one."""
    return re.sub(r"\s+", " ", value).strip()


def normalize_phone(phone: str) -> str:
    """Strip formatting characters so '+91 98765-43210' matches '919876543210'."""
    return re.sub(r"\D", "", phone)


def compute_record_hash(
    normalized_name: str,
    normalized_email: str,
    normalized_phone: str,
    normalized_city: str,
) -> str:
    """Create a deterministic SHA-256 fingerprint for exact duplicate checks."""
    canonical = "|".join(
        [normalized_name, normalized_email, normalized_phone, normalized_city]
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class NormalizedRecord:
    """Holds both clean display values and standardized comparison values."""

    # Display values
    full_name: str
    email: str
    phone: str
    city: str | None
    organization: str | None

    # Normalized comparison values
    normalized_name: str
    normalized_email: str
    normalized_phone: str
    normalized_city: str
    normalized_organization: str

    # SHA-256 fingerprint
    record_hash: str

    def to_payload_dict(self) -> dict:
        """Return a clean JSON-serializable snapshot of the submitted fields."""
        return {
            "full_name": self.full_name,
            "email": self.email,
            "phone": self.phone,
            "city": self.city,
            "organization": self.organization,
        }

    def to_dict(self) -> dict:
        """Return all fields including normalized fields and hash."""
        return asdict(self)


def normalize_record(data: RecordCreate) -> NormalizedRecord:
    """Standardize a validated incoming record before database comparison."""
    full_name = normalize_whitespace(data.full_name)
    email = str(data.email).strip()
    phone = normalize_whitespace(data.phone)
    city = normalize_whitespace(data.city) if data.city else None
    organization = (
        normalize_whitespace(data.organization) if data.organization else None
    )

    normalized_name = full_name.lower()
    normalized_email = email.lower()
    normalized_phone = normalize_phone(phone)
    normalized_city = city.lower() if city else ""
    normalized_organization = organization.lower() if organization else ""

    record_hash = compute_record_hash(
        normalized_name=normalized_name,
        normalized_email=normalized_email,
        normalized_phone=normalized_phone,
        normalized_city=normalized_city,
    )

    return NormalizedRecord(
        full_name=full_name,
        email=email,
        phone=phone,
        city=city,
        organization=organization,
        normalized_name=normalized_name,
        normalized_email=normalized_email,
        normalized_phone=normalized_phone,
        normalized_city=normalized_city,
        normalized_organization=normalized_organization,
        record_hash=record_hash,
    )
