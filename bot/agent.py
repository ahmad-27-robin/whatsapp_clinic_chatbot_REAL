"""Natural clinic agent using an LLM and persistent, validated tools."""

import json
import re
from contextvars import ContextVar
from datetime import datetime, timezone
from typing import Any, Dict, List
from uuid import uuid4

import config
from bot.appointment_service import AppointmentService
from bot.date_resolver import resolve_window
from bot.guardrails import emergency_response
from bot.prompts import SYSTEM_PROMPT
from bot.rag import get_faq_answerer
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
    ToolCallRecord,
    ToolResult,
)


class ClinicAgent:
    """Conversation layer; tools perform all external actions safely."""

    def __init__(self):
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
        self._repository = get_repository()
        self._faq_answerer = get_faq_answerer()
        self._appointment_service = AppointmentService(self._repository, get_calendar())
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

    def _build_tools(self, structured_tool):
        return [
            structured_tool.from_function(self._search_knowledge, name="search_knowledge", description="Search approved clinic documents for factual answers.", args_schema=KnowledgeSearchInput),
            structured_tool.from_function(self._get_clinic_profile, name="get_clinic_profile", description="Get the configured single doctor, specialty, regular schedule, and clinic services.", args_schema=ClinicProfileInput),
            structured_tool.from_function(self._get_services, name="get_services", description="List services and prices offered by this clinic.", args_schema=ServicesInput),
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
        return self._faq_answerer.search(question, clinic_id=config.CLINIC_ID).model_dump(mode="json")

    def _get_services(self, clinic_id: str) -> Dict[str, Any]:
        if clinic_id != config.CLINIC_ID:
            return {"success": False, "error": "Unknown clinic"}
        return {
            "services": [
                {"name": "General Consultation", "price": 1500, "duration_minutes": 30},
            ]
        }

    def _get_clinic_profile(self) -> Dict[str, Any]:
        weekday_names = [
            "Monday", "Tuesday", "Wednesday", "Thursday",
            "Friday", "Saturday", "Sunday",
        ]
        return {
            "doctor": {
                "name": config.CLINIC_DOCTOR_NAME,
                "specialty": config.CLINIC_DOCTOR_SPECIALTY,
            },
            "regular_schedule": {
                "days": [weekday_names[day] for day in config.CLINIC_WORKING_DAYS],
                "open": config.CLINIC_OPEN_TIME,
                "close": config.CLINIC_CLOSE_TIME,
                "timezone": config.CLINIC_TIMEZONE,
            },
            "services": self._get_services(config.CLINIC_ID)["services"],
            "appointment_modes": ["teleconsult"] if config.TELECONSULT_ENABLED else ["in_person"],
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
        service_details = next(
            item for item in self._get_services(config.CLINIC_ID)["services"]
            if item["name"].lower() == (resolved_service or service).lower()
        ) if resolved_service else None
        if not resolved_service:
            return {
                "found": False,
                "requested_service": service,
                "available_services": ["General Consultation"],
                "appointment_modes": ["teleconsult"] if config.TELECONSULT_ENABLED else ["in_person"],
                "message": "The clinic does not have a matching service. Do not invent one.",
            }

        date_from, date_to = resolve_window(date_from, date_to)
        slots = self._appointment_service.calendar.get_available_slots(resolved_service, limit=50)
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
                           "doctor": config.CLINIC_DOCTOR_NAME,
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
        availability_lines = []
        for day, day_slots in by_date.items():
            date_label = datetime.fromisoformat(day).strftime("%A, %d %b %Y")
            times = ", ".join(item["display"].split(" at ")[-1] for item in day_slots)
            availability_lines.append(
                f"{date_label}: {times}. Next/latest available: "
                f"{day_slots[0]['display'].split(' at ')[-1]}."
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
            "appointment_modes": ["teleconsult"] if config.TELECONSULT_ENABLED else ["in_person"],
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
        for fmt in ("%I:%M %p", "%I %p", "%H:%M"):
            try:
                requested = datetime.strptime(value, fmt).time()
                return slot.hour == requested.hour and slot.minute == requested.minute
            except ValueError:
                continue
        return True

    def _hold_slot(self, slot_id: str) -> Dict[str, Any]:
        conversation = self._request_value("conversation")
        pending = conversation.get("pending_booking") or {}
        allowed = {item.get("slot_id") for item in pending.get("available_slots", [])}
        if not allowed or slot_id not in allowed:
            return {
                "success": False,
                "error": "That slot was not in the latest availability result. Please search again.",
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
        date_from, date_to = resolve_window(requested_date, requested_date)
        refreshed = self._find_available_slots(
            service,
            date_from=date_from,
            date_to=date_to,
            time_preference=requested_time,
        )
        if not refreshed.get("found"):
            return {
                "success": False,
                "available": False,
                "message": f"{requested_time} is not available on {date_from or requested_date}.",
                "availability": refreshed,
            }
        selected = refreshed["slots"][0]
        patient = self._request_value("patient")
        conversation = self._repository.get_or_create_conversation(
            self._request_value("phone"), patient["id"]
        )
        self._request.get()["conversation"] = conversation
        hold = self._hold_slot(selected["slot_id"])
        return {
            "success": hold.get("success", False),
            "available": hold.get("success", False),
            "selected_slot": selected,
            "hold": hold,
        }

    def _get_patient_appointments(self) -> Dict[str, Any]:
        return self._appointment_service.list_appointments(self._request_value("patient"))

    def _create_appointment(self, hold_id: str, service: str, patient_name: str,
                             doctor: str | None = None, confirmed: bool = False) -> Dict[str, Any]:
        patient = self._request_value("patient")
        resolved_service, _ = self._resolve_service(service)
        if not resolved_service:
            return {"success": False, "error": "The clinic only offers General Consultation."}
        self._repository.update_patient_name(patient["id"], patient_name)
        return self._appointment_service.create_appointment(
            patient, hold_id, resolved_service, patient_name, doctor, confirmed
        )

    def _cancel_appointment(self, appointment_id: str) -> Dict[str, Any]:
        return self._appointment_service.cancel(self._request_value("patient"), appointment_id)

    def _reschedule_appointment(self, appointment_id: str, slot_id: str, confirmed: bool = False) -> Dict[str, Any]:
        return self._appointment_service.reschedule(
            self._request_value("patient"), appointment_id, slot_id, confirmed
        )

    def _attach_payment_receipt(self, appointment_id: str, media_id: str) -> Dict[str, Any]:
        return self._appointment_service.attach_receipt(
            self._request_value("patient"), appointment_id, media_id
        )

    def _request_human_help(self, reason: str) -> Dict[str, Any]:
        return self._appointment_service.handoff(
            self._request_value("patient"), self._request_value("conversation")["id"], reason
        )

    def _load_context(self, conversation: Dict[str, Any], patient: Dict[str, Any]) -> ConversationContext:
        pending = conversation.get("pending_booking") or None
        return ConversationContext(
            conversation_id=conversation["id"],
            clinic_id=config.CLINIC_ID,
            patient_id=patient["id"],
            pending_booking=pending,
            active_appointment_id=conversation.get("active_appointment_id"),
        )

    def _messages(self, rows: List[Dict[str, Any]]) -> List[Any]:
        messages = []
        for row in rows[-20:]:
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
        context = self._load_context(conversation, patient)
        if emergency:
            return AgentResponse(text=emergency, handoff_requested=True, context=context)

        token = self._request.set({"patient": patient, "conversation": conversation, "phone": phone})
        try:
            messages = [self._SystemMessage(content=SYSTEM_PROMPT)]
            messages.extend(self._messages(self._repository.list_messages(conversation["id"])))
            context_text = json.dumps(context.model_dump(mode="json"), default=str)
            attachment = f" Image media ID: {media_id}." if has_image and media_id else " [image attached]." if has_image else ""
            user_text = f"Conversation context: {context_text}\nCustomer message: {text or '[image attached]'}{attachment}"
            messages.append(self._HumanMessage(content=user_text))
            tool_records = []

            for _ in range(5):
                response = self._model.invoke(messages)
                messages.append(response)
                if not response.tool_calls:
                    answer = str(response.content)
                    self._repository.add_message(conversation["id"], {"role": "user", "content": text or "[image attached]", "media_id": media_id, "provider_message_id": provider_message_id})
                    self._repository.add_message(conversation["id"], {"role": "assistant", "content": answer})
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
                    self._repository.add_tool_log({"clinic_id": config.CLINIC_ID, "conversation_id": conversation["id"], "tool_name": call["name"], "arguments": call.get("args", {}), "result": result})
                    messages.append(self._ToolMessage(content=json.dumps(result, default=str), tool_call_id=call["id"]))

            return AgentResponse(text="I’m having trouble completing that right now. I’ll connect you with our clinic team.", tool_calls=tool_records, handoff_requested=True, context=context)
        finally:
            self._request.reset(token)
