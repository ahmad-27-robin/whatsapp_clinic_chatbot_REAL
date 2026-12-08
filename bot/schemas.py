"""Typed domain and agent contracts.

These models are deliberately independent from the current in-memory state
machine. They can be used by the future agent tools, repositories, and API
handlers without changing the prototype behavior yet.
"""

from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class AppointmentStatus(str, Enum):
    PENDING = "pending"
    HELD = "held"
    CONFIRMED = "confirmed"
    CANCELLED = "cancelled"
    COMPLETED = "completed"
    NO_SHOW = "no_show"


class PaymentStatus(str, Enum):
    NOT_REQUIRED = "not_required"
    AWAITING_RECEIPT = "awaiting_receipt"
    RECEIPT_RECEIVED = "receipt_received"
    VERIFIED = "verified"
    REJECTED = "rejected"


class HandoffStatus(str, Enum):
    NONE = "none"
    REQUESTED = "requested"
    ASSIGNED = "assigned"
    RESOLVED = "resolved"


class MessageRole(str, Enum):
    USER = "user"
    ASSISTANT = "assistant"
    TOOL = "tool"
    SYSTEM = "system"


class Patient(BaseModel):
    id: Optional[str] = None
    clinic_id: str
    phone_number: str = Field(min_length=3)
    full_name: Optional[str] = None
    language: Optional[str] = None
    created_at: datetime = Field(default_factory=datetime.utcnow)


class ConversationMessage(BaseModel):
    id: Optional[str] = None
    conversation_id: str
    role: MessageRole
    content: str = ""
    provider_message_id: Optional[str] = None
    media_id: Optional[str] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=datetime.utcnow)


class AppointmentSlot(BaseModel):
    id: str
    start: datetime
    end: datetime
    service: Optional[str] = None
    doctor: Optional[str] = None
    held_until: Optional[datetime] = None


class PendingBooking(BaseModel):
    service: Optional[str] = None
    doctor: Optional[str] = None
    preferred_date: Optional[str] = None
    preferred_time: Optional[str] = None
    proposed_slots: List[AppointmentSlot] = Field(default_factory=list)
    selected_slot_id: Optional[str] = None
    patient_name: Optional[str] = None
    hold_id: Optional[str] = None
    status: str = "collecting_details"
    availability_snapshot_id: Optional[str] = None
    available_slots: List[Dict[str, Any]] = Field(default_factory=list)
    earliest_slot_id: Optional[str] = None
    latest_slot_id: Optional[str] = None
    searched_date_from: Optional[str] = None
    searched_date_to: Optional[str] = None


class Appointment(BaseModel):
    id: Optional[str] = None
    clinic_id: str
    patient_id: str
    service: str
    doctor: Optional[str] = None
    slot_start: datetime
    slot_end: datetime
    status: AppointmentStatus = AppointmentStatus.PENDING
    payment_status: PaymentStatus = PaymentStatus.NOT_REQUIRED
    calendar_event_id: Optional[str] = None
    confirmation_reference: Optional[str] = None
    created_at: datetime = Field(default_factory=datetime.utcnow)


class PaymentReceipt(BaseModel):
    id: Optional[str] = None
    appointment_id: str
    patient_id: str
    media_id: str
    status: PaymentStatus = PaymentStatus.RECEIPT_RECEIVED
    reviewer_note: Optional[str] = None
    received_at: datetime = Field(default_factory=datetime.utcnow)
    verified_at: Optional[datetime] = None


class ConversationContext(BaseModel):
    conversation_id: str
    clinic_id: str
    patient_id: Optional[str] = None
    pending_booking: Optional[PendingBooking] = None
    active_appointment_id: Optional[str] = None
    handoff_status: HandoffStatus = HandoffStatus.NONE
    last_updated_at: datetime = Field(default_factory=datetime.utcnow)


class ToolResult(BaseModel):
    tool_name: str
    success: bool
    data: Dict[str, Any] = Field(default_factory=dict)
    error_code: Optional[str] = None
    error_message: Optional[str] = None
    requires_confirmation: bool = False


class ToolCallRecord(BaseModel):
    id: Optional[str] = None
    conversation_id: str
    tool_name: str
    arguments: Dict[str, Any] = Field(default_factory=dict)
    result: Optional[ToolResult] = None
    created_at: datetime = Field(default_factory=datetime.utcnow)


class AgentResponse(BaseModel):
    text: str
    tool_calls: List[ToolCallRecord] = Field(default_factory=list)
    handoff_requested: bool = False
    context: Optional[ConversationContext] = None


# LLM tool argument contracts. The agent may request these actions, but the
# tool implementations still validate permissions and business rules.
class KnowledgeSearchInput(BaseModel):
    question: str = Field(min_length=2)


class KnowledgeSource(BaseModel):
    title: str
    content: str
    source: str
    clinic_id: str
    document_type: str
    language: str
    version: str
    relevance: float = 0.0


class KnowledgeSearchResult(BaseModel):
    found: bool
    question: str
    sources: List[KnowledgeSource] = Field(default_factory=list)
    confidence: float = 0.0
    fallback: Optional[str] = None


class ServicesInput(BaseModel):
    clinic_id: str


class ClinicProfileInput(BaseModel):
    pass


class StaffContactInput(BaseModel):
    pass


class SlotSearchInput(BaseModel):
    service: str = Field(min_length=2)
    date_from: Optional[str] = None
    date_to: Optional[str] = None
    time_preference: Optional[str] = None


class SelectSlotInput(BaseModel):
    requested_date: str = Field(min_length=2)
    requested_time: str = Field(min_length=2)


class HoldSlotInput(BaseModel):
    slot_id: str


class PatientAppointmentsInput(BaseModel):
    pass


class CreateAppointmentInput(BaseModel):
    hold_id: str
    service: str = Field(min_length=2)
    doctor: Optional[str] = None
    patient_name: str = Field(min_length=2)
    confirmed: bool = False


class AppointmentActionInput(BaseModel):
    appointment_id: str


class RescheduleInput(BaseModel):
    appointment_id: str
    slot_id: str
    confirmed: bool = False


class PaymentReceiptInput(BaseModel):
    appointment_id: str
    media_id: str


class HumanHelpInput(BaseModel):
    reason: str = Field(min_length=2)
