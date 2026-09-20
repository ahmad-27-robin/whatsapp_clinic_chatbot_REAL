"""In-memory repository used only by the local browser test client."""

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from uuid import uuid4

import config


class LocalRepository:
    """Same repository contract as Supabase, with no external credentials."""

    def __init__(self):
        self.patients: Dict[str, Dict[str, Any]] = {}
        self.conversations: Dict[str, Dict[str, Any]] = {}
        self.messages: List[Dict[str, Any]] = []
        self.holds: Dict[str, Dict[str, Any]] = {}
        self.appointments: Dict[str, Dict[str, Any]] = {}
        self.receipts: Dict[str, Dict[str, Any]] = {}
        self.tool_logs: List[Dict[str, Any]] = []
        self.handoffs: Dict[str, Dict[str, Any]] = {}

    def get_or_create_patient(self, phone: str, full_name: Optional[str] = None) -> Dict[str, Any]:
        patient = self.patients.get(phone)
        if not patient:
            patient = {"id": str(uuid4()), "clinic_id": config.CLINIC_ID, "phone_number": phone, "full_name": full_name}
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
                "clinic_id": config.CLINIC_ID,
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

    def list_messages(self, conversation_id: str, limit: int = 20) -> List[Dict[str, Any]]:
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

    def create_hold(self, values: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        now = datetime.now(timezone.utc)
        for hold in self.holds.values():
            if hold["slot_start"] == values["slot_start"] and datetime.fromisoformat(hold["expires_at"]) > now:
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
            if datetime.fromisoformat(hold["expires_at"]) > now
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
