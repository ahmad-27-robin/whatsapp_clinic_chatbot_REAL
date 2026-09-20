"""Supabase persistence used by the agent and domain services."""

from typing import Any, Dict, List, Optional

import config


class SupabaseRepository:
    def __init__(self):
        from supabase import create_client

        if not config.SUPABASE_URL or not config.SUPABASE_KEY:
            raise RuntimeError("SUPABASE_URL and SUPABASE_KEY are required")
        self.client = create_client(config.SUPABASE_URL, config.SUPABASE_KEY)

    @staticmethod
    def _one(response):
        rows = response.data or []
        return rows[0] if rows else None

    def get_or_create_patient(self, phone: str, full_name: Optional[str] = None) -> Dict[str, Any]:
        payload = {"clinic_id": config.CLINIC_ID, "phone_number": phone}
        if full_name:
            payload["full_name"] = full_name
        response = self.client.table("patients").upsert(
            payload, on_conflict="clinic_id,phone_number"
        ).execute()
        patient = self._one(response)
        if not patient:
            raise RuntimeError("Unable to create or load patient")
        return patient

    def update_patient_name(self, patient_id: str, full_name: str) -> Dict[str, Any]:
        return self._one(
            self.client.table("patients").update({"full_name": full_name}).eq("id", patient_id).execute()
        )

    def get_or_create_conversation(self, phone: str, patient_id: str) -> Dict[str, Any]:
        response = self.client.table("conversations").upsert(
            {
                "clinic_id": config.CLINIC_ID,
                "phone_number": phone,
                "patient_id": patient_id,
            },
            on_conflict="clinic_id,phone_number",
        ).execute()
        conversation = self._one(response)
        if not conversation:
            raise RuntimeError("Unable to create or load conversation")
        return conversation

    def update_conversation(self, conversation_id: str, values: Dict[str, Any]) -> Dict[str, Any]:
        return self._one(
            self.client.table("conversations").update(values).eq("id", conversation_id).execute()
        )

    def list_messages(self, conversation_id: str, limit: int = 20) -> List[Dict[str, Any]]:
        response = (
            self.client.table("conversation_messages")
            .select("*")
            .eq("conversation_id", conversation_id)
            .order("created_at", desc=False)
            .limit(limit)
            .execute()
        )
        return response.data or []

    def add_message(self, conversation_id: str, values: Dict[str, Any]) -> Dict[str, Any]:
        return self._one(
            self.client.table("conversation_messages")
            .insert({"conversation_id": conversation_id, **values})
            .execute()
        )

    def message_exists(self, provider_message_id: str) -> bool:
        response = (
            self.client.table("conversation_messages")
            .select("id")
            .eq("provider_message_id", provider_message_id)
            .limit(1)
            .execute()
        )
        return bool(response.data)

    def create_hold(self, values: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        try:
            response = self.client.table("appointment_holds").insert(values).execute()
            return self._one(response)
        except Exception:
            # A unique slot conflict means another patient already holds it.
            return None

    def get_hold(self, hold_id: str, patient_id: str) -> Optional[Dict[str, Any]]:
        return self._one(
            self.client.table("appointment_holds")
            .select("*")
            .eq("id", hold_id)
            .eq("patient_id", patient_id)
            .execute()
        )

    def delete_hold(self, hold_id: str) -> None:
        self.client.table("appointment_holds").delete().eq("id", hold_id).execute()

    def list_active_holds(self) -> List[Dict[str, Any]]:
        response = self.client.table("appointment_holds").select("*").execute()
        return response.data or []

    def create_appointment(self, values: Dict[str, Any]) -> Dict[str, Any]:
        result = self._one(self.client.table("appointments").insert(values).execute())
        if not result:
            raise RuntimeError("Unable to save appointment")
        return result

    def list_patient_appointments(self, patient_id: str) -> List[Dict[str, Any]]:
        response = (
            self.client.table("appointments")
            .select("*")
            .eq("patient_id", patient_id)
            .in_("status", ["pending", "held", "confirmed"])
            .order("slot_start", desc=False)
            .execute()
        )
        return response.data or []

    def get_patient_appointment(self, appointment_id: str, patient_id: str) -> Optional[Dict[str, Any]]:
        return self._one(
            self.client.table("appointments")
            .select("*")
            .eq("id", appointment_id)
            .eq("patient_id", patient_id)
            .execute()
        )

    def update_appointment(self, appointment_id: str, patient_id: str, values: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        return self._one(
            self.client.table("appointments")
            .update(values)
            .eq("id", appointment_id)
            .eq("patient_id", patient_id)
            .execute()
        )

    def add_receipt(self, values: Dict[str, Any]) -> Dict[str, Any]:
        result = self._one(self.client.table("payment_receipts").insert(values).execute())
        if not result:
            raise RuntimeError("Unable to save payment receipt")
        return result

    def add_tool_log(self, values: Dict[str, Any]) -> None:
        self.client.table("tool_call_logs").insert(values).execute()

    def add_handoff(self, values: Dict[str, Any]) -> Dict[str, Any]:
        result = self._one(self.client.table("human_handoffs").insert(values).execute())
        if not result:
            raise RuntimeError("Unable to save human handoff")
        return result
