"""Clinic settings loaded from persistence with development defaults."""

from dataclasses import dataclass
from typing import Any, Mapping

import config


def _as_bool(value: Any, default: bool) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).lower() == "true"


@dataclass(frozen=True)
class ClinicProfile:
    clinic_id: str
    name: str
    doctor_name: str
    doctor_specialty: str
    timezone: str
    working_days: tuple[int, ...]
    open_time: str
    close_time: str
    google_calendar_id: str
    google_service_account_file: str
    appointment_duration_min: int
    slot_hold_minutes: int
    payment_receipt_required: bool
    teleconsult_enabled: bool
    knowledge_language: str
    services: tuple[dict[str, Any], ...]

    @classmethod
    def from_mapping(
        cls,
        values: Mapping[str, Any],
        clinic_id: str | None = None,
    ) -> "ClinicProfile":
        raw_days = values.get("working_days", config.CLINIC_WORKING_DAYS)
        if isinstance(raw_days, str):
            raw_days = [
                int(day.strip())
                for day in raw_days.split(",")
                if day.strip()
            ]

        return cls(
            clinic_id=clinic_id or str(values.get("clinic_id", config.CLINIC_ID)),
            name=str(values.get("name", "Clinic")),
            doctor_name=str(values.get("doctor_name", config.CLINIC_DOCTOR_NAME)),
            doctor_specialty=str(
                values.get("doctor_specialty", config.CLINIC_DOCTOR_SPECIALTY)
            ),
            timezone=str(values.get("timezone", config.CLINIC_TIMEZONE)),
            working_days=tuple(int(day) for day in raw_days),
            open_time=str(values.get("open_time", config.CLINIC_OPEN_TIME)),
            close_time=str(values.get("close_time", config.CLINIC_CLOSE_TIME)),
            google_calendar_id=str(
                values.get("google_calendar_id", config.GOOGLE_CALENDAR_ID)
            ),
            google_service_account_file=str(
                values.get("google_service_account_file", config.GOOGLE_SERVICE_ACCOUNT_FILE)
            ),
            appointment_duration_min=int(
                values.get(
                    "appointment_duration_min",
                    config.APPOINTMENT_DURATION_MIN,
                )
            ),
            slot_hold_minutes=int(
                values.get("slot_hold_minutes", config.SLOT_HOLD_MINUTES)
            ),
            payment_receipt_required=_as_bool(
                values.get("payment_receipt_required"),
                config.PAYMENT_RECEIPT_REQUIRED,
            ),
            teleconsult_enabled=_as_bool(
                values.get("teleconsult_enabled"),
                config.TELECONSULT_ENABLED,
            ),
            knowledge_language=str(
                values.get("knowledge_language", config.KNOWLEDGE_LANGUAGE)
            ),
            services=tuple(
                values.get(
                    "services",
                    ({"name": "General Consultation", "price": 1500, "duration_minutes": 30},),
                )
            ),
        )

    @classmethod
    def from_config(cls, clinic_id: str | None = None) -> "ClinicProfile":
        return cls.from_mapping(
            {
                "clinic_id": clinic_id or config.CLINIC_ID,
                "name": "Clinic",
                "doctor_name": config.CLINIC_DOCTOR_NAME,
                "doctor_specialty": config.CLINIC_DOCTOR_SPECIALTY,
                "timezone": config.CLINIC_TIMEZONE,
                "working_days": config.CLINIC_WORKING_DAYS,
                "open_time": config.CLINIC_OPEN_TIME,
                "close_time": config.CLINIC_CLOSE_TIME,
                "google_calendar_id": config.GOOGLE_CALENDAR_ID,
                "google_service_account_file": config.GOOGLE_SERVICE_ACCOUNT_FILE,
                "appointment_duration_min": config.APPOINTMENT_DURATION_MIN,
                "slot_hold_minutes": config.SLOT_HOLD_MINUTES,
                "payment_receipt_required": config.PAYMENT_RECEIPT_REQUIRED,
                "teleconsult_enabled": config.TELECONSULT_ENABLED,
                "knowledge_language": config.KNOWLEDGE_LANGUAGE,
                "services": ({"name": "General Consultation", "price": 1500, "duration_minutes": 30},),
            },
            clinic_id=clinic_id,
        )
