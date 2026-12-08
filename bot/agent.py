"""Natural clinic agent using an LLM and persistent, validated tools."""

import json
import re
from contextvars import ContextVar
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List
from uuid import uuid4

import config
from bot.appointment_service import AppointmentService
from bot.clinic_profile import ClinicProfile
from bot.date_resolver import resolve_window
from bot.guardrails import emergency_response
from bot.llm_usage import OpenAIUsageTracker, log_message_usage
from bot.prompts import SYSTEM_PROMPT
from bot.rag import get_faq_answerer
from bot.notification_service import NotificationService
from calendar_service.base import (
    CalendarAvailabilityError,
    PUBLIC_AVAILABILITY_FAILURE_MESSAGE,
)
from bot.schemas import (
    AgentResponse,
    AppointmentActionInput,
    ConversationContext,
    ConversationMessage,
    ClinicProfileInput,
    CreateAppointmentInput,
    HumanHelpInput,
    HoldSlotInput,
    KnowledgeSearchInput,
    MessageRole,
    PaymentReceiptInput,
    PatientAppointmentsInput,
    RescheduleInput,
    SelectSlotInput,
    ServicesInput,
    SlotSearchInput,
    StaffContactInput,
    ToolCallRecord,
    ToolResult,
)

PUBLIC_SERVICE_CONFIGURATION_FAILURE_MESSAGE = (
    "This appointment service isn't currently configured. Please contact the clinic team."
)


def _collapse_time_ranges(
    slots: List[Dict[str, Any]], slot_duration_minutes: int
) -> List[str]:
    """Collapse consecutive appointment slots into compact time ranges.

    The configured appointment duration, rather than the gap between returned
    slots, determines whether two available slots are adjacent.
    """
    if not slots:
        return []
    if slot_duration_minutes <= 0:
        raise ValueError("Slot duration must be a positive number of minutes")

    parsed = []
    for s in slots:
        start = datetime.fromisoformat(s["start"])
        parsed.append(start)
    parsed.sort()
    duration = timedelta(minutes=slot_duration_minutes)
    ranges = []
    range_start = parsed[0]
    prev = parsed[0]
    for cur in parsed[1:]:
        if cur == prev + duration:
            prev = cur
            continue
        ranges.append((range_start, prev + duration))
        range_start = cur
        prev = cur
    ranges.append((range_start, prev + duration))
    out = []
    for start, end in ranges:
        if start.strftime("%p") == end.strftime("%p"):
            out.append(f"{start.strftime('%I:%M')} – {end.strftime('%I:%M %p')}")
        else:
            out.append(f"{start.strftime('%I:%M %p')} – {end.strftime('%I:%M %p')}")
    return out


