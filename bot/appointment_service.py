"""Business rules for slots, appointments, payments, and handoffs."""

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional
from uuid import uuid4

import config
from bot.repositories import SupabaseRepository


class AppointmentService:
    def __init__(self, repository: SupabaseRepository, calendar):
        self.repository = repository
        self.calendar = calendar

    @staticmethod
    def parse_slot_id(slot_id: str):
        service, separator, iso_slot = slot_id.partition(":")
        if not separator or not service or not iso_slot:
            raise ValueError("Invalid slot ID")
        return service, datetime.fromisoformat(iso_slot)

    def hold_slot(self, patient: Dict[str, Any], slot_id: str) -> Dict[str, Any]:
        service, slot = self.parse_slot_id(slot_id)
        available = self.calendar.get_available_slots(service, limit=50)
        if slot not in available:
            return {"success": False, "error": "That slot is no longer available."}

        end = slot + timedelta(minutes=config.APPOINTMENT_DURATION_MIN)
        hold = self.repository.create_hold({
            "clinic_id": config.CLINIC_ID,
            "patient_id": patient["id"],
            "slot_id": slot_id,
            "service": service,
            "slot_start": slot.isoformat(),
            "slot_end": end.isoformat(),
            "expires_at": (datetime.now(timezone.utc) + timedelta(minutes=config.SLOT_HOLD_MINUTES)).isoformat(),
        })
        if not hold:
            return {"success": False, "error": "That slot is currently being held by another patient."}
        return {
            "success": True,
            "hold_id": hold["id"],
            "slot_id": slot_id,
            "expires_in_minutes": config.SLOT_HOLD_MINUTES,
        }

    def create_appointment(
        self,
        patient: Dict[str, Any],
        hold_id: str,
        service: str,
        patient_name: str,
        doctor: Optional[str],
        confirmed: bool,
    ) -> Dict[str, Any]:
        if not confirmed:
            return {"success": False, "error": "Explicit patient confirmation is required."}

        hold = self.repository.get_hold(hold_id, patient["id"])
        if not hold:
            return {"success": False, "error": "The slot hold expired or belongs to another patient."}
        expires_at = datetime.fromisoformat(hold["expires_at"].replace("Z", "+00:00"))
        if expires_at <= datetime.now(timezone.utc):
            self.repository.delete_hold(hold_id)
            return {"success": False, "error": "The slot hold expired. Please choose another slot."}

        slot = datetime.fromisoformat(hold["slot_start"].replace("Z", "+00:00"))
        available = self.calendar.get_available_slots(service, limit=50)
        comparable_slots = {candidate.replace(tzinfo=slot.tzinfo) if candidate.tzinfo is None else candidate for candidate in available}
        if slot not in comparable_slots:
            return {"success": False, "error": "That slot is no longer available."}

        event_id = self.calendar.book_slot(service, slot, patient_name, patient["phone_number"])
        reference = f"CL-{uuid4().hex[:8].upper()}"
        appointment_status = "pending" if config.PAYMENT_RECEIPT_REQUIRED else "confirmed"
        try:
            appointment = self.repository.create_appointment({
                "clinic_id": config.CLINIC_ID,
                "patient_id": patient["id"],
                "service": service,
                "doctor": doctor or config.CLINIC_DOCTOR_NAME,
                "slot_start": hold["slot_start"],
                "slot_end": hold["slot_end"],
                "status": appointment_status,
                "payment_status": "awaiting_receipt" if config.PAYMENT_RECEIPT_REQUIRED else "not_required",
                "calendar_event_id": event_id,
                "confirmation_reference": reference,
            })
        except Exception:
            # Do not leave a calendar event behind if the database write fails.
            self.calendar.cancel_event(event_id)
            raise
        self.repository.delete_hold(hold_id)
        return {
            "success": True,
            "appointment": {
                "id": appointment["id"],
                "service": appointment["service"],
                "doctor": appointment.get("doctor"),
                "slot_start": appointment["slot_start"],
                "slot_end": appointment["slot_end"],
                "status": appointment["status"],
                "payment_status": appointment["payment_status"],
                "confirmation_reference": reference,
            },
            "confirmation_reference": reference,
        }

    def list_appointments(self, patient: Dict[str, Any]) -> Dict[str, Any]:
        return {"appointments": self.repository.list_patient_appointments(patient["id"])}

    def cancel(self, patient: Dict[str, Any], appointment_id: str) -> Dict[str, Any]:
        appointment = self.repository.get_patient_appointment(appointment_id, patient["id"])
        if not appointment:
            return {"success": False, "error": "Appointment not found."}
        if appointment["status"] == "cancelled":
            return {"success": True, "message": "Appointment was already cancelled."}
        self.calendar.cancel_event(appointment["calendar_event_id"])
        updated = self.repository.update_appointment(
            appointment_id,
            patient["id"],
            {"status": "cancelled", "updated_at": datetime.now(timezone.utc).isoformat()},
        )
        return {"success": True, "appointment": updated}

    def reschedule(
        self,
        patient: Dict[str, Any],
        appointment_id: str,
        slot_id: str,
        confirmed: bool,
    ) -> Dict[str, Any]:
        if not confirmed:
            return {"success": False, "error": "Explicit patient confirmation is required."}
        appointment = self.repository.get_patient_appointment(appointment_id, patient["id"])
        if not appointment:
            return {"success": False, "error": "Appointment not found."}
        service, new_slot = self.parse_slot_id(slot_id)
        available = self.calendar.get_available_slots(service, limit=50)
        if new_slot not in available:
            return {"success": False, "error": "That new slot is no longer available."}
        event_id = self.calendar.reschedule_event(
            appointment["calendar_event_id"],
            new_slot,
            new_slot + timedelta(minutes=config.APPOINTMENT_DURATION_MIN),
        )
        updated = self.repository.update_appointment(
            appointment_id,
            patient["id"],
            {
                "slot_start": new_slot.isoformat(),
                "slot_end": (new_slot + timedelta(minutes=config.APPOINTMENT_DURATION_MIN)).isoformat(),
                "service": service,
                "calendar_event_id": event_id,
                "updated_at": datetime.now(timezone.utc).isoformat(),
            },
        )
        return {"success": True, "appointment": updated}

    def attach_receipt(self, patient: Dict[str, Any], appointment_id: str, media_id: str) -> Dict[str, Any]:
        appointment = self.repository.get_patient_appointment(appointment_id, patient["id"])
        if not appointment:
            return {"success": False, "error": "Appointment not found."}
        receipt = self.repository.add_receipt({
            "clinic_id": config.CLINIC_ID,
            "appointment_id": appointment_id,
            "patient_id": patient["id"],
            "media_id": media_id,
            "status": "receipt_received",
        })
        self.repository.update_appointment(
            appointment_id,
            patient["id"],
            {"payment_status": "receipt_received"},
        )
        return {"success": True, "status": "receipt_received", "receipt_id": receipt["id"]}

    def handoff(self, patient: Dict[str, Any], conversation_id: str, reason: str) -> Dict[str, Any]:
        handoff = self.repository.add_handoff({
            "clinic_id": config.CLINIC_ID,
            "conversation_id": conversation_id,
            "patient_id": patient["id"],
            "reason": reason,
        })
        self.repository.update_conversation(conversation_id, {"handoff_status": "requested"})
        return {"success": True, "status": "handoff_requested", "handoff_id": handoff["id"]}
