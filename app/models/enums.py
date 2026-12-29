from enum import StrEnum

from sqlalchemy import Enum

STATUS_MAX_LENGTH = 16


class ApplicationStatus(StrEnum):
    APPLIED = "APPLIED"
    INTERVIEW = "INTERVIEW"
    OFFER = "OFFER"
    REJECTED = "REJECTED"


def status_enum(name: str) -> Enum:
    """VARCHAR(16) + CHECK constraint named ``ck_<table>_<name>`` (ADR 0001)."""
    return Enum(
        ApplicationStatus,
        native_enum=False,
        create_constraint=True,
        length=STATUS_MAX_LENGTH,
        name=name,
        values_callable=lambda enum: [member.value for member in enum],
    )