class ClinicAgent:
    """Conversation layer; tools perform all external actions safely."""

    def __init__(self, clinic_id: str | None = None):
        from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
        from langchain_core.tools import StructuredTool
        from langchain_openai import ChatOpenAI
        from bot.core import get_calendar, get_repository

        if not config.OPENAI_API_KEY:
            raise RuntimeError("OPENAI_API_KEY is required for the clinic agent")

        self._AIMessage = AIMessage
        self._HumanMessage = HumanMessage
        self._SystemMessage = SystemMessage
        self._ToolMessage = ToolMessage
        self._clinic_id = clinic_id or config.CLINIC_ID
        self._repository = get_repository(self._clinic_id)
        self._profile = self._repository.get_clinic_profile()
        self._faq_answerer = get_faq_answerer(
            self._clinic_id,
            self._profile.knowledge_language,
        )
        self._appointment_service = AppointmentService(
            self._repository,
            get_calendar(self._clinic_id, self._profile),
            self._profile,
        )
        self._request: ContextVar[Dict[str, Any]] = ContextVar("clinic_agent_request")
        self._llm = ChatOpenAI(
            model=config.CHAT_MODEL,
            api_key=config.OPENAI_API_KEY,
            temperature=0.4,
        )
        self._tools = self._build_tools(StructuredTool)
        self._tools_by_name = {tool.name: tool for tool in self._tools}
        self._model = self._llm.bind_tools(self._tools)

    def _request_value(self, name: str):
        value = self._request.get(None)
        if not value or name not in value:
            raise RuntimeError("Agent request context is not available")
        return value[name]

    def _clinic_profile(self) -> ClinicProfile:
        return self._request_value("clinic_profile")

    def _build_tools(self, structured_tool):
        return [
            structured_tool.from_function(self._search_knowledge, name="search_knowledge", description="Search approved clinic documents for factual answers.", args_schema=KnowledgeSearchInput),
            structured_tool.from_function(self._get_clinic_profile, name="get_clinic_profile", description="Get the configured single doctor, specialty, regular schedule, and clinic services.", args_schema=ClinicProfileInput),
            structured_tool.from_function(self._get_services, name="get_services", description="List services and prices offered by this clinic.", args_schema=ServicesInput),
            structured_tool.from_function(self._get_staff_contact, name="get_staff_contact", description="Get the clinic's reception/front-desk contact phone number to share with the patient.", args_schema=StaffContactInput),
            structured_tool.from_function(self._find_available_slots, name="find_available_slots", description="Find real available slots with the clinic's only doctor using the schedule and Google Calendar.", args_schema=SlotSearchInput),
            structured_tool.from_function(self._select_slot, name="select_slot", description="Select and recheck one exact date and time from the current availability, then hold it.", args_schema=SelectSlotInput),
            structured_tool.from_function(self._hold_slot, name="hold_slot", description="Temporarily hold a returned slot for this patient.", args_schema=HoldSlotInput),
            structured_tool.from_function(self._get_patient_appointments, name="get_patient_appointments", description="Retrieve appointments for the current WhatsApp patient.", args_schema=PatientAppointmentsInput),
            structured_tool.from_function(self._create_appointment, name="create_appointment", description="Create an appointment after explicit customer confirmation and a valid hold.", args_schema=CreateAppointmentInput),
            structured_tool.from_function(self._cancel_appointment, name="cancel_appointment", description="Cancel an appointment after explicit customer confirmation.", args_schema=AppointmentActionInput),
            structured_tool.from_function(self._reschedule_appointment, name="reschedule_appointment", description="Reschedule an appointment after explicit customer confirmation.", args_schema=RescheduleInput),
            structured_tool.from_function(self._attach_payment_receipt, name="attach_payment_receipt", description="Attach a received receipt image for review.", args_schema=PaymentReceiptInput),
            structured_tool.from_function(self._request_human_help, name="request_human_help", description="Create a staff handoff for an uncertain or sensitive request.", args_schema=HumanHelpInput),
        ]

    def _search_knowledge(self, question: str) -> Dict[str, Any]:
        return self._faq_answerer.search(
            question,
            clinic_id=self._clinic_profile().clinic_id,
        ).model_dump(mode="json")

    def _get_services(self, clinic_id: str) -> Dict[str, Any]:
        profile = self._clinic_profile()
        if clinic_id != profile.clinic_id:
            return {"success": False, "error": "Unknown clinic"}
        return {"services": list(profile.services)}

    def _configured_service(self, service_name: str) -> Dict[str, Any] | None:
        normalized = service_name.strip().casefold()
        return next(
            (
                item for item in self._get_services(self._clinic_profile().clinic_id).get("services", [])
                if str(item.get("name", "")).strip().casefold() == normalized
            ),
            None,
        )

    def _get_staff_contact(self) -> Dict[str, Any]:
        staff = self._repository.list_staff(self._clinic_profile().clinic_id)
        # Only share front-desk contacts. Doctor/payment-reviewer numbers can
        # be personal operational numbers and should not be exposed by default.
        shareable = [
            member for member in staff
            if member.get("role") in {"receptionist", "admin"}
            and member.get("phone_number")
        ]
        if not shareable:
            return {"success": False, "error": "No staff contact is currently available."}
        # Prefer the receptionist/front desk; use an admin only if no
        # receptionist contact is configured.
        chosen = min(shareable, key=lambda s: 0 if s.get("role") == "receptionist" else 1)
        return {
            "success": True,
            "contact": {
                "name": chosen.get("full_name") or chosen.get("role") or "staff",
                "role": chosen.get("role") or "staff",
                "phone_number": chosen.get("phone_number"),
            },
        }

    def _get_clinic_profile(self) -> Dict[str, Any]:
        profile = self._clinic_profile()
        weekday_names = [
            "Monday", "Tuesday", "Wednesday", "Thursday",
            "Friday", "Saturday", "Sunday",
        ]
        return {
            "doctor": {
                "name": profile.doctor_name,
                "specialty": profile.doctor_specialty,
            },
            "regular_schedule": {
                "days": [weekday_names[day] for day in profile.working_days],
                "open": profile.open_time,
                "close": profile.close_time,
                "timezone": profile.timezone,
            },
            "services": self._get_services(profile.clinic_id)["services"],
            "appointment_modes": ["teleconsult"] if profile.teleconsult_enabled else ["in_person"],
        }

    @staticmethod
    def _resolve_service(service: str) -> tuple[str | None, str | None]:
        requested = service.strip().lower()
        if requested in {"general consultation", "general consult", "doctor", "checkup", "consultation"}:
            return "General Consultation", None
        unsupported_specialties = {
            "dentist", "dental", "dermatologist", "dermatology", "neurologist",
            "neurology", "cardiologist", "cardiology", "orthopedic", "psychiatrist",
            "gynecologist", "pediatrician", "eye doctor", "ophthalmologist",
        }
        if any(term in requested for term in unsupported_specialties):
            return None, None
        # Any other health complaint or ordinary request to see the doctor is
        # handled by the clinic's configured general consultation.
        return "General Consultation", "This request will be handled as a general consultation."

    def _find_available_slots(self, service: str, date_from: str | None = None,
                              date_to: str | None = None, time_preference: str | None = None) -> Dict[str, Any]:
        resolved_service, mapping_note = self._resolve_service(service)
        configured_services = self._get_services(
            self._clinic_profile().clinic_id
        ).get("services", [])
        service_details = self._configured_service(resolved_service) if resolved_service else None
        if not resolved_service:
            return {
                "found": False,
                "requested_service": service,
                "available_services": [
                    item["name"] for item in configured_services if item.get("name")
                ],
                "appointment_modes": ["teleconsult"] if self._clinic_profile().teleconsult_enabled else ["in_person"],
                "message": "The clinic does not have a matching service. Do not invent one.",
            }
        if not service_details:
            snapshot_id = f"availability-{uuid4().hex[:12]}"
            conversation = self._request_value("conversation")
            pending_booking = dict(conversation.get("pending_booking") or {})
            pending_booking.update({
                "service": resolved_service,
                "available_slots": [],
                "availability_snapshot_id": snapshot_id,
                "status": "service_not_configured",
            })
            self._repository.update_conversation(conversation["id"], {
                "pending_booking": pending_booking,
            })
            return {
                "found": False,
                "slots": [],
                "available_slots": [],
                "requested_service": service,
                "service_used": resolved_service,
                "available_services": [
                    item["name"] for item in configured_services if item.get("name")
                ],
                "snapshot_id": snapshot_id,
                "error_code": "service_not_configured",
                "message": PUBLIC_SERVICE_CONFIGURATION_FAILURE_MESSAGE,
            }

        # Use the canonical configured spelling in slot IDs and downstream
        # booking records after resolving a case-insensitive match.
        resolved_service = service_details["name"].strip()

        date_from, date_to = resolve_window(
            date_from,
            date_to,
            self._clinic_profile().timezone,
        )
        try:
            slots = self._appointment_service.calendar.get_available_slots(resolved_service, limit=50)
        except CalendarAvailabilityError:
            snapshot_id = f"availability-{uuid4().hex[:12]}"
            conversation = self._request_value("conversation")
            pending_booking = dict(conversation.get("pending_booking") or {})
            pending_booking.update({
                "service": resolved_service,
                "available_slots": [],
                "availability_snapshot_id": snapshot_id,
                "status": "availability_unavailable",
            })
            self._repository.update_conversation(conversation["id"], {
                "pending_booking": pending_booking,
            })
            return {
                "found": False,
                "slots": [],
                "available_slots": [],
                "requested_service": service,
                "service_used": resolved_service,
                "snapshot_id": snapshot_id,
                "availability_unavailable": True,
                "error_code": "calendar_unavailable",
                "message": PUBLIC_AVAILABILITY_FAILURE_MESSAGE,
            }
        if date_from:
            slots = [slot for slot in slots if slot.date().isoformat() >= date_from]
        if date_to:
            slots = [slot for slot in slots if slot.date().isoformat() <= date_to]
        if time_preference:
            slots = [slot for slot in slots if self._matches_time_preference(slot, time_preference)]

        active_holds = self._repository.list_active_holds()
        held_starts = set()
        for hold in active_holds:
            try:
                expires_at = datetime.fromisoformat(hold["expires_at"].replace("Z", "+00:00"))
                if expires_at <= datetime.now(timezone.utc):
                    continue
                held_starts.add(datetime.fromisoformat(hold["slot_start"].replace("Z", "+00:00")).timestamp())
            except (KeyError, ValueError):
                continue

        result = []
        for slot in slots:
            if slot.timestamp() in held_starts:
                continue
            slot_id = f"{resolved_service.lower()}:{slot.isoformat()}"
            result.append({"slot_id": slot_id, "service": resolved_service, "requested_service": service,
                            "doctor": self._clinic_profile().doctor_name,
                           "start": slot.isoformat(), "display": slot.strftime("%A, %d %b at %I:%M %p")})

        snapshot_id = f"availability-{uuid4().hex[:12]}"
        earliest_slot_id = result[0]["slot_id"] if result else None
        # In this clinic, "latest" means the next/earliest available slot.
        latest_slot_id = result[0]["slot_id"] if result else None
        last_slot_of_day_id = result[-1]["slot_id"] if result else None
        by_date: Dict[str, List[Dict[str, Any]]] = {}
        for item in result:
            day = item["start"][:10]
            by_date.setdefault(day, []).append(item)

        # Collapse consecutive slots into compact time ranges so the customer
        # sees day summaries (e.g. "10:00 AM – 3:00 PM") rather than a wall of
        # every 30-minute slot. This keeps replies short and human-friendly.
        availability_lines = []
        for day in sorted(by_date):
            day_slots = by_date[day]
            date_label = datetime.fromisoformat(day).strftime("%A, %d %b %Y")
            display_times = [s["display"].split(" at ")[-1] for s in day_slots]
            ranges = _collapse_time_ranges(
                day_slots, self._clinic_profile().appointment_duration_min
            )
            ranges_text = ", ".join(ranges)
            availability_lines.append(
                f"{date_label}: {ranges_text}. "
                f"Earliest: {display_times[0]}."
            )
        availability_text = "\n".join(availability_lines) if availability_lines else "No available slots were found in the requested window."
        result_payload = {
            "found": bool(result),
            "slots": result,
            "available_slots": result,
            "requested_service": service,
            "service_used": resolved_service,
            "service_details": service_details,
            "snapshot_id": snapshot_id,
            "earliest_slot_id": earliest_slot_id,
            "latest_slot_id": latest_slot_id,
            "last_slot_of_day_id": last_slot_of_day_id,
            "availability_by_date": by_date,
            "availability_text": availability_text,
            "mapping_note": mapping_note,
            "appointment_modes": ["teleconsult"] if self._clinic_profile().teleconsult_enabled else ["in_person"],
            "searched_window": {"date_from": date_from, "date_to": date_to},
            "time_preference": time_preference,
        }
        conversation = self._request_value("conversation")
        self._repository.update_conversation(conversation["id"], {
            "pending_booking": {
                "service": resolved_service,
                "available_slots": result,
                "availability_snapshot_id": snapshot_id,
                "earliest_slot_id": earliest_slot_id,
                "latest_slot_id": latest_slot_id,
                "searched_date_from": date_from,
                "searched_date_to": date_to,
                "status": "slots_found" if result else "no_slots_found",
            }
        })
        return result_payload

    @staticmethod
    def _matches_time_preference(slot: datetime, preference: str) -> bool:
        value = preference.strip().upper().replace(".", "")
        value = re.sub(r"\s+", " ", value)
        for fmt in ("%I:%M %p", "%I %p", "%H:%M", "%H"):
            try:
                requested = datetime.strptime(value, fmt).time()
                return slot.hour == requested.hour and slot.minute == requested.minute
            except ValueError:
                continue
        # Bare hour with an optional meridiem, e.g. "12", "12pm", "12 pm".
        m = re.fullmatch(r"(\d{1,2})\s*(AM|PM)?", value)
        if m:
            hour = int(m.group(1))
            meridiem = m.group(2)
            if not 1 <= hour <= 12:
                return False
            if meridiem == "PM" and hour < 12:
                hour += 12
            elif meridiem == "AM" and hour == 12:
                hour = 0
            # An hour without AM/PM means the exact hour (minute zero),
            # never any arbitrary slot in the day.
            return slot.hour == hour and slot.minute == 0
        # Unknown time syntax must never degrade into "match every slot".
        return False

    def _hold_slot(self, slot_id: str) -> Dict[str, Any]:
        conversation = self._request_value("conversation")
        pending = conversation.get("pending_booking") or {}
        allowed = {item.get("slot_id") for item in pending.get("available_slots", [])}
        if not allowed or slot_id not in allowed:
            return {
                "success": False,
                "error": "That slot was not in the latest availability result. Please search again.",
            }
        slot_service = slot_id.partition(":")[0]
        if not self._configured_service(slot_service):
            return {
                "success": False,
                "error_code": "service_not_configured",
                "error": PUBLIC_SERVICE_CONFIGURATION_FAILURE_MESSAGE,
            }
        result = self._appointment_service.hold_slot(self._request_value("patient"), slot_id)
        if result.get("success"):
            pending.update({"hold_id": result["hold_id"], "selected_slot_id": slot_id, "status": "slot_held"})
            self._repository.update_conversation(conversation["id"], {"pending_booking": pending})
        return result

    def _select_slot(self, requested_date: str, requested_time: str) -> Dict[str, Any]:
        conversation = self._request_value("conversation")
        pending = conversation.get("pending_booking") or {}
        service = pending.get("service") or "General Consultation"
        date_from, date_to = resolve_window(
            requested_date,
            requested_date,
            self._clinic_profile().timezone,
        )
        refreshed = self._find_available_slots(
            service,
            date_from=date_from,
            date_to=date_to,
            time_preference=requested_time,
        )
        if refreshed.get("availability_unavailable"):
            return {
                "success": False,
                "available": False,
                "availability_unavailable": True,
                "error_code": "calendar_unavailable",
                "message": refreshed["message"],
            }
        if refreshed.get("error_code") == "service_not_configured":
            return {
                "success": False,
                "available": False,
                "error_code": "service_not_configured",
                "message": refreshed["message"],
            }
        if not refreshed.get("found"):
            return {
                "success": False,
                "available": False,
                "message": f"{requested_time} is not available on {date_from or requested_date}.",
                "availability": refreshed,
            }
        exact_matches = refreshed.get("slots", [])
        if len(exact_matches) != 1:
            return {
                "success": False,
                "available": False,
                "message": (
                    f"I could not identify exactly one slot for {requested_time} "
                    f"on {date_from or requested_date}. Please specify the exact time, including AM or PM."
                ),
                "availability": refreshed,
            }
        selected = exact_matches[0]
        patient = self._request_value("patient")
        conversation = self._repository.get_or_create_conversation(
            self._request_value("phone"), patient["id"]
        )
        self._request.get()["conversation"] = conversation
        hold = self._hold_slot(selected["slot_id"])
        result = {
            "success": hold.get("success", False),
            "available": hold.get("success", False),
            "selected_slot": selected,
            "hold": hold,
        }
        if hold.get("error_code"):
            result.update({
                "error_code": hold["error_code"],
                "message": hold.get("error") or "Unable to secure this appointment.",
            })
        return result

    def _get_patient_appointments(self) -> Dict[str, Any]:
        return self._appointment_service.list_appointments(self._request_value("patient"))

    def _create_appointment(self, hold_id: str, service: str, patient_name: str,
                             doctor: str | None = None, confirmed: bool = False) -> Dict[str, Any]:
        patient = self._request_value("patient")
        resolved_service, _ = self._resolve_service(service)
        if not resolved_service:
            return {"success": False, "error": "The requested appointment service is not available at this clinic."}
        configured_service = self._configured_service(resolved_service)
        if not configured_service:
            return {
                "success": False,
                "error_code": "service_not_configured",
                "error": PUBLIC_SERVICE_CONFIGURATION_FAILURE_MESSAGE,
            }
        resolved_service = configured_service["name"].strip()
        self._repository.update_patient_name(patient["id"], patient_name)
        result = self._appointment_service.create_appointment(
            patient, hold_id, resolved_service, patient_name, doctor, confirmed
        )
        if result.get("success"):
            # Clear the stale pending_booking so the bot stops re-reporting an
            # already-confirmed hold to the customer.
            conversation = self._request_value("conversation")
            self._repository.update_conversation(conversation["id"], {"pending_booking": {}})
            self._notify_staff(result["appointment"], patient_name)
        return result

    def _cancel_appointment(self, appointment_id: str) -> Dict[str, Any]:
        return self._appointment_service.cancel(self._request_value("patient"), appointment_id)

    def _reschedule_appointment(self, appointment_id: str, slot_id: str, confirmed: bool = False) -> Dict[str, Any]:
        slot_service = slot_id.partition(":")[0]
        if not self._configured_service(slot_service):
            return {
                "success": False,
                "error_code": "service_not_configured",
                "error": PUBLIC_SERVICE_CONFIGURATION_FAILURE_MESSAGE,
            }
        return self._appointment_service.reschedule(
            self._request_value("patient"), appointment_id, slot_id, confirmed
        )

    def _attach_payment_receipt(self, appointment_id: str, media_id: str) -> Dict[str, Any]:
        result = self._appointment_service.attach_receipt(
            self._request_value("patient"), appointment_id, media_id
        )
        if result.get("success"):
            appointment = self._repository.get_patient_appointment(
                appointment_id, self._request_value("patient")["id"]
            )
            if appointment:
                self._notify_staff(appointment, self._request_value("patient").get("full_name"))
        return result

    def _notify_staff(self, appointment: Dict[str, Any], patient_name: str | None) -> None:
        staff = self._repository.list_staff(self._clinic_profile().clinic_id)
        if not staff:
            return
        from bot.core import get_whatsapp_account
        import whatsapp.client as whatsapp

        account = get_whatsapp_account(self._clinic_profile().clinic_id) or {}
        if not account.get("access_token") or not account.get("phone_number_id"):
            return
        appointment = {**appointment, "patient_name": patient_name or "Patient"}
        notifier = NotificationService(
            lambda phone, message: whatsapp.send_message(
                phone,
                message,
                access_token=account.get("access_token"),
                phone_number_id=account.get("phone_number_id"),
            )
        )
        if appointment.get("payment_status") == "receipt_received":
            notifier.payment_receipt_received(appointment, staff)
        else:
            notifier.appointment_booked(appointment, staff)

    def _request_human_help(self, reason: str) -> Dict[str, Any]:
        return self._appointment_service.handoff(
            self._request_value("patient"), self._request_value("conversation")["id"], reason
        )

    def _load_context(self, conversation: Dict[str, Any], patient: Dict[str, Any]) -> ConversationContext:
        pending = conversation.get("pending_booking") or None
        return ConversationContext(
            conversation_id=conversation["id"],
            clinic_id=self._profile.clinic_id,
            patient_id=patient["id"],
            pending_booking=pending,
            active_appointment_id=conversation.get("active_appointment_id"),
        )

    def _messages(self, rows: List[Dict[str, Any]]) -> List[Any]:
        messages = []
        for row in rows[-10:]:
            if row["role"] == "user":
                messages.append(self._HumanMessage(content=row["content"]))
            elif row["role"] == "assistant":
                messages.append(self._AIMessage(content=row["content"]))
        return messages

    def reply(self, phone: str, text: str, has_image: bool = False, media_id: str | None = None,
              provider_message_id: str | None = None) -> AgentResponse:
        if provider_message_id and self._repository.message_exists(provider_message_id):
            return AgentResponse(text="")
        emergency = emergency_response(text)
        patient = self._repository.get_or_create_patient(phone)
        conversation = self._repository.get_or_create_conversation(phone, patient["id"])
        # Fail closed if persistence ever returns records for a different
        # sender. Never let one patient's history or booking context reach
        # another patient's model request.
        if (
            patient.get("phone_number") != phone
            or patient.get("clinic_id") != self._clinic_id
            or conversation.get("phone_number") != phone
            or conversation.get("clinic_id") != self._clinic_id
            or conversation.get("patient_id") != patient.get("id")
        ):
            return AgentResponse(
                text=(
                    "I couldn't safely match this message to your conversation. "
                    "Please try again; no booking action was taken."
                )
            )
        context = self._load_context(conversation, patient)
        if emergency:
            self._repository.add_message(
                conversation["id"],
                {"role": "user", "content": text or "[image attached]", "media_id": media_id, "provider_message_id": provider_message_id},
            )
            return AgentResponse(text=emergency, handoff_requested=True, context=context)

        token = self._request.set({
            "patient": patient,
            "conversation": conversation,
            "phone": phone,
            "clinic_profile": self._profile,
        })
        usage_tracker = OpenAIUsageTracker(config.CHAT_MODEL)

        def save_assistant_message(content: str) -> None:
            self._repository.add_message(
                conversation["id"],
                {
                    "role": "assistant",
                    "content": content,
                    "metadata": {"llm_usage": usage_tracker.report()},
                },
            )

        try:
            # Persist the inbound message first so concurrent/duplicate webhook
            # deliveries can be deduplicated before the LLM call completes.
            try:
                self._repository.add_message(
                    conversation["id"],
                    {"role": "user", "content": text or "[image attached]", "media_id": media_id, "provider_message_id": provider_message_id},
                )
            except Exception:
                pass
            messages = [self._SystemMessage(content=SYSTEM_PROMPT)]
            messages.extend(self._messages(self._repository.list_messages(conversation["id"], limit=10)))
            context_text = json.dumps(context.model_dump(mode="json"), default=str)
            clinic_intro = f"You work at '{self._profile.name}'. The doctor is {self._profile.doctor_name} ({self._profile.doctor_specialty}). "
            attachment = f" Image media ID: {media_id}." if has_image and media_id else " [image attached]." if has_image else ""
            user_text = f"{clinic_intro}Conversation context: {context_text}\nCustomer message: {text or '[image attached]'}{attachment}"
            messages.append(self._HumanMessage(content=user_text))
            tool_records = []

            for _ in range(5):
                response = self._model.invoke(messages)
                usage_tracker.add_response(response)
                messages.append(response)
                if not response.tool_calls:
                    answer = str(response.content)
                    save_assistant_message(answer)
                    return AgentResponse(text=answer, tool_calls=tool_records, context=context)

                for call in response.tool_calls:
                    tool = self._tools_by_name.get(call["name"])
                    result = tool.invoke(call.get("args", {})) if tool else {"success": False, "error": "Unknown tool"}
                    success = result.get("success", True) if isinstance(result, dict) else True
                    record = ToolCallRecord(
                        conversation_id=conversation["id"], tool_name=call["name"],
                        arguments=call.get("args", {}),
                        result=ToolResult(tool_name=call["name"], success=success, data={"result": result}),
                    )
                    tool_records.append(record)
                    self._repository.add_tool_log({"clinic_id": self._clinic_profile().clinic_id, "conversation_id": conversation["id"], "tool_name": call["name"], "arguments": call.get("args", {}), "result": result})
                    messages.append(self._ToolMessage(content=json.dumps(result, default=str), tool_call_id=call["id"]))
                    if isinstance(result, dict) and result.get("error_code") in {
                        "calendar_unavailable",
                        "service_not_configured",
                        "booking_unavailable",
                    }:
                        # Do not ask the model to reinterpret unavailable data
                        # or continue toward booking.
                        answer = result.get("message") or result.get("error") or PUBLIC_AVAILABILITY_FAILURE_MESSAGE
                        save_assistant_message(answer)
                        return AgentResponse(
                            text=answer,
                            tool_calls=tool_records,
                            context=context,
                        )

            answer = "I’m having trouble completing that right now. I’ll connect you with our clinic team."
            save_assistant_message(answer)
            return AgentResponse(text=answer, tool_calls=tool_records, handoff_requested=True, context=context)
        finally:
            if usage_tracker.calls:
                log_message_usage(conversation["id"], usage_tracker.report())
            self._request.reset(token)
