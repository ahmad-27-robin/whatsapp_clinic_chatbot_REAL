"""In-memory repository used only by the local browser test client."""

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from uuid import uuid4

import config
from bot.clinic_profile import ClinicProfile


class LocalRepository:
    """Same repository contract as Supabase, with no external credentials."""

    def __init__(self, clinic_id: str | None = None):
        self.clinic_id = clinic_id or config.CLINIC_ID
        self.clinics = {
            self.clinic_id: ClinicProfile.from_config(self.clinic_id)
        }
        self.patients: Dict[str, Dict[str, Any]] = {}
        self.conversations: Dict[str, Dict[str, Any]] = {}
        self.messages: List[Dict[str, Any]] = []
        self.holds: Dict[str, Dict[str, Any]] = {}
        self.appointments: Dict[str, Dict[str, Any]] = {}
        self.receipts: Dict[str, Dict[str, Any]] = {}
        self.tool_logs: List[Dict[str, Any]] = []
        self.handoffs: Dict[str, Dict[str, Any]] = {}

    def get_clinic_profile(self) -> ClinicProfile:
        return self.clinics[self.clinic_id]

    def resolve_clinic_id(self, whatsapp_phone_number_id: str) -> Optional[str]:
        return self.clinic_id

    def get_whatsapp_account(self, clinic_id: str) -> Optional[Dict[str, Any]]:
        return None

    def list_staff(self, clinic_id: Optional[str] = None) -> List[Dict[str, Any]]:
        return []

    def get_or_create_patient(self, phone: str, full_name: Optional[str] = None) -> Dict[str, Any]:
        patient = self.patients.get(phone)
        if not patient:
            patient = {"id": str(uuid4()), "clinic_id": self.clinic_id, "phone_number": phone, "full_name": full_name}
            self.patients[phone] = patient
        elif full_name:
            patient["full_name"] = full_name
        return patient

    def update_patient_name(self, patient_id: str, full_name: str) -> Dict[str, Any]:
        for patient in self.patients.values():
            if patient["id"] == patient_id:
                patient["full_name"] = full_name
                return patient
        raise RuntimeError("Patient not found")

    def get_or_create_conversation(self, phone: str, patient_id: str) -> Dict[str, Any]:
        conversation = self.conversations.get(phone)
        if not conversation:
            conversation = {
                "id": str(uuid4()),
                "clinic_id": self.clinic_id,
                "phone_number": phone,
                "patient_id": patient_id,
                "pending_booking": {},
                "active_appointment_id": None,
                "handoff_status": "none",
            }
            self.conversations[phone] = conversation
        return conversation

    def update_conversation(self, conversation_id: str, values: Dict[str, Any]) -> Dict[str, Any]:
        for conversation in self.conversations.values():
            if conversation["id"] == conversation_id:
                conversation.update(values)
                return conversation
        raise RuntimeError("Conversation not found")

    def list_messages(self, conversation_id: str, limit: int = 10) -> List[Dict[str, Any]]:
        rows = [row for row in self.messages if row["conversation_id"] == conversation_id]
        return rows[-limit:]

    def add_message(self, conversation_id: str, values: Dict[str, Any]) -> Dict[str, Any]:
        if values.get("provider_message_id") and self.message_exists(values["provider_message_id"]):
            return {}
        row = {"id": str(uuid4()), "conversation_id": conversation_id, **values}
        self.messages.append(row)
        return row

    def message_exists(self, provider_message_id: str) -> bool:
        return any(row.get("provider_message_id") == provider_message_id for row in self.messages)

    @staticmethod
    def _as_utc(value: Any) -> datetime:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)

    def create_hold(self, values: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        now = datetime.now(timezone.utc)
        # Mirror Supabase's opportunistic cleanup so local flows do not keep
        # stale holds or reject a slot after its hold has expired.
        expired_ids = [
            hold_id for hold_id, hold in self.holds.items()
            if self._as_utc(hold["expires_at"]) <= now
        ]
        for hold_id in expired_ids:
            del self.holds[hold_id]

        requested_slot = (
            values.get("clinic_id", self.clinic_id),
            self._as_utc(values["slot_start"]),
            self._as_utc(values["slot_end"]),
        )
        for hold in self.holds.values():
            existing_slot = (
                hold.get("clinic_id", self.clinic_id),
                self._as_utc(hold["slot_start"]),
                self._as_utc(hold["slot_end"]),
            )
            if existing_slot == requested_slot:
                return None
        hold = {"id": str(uuid4()), **values}
        self.holds[hold["id"]] = hold
        return hold

    def get_hold(self, hold_id: str, patient_id: str) -> Optional[Dict[str, Any]]:
        hold = self.holds.get(hold_id)
        if hold and hold["patient_id"] == patient_id:
            return hold
        return None

    def delete_hold(self, hold_id: str) -> None:
        self.holds.pop(hold_id, None)

    def list_active_holds(self) -> List[Dict[str, Any]]:
        now = datetime.now(timezone.utc)
        return [
            hold for hold in self.holds.values()
            if self._as_utc(hold["expires_at"]) > now
        ]

    def create_appointment(self, values: Dict[str, Any]) -> Dict[str, Any]:
        appointment = {"id": str(uuid4()), **values}
        self.appointments[appointment["id"]] = appointment
        return appointment

    def list_patient_appointments(self, patient_id: str) -> List[Dict[str, Any]]:
        return [item for item in self.appointments.values() if item["patient_id"] == patient_id and item["status"] in {"pending", "held", "confirmed"}]

    def get_patient_appointment(self, appointment_id: str, patient_id: str) -> Optional[Dict[str, Any]]:
        appointment = self.appointments.get(appointment_id)
        if appointment and appointment["patient_id"] == patient_id:
            return appointment
        return None

    def update_appointment(self, appointment_id: str, patient_id: str, values: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        appointment = self.get_patient_appointment(appointment_id, patient_id)
        if appointment:
            appointment.update(values)
        return appointment

    def add_receipt(self, values: Dict[str, Any]) -> Dict[str, Any]:
        receipt = {"id": str(uuid4()), **values}
        self.receipts[receipt["id"]] = receipt
        return receipt

    def add_tool_log(self, values: Dict[str, Any]) -> None:
        self.tool_logs.append(values)

    def add_handoff(self, values: Dict[str, Any]) -> Dict[str, Any]:
        handoff = {"id": str(uuid4()), **values}
        self.handoffs[handoff["id"]] = handoff
        return handoff
