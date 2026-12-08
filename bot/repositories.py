"""Supabase persistence used by the agent and domain services."""

from typing import Any, Dict, List, Optional

import config
from bot.clinic_profile import ClinicProfile


class HoldRPCNotInstalled(RuntimeError):
    """The atomic appointment-hold function is absent from the Supabase schema cache."""


class SupabaseRepository:
    def __init__(self, clinic_id: str | None = None):
        from supabase import create_client

        if not config.SUPABASE_URL or not config.SUPABASE_KEY:
            raise RuntimeError("SUPABASE_URL and SUPABASE_KEY are required")
        self.client = create_client(config.SUPABASE_URL, config.SUPABASE_KEY)
        self.clinic_id = clinic_id or config.CLINIC_ID

    @staticmethod
    def _one(response):
        rows = response.data or []
        return rows[0] if rows else None

    def get_clinic_profile(self) -> ClinicProfile:
        response = (
            self.client.table("clinics")
            .select("*")
            .eq("id", self.clinic_id)
            .eq("active", True)
            .limit(1)
            .execute()
        )
        profile = self._one(response)
        if not profile:
            raise RuntimeError(f"Clinic is not configured: {self.clinic_id}")
        calendar = self._one(
            self.client.table("google_calendar_accounts")
            .select("*")
            .eq("clinic_id", self.clinic_id)
            .eq("active", True)
            .limit(1)
            .execute()
        ) or {}
        profile["open_time"] = profile.get("open_time") or profile.get("opening_time")
        profile["close_time"] = profile.get("close_time") or profile.get("closing_time")
        profile["google_calendar_id"] = calendar.get("calendar_id") or profile.get("google_calendar_id")
        profile["google_service_account_file"] = calendar.get("service_account_file") or config.GOOGLE_SERVICE_ACCOUNT_FILE
        profile["services"] = self.client.table("clinic_services").select(
            "name,price,duration_minutes"
        ).eq("clinic_id", self.clinic_id).eq("active", True).execute().data or []
        return ClinicProfile.from_mapping(profile, clinic_id=self.clinic_id)

    def resolve_clinic_id(self, whatsapp_phone_number_id: str) -> Optional[str]:
        response = (
            self.client.table("whatsapp_accounts")
            .select("clinic_id")
            .eq("phone_number_id", whatsapp_phone_number_id)
            .eq("active", True)
            .limit(1)
            .execute()
        )
        clinic = self._one(response)
        return clinic["clinic_id"] if clinic else None

    def get_whatsapp_account(self, clinic_id: str) -> Optional[Dict[str, Any]]:
        return self._one(
            self.client.table("whatsapp_accounts")
            .select("*")
            .eq("clinic_id", clinic_id)
            .eq("active", True)
            .limit(1)
            .execute()
        )

    def list_staff(self, clinic_id: Optional[str] = None) -> List[Dict[str, Any]]:
        response = (
            self.client.table("staff_members")
            .select("*")
            .eq("clinic_id", clinic_id or self.clinic_id)
            .eq("active", True)
            .execute()
        )
        return response.data or []

    def get_or_create_patient(self, phone: str, full_name: Optional[str] = None) -> Dict[str, Any]:
        payload = {"clinic_id": self.clinic_id, "phone_number": phone}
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
        table = self.client.table("conversations")
        conversation = self._find_conversation(table, phone)
        if conversation:
            return self._ensure_conversation_patient(table, conversation, patient_id)

        # Do not upsert here: PostgREST upsert can apply defaults to columns
        # omitted from its payload, wiping pending booking and handoff state.
        # Inserts happen only for a genuinely new conversation.
        try:
            response = table.insert({
                "clinic_id": self.clinic_id,
                "phone_number": phone,
                "patient_id": patient_id,
            }).execute()
        except Exception as exc:
            if not self._is_unique_violation(exc):
                raise
            # Two first messages can race after both SELECTs. Re-read the row
            # created by the winner rather than replacing its workflow state.
            conversation = self._find_conversation(table, phone)
            if not conversation:
                raise
            return self._ensure_conversation_patient(table, conversation, patient_id)

        conversation = self._one(response)
        if not conversation:
            # Handle servers configured to return minimal insert responses.
            conversation = self._find_conversation(table, phone)
        if not conversation:
            raise RuntimeError("Unable to create or load conversation")
        return conversation

    def _find_conversation(self, table, phone: str) -> Optional[Dict[str, Any]]:
        response = (
            table.select("*")
            .eq("clinic_id", self.clinic_id)
            .eq("phone_number", phone)
            .limit(1)
            .execute()
        )
        return self._one(response)

    def _ensure_conversation_patient(
        self, table, conversation: Dict[str, Any], patient_id: str
    ) -> Dict[str, Any]:
        if conversation.get("patient_id") == patient_id:
            return conversation
        updated = self._one(
            table.update({"patient_id": patient_id})
            .eq("id", conversation["id"])
            .execute()
        )
        if not updated:
            raise RuntimeError("Unable to associate conversation with patient")
        return updated

    @staticmethod
    def _is_unique_violation(exc: Exception) -> bool:
        return str(getattr(exc, "code", "")) == "23505"

    def update_conversation(self, conversation_id: str, values: Dict[str, Any]) -> Dict[str, Any]:
        return self._one(
            self.client.table("conversations").update(values).eq("id", conversation_id).execute()
        )

    def list_messages(self, conversation_id: str, limit: int = 10) -> List[Dict[str, Any]]:
        response = (
            self.client.table("conversation_messages")
            .select("*")
            .eq("conversation_id", conversation_id)
            # Fetch the newest rows, then restore chronological order for the
            # model. Ordering ascending before applying limit returned the
            # oldest messages forever and could surface stale booking context.
            .order("created_at", desc=True)
            .limit(limit)
            .execute()
        )
        return list(reversed(response.data or []))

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
        # The database function removes expired rows and inserts under a
        # per-slot advisory lock. This preserves the unique constraint for
        # active holds without allowing stale rows to block a slot forever.
        try:
            response = self.client.rpc(
                "create_appointment_hold", {"hold_data": values}
            ).execute()
        except Exception as exc:
            if str(getattr(exc, "code", "")) == "PGRST202":
                raise HoldRPCNotInstalled(
                    "Apply the expired-appointment-hold migration and reload the Supabase schema cache"
                ) from exc
            raise
        return self._one(response)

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
