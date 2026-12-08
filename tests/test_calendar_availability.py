from contextvars import ContextVar
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from bot.agent import ClinicAgent
from bot.appointment_service import AppointmentService
from bot.clinic_profile import ClinicProfile
from calendar_service.base import CalendarAvailabilityError
from calendar_service.google_calendar import GoogleCalendar


class FakeFreebusyQuery:
    def __init__(self, result=None, error=None):
        self.result = result
        self.error = error
        self.retries = None

    def execute(self, num_retries=0):
        self.retries = num_retries
        if self.error:
            raise self.error
        return self.result


class FakeCalendarService:
    def __init__(self, query):
        self.freebusy_query = query

    def freebusy(self):
        return self

    def query(self, body):
        return self.freebusy_query


def _google_calendar(query):
    calendar = GoogleCalendar.__new__(GoogleCalendar)
    calendar.service = FakeCalendarService(query)
    calendar.calendar_id = "clinic-calendar"
    return calendar


def test_google_freebusy_retries_then_raises_instead_of_returning_empty_busy():
    query = FakeFreebusyQuery(error=TimeoutError("network timeout"))
    calendar = _google_calendar(query)

    with pytest.raises(CalendarAvailabilityError) as raised:
        calendar._busy_times(datetime.now(timezone.utc), datetime.now(timezone.utc) + timedelta(days=1))

    assert query.retries == 1
    assert raised.value.retryable is True
    assert raised.value.error_code == "calendar_unavailable"


def test_google_freebusy_classifies_permanent_authentication_failures():
    auth_error = RuntimeError("authentication expired")
    auth_error.resp = SimpleNamespace(status=401)
    query = FakeFreebusyQuery(error=auth_error)

    with pytest.raises(CalendarAvailabilityError) as raised:
        _google_calendar(query)._busy_times(
            datetime.now(timezone.utc), datetime.now(timezone.utc) + timedelta(days=1)
        )

    assert raised.value.retryable is False
    assert raised.value.status_code == 401


def test_google_freebusy_calendar_level_error_is_not_treated_as_free():
    calendar = _google_calendar(FakeFreebusyQuery(result={
        "calendars": {
            "clinic-calendar": {
                "errors": [{"domain": "calendar", "reason": "notFound"}],
                "busy": [],
            }
        }
    }))

    with pytest.raises(CalendarAvailabilityError):
        calendar._busy_times(datetime.now(timezone.utc), datetime.now(timezone.utc) + timedelta(days=1))


def test_google_freebusy_returns_empty_only_for_a_valid_empty_busy_response():
    calendar = _google_calendar(FakeFreebusyQuery(result={
        "calendars": {"clinic-calendar": {"busy": []}}
    }))

    assert calendar._busy_times(
        datetime.now(timezone.utc), datetime.now(timezone.utc) + timedelta(days=1)
    ) == []


class FailingCalendar:
    def get_available_slots(self, *_args, **_kwargs):
        raise CalendarAvailabilityError("Calendar unavailable", retryable=True)


class HoldTrackingRepository:
    def __init__(self):
        self.hold_attempts = 0
        self.appointment_attempts = 0

    def get_hold(self, hold_id, patient_id):
        return {
            "id": hold_id,
            "patient_id": patient_id,
            "slot_start": (datetime.now(timezone.utc) + timedelta(days=1)).isoformat(),
            "slot_end": (datetime.now(timezone.utc) + timedelta(days=1, minutes=30)).isoformat(),
            "expires_at": (datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat(),
        }

    def create_hold(self, _values):
        self.hold_attempts += 1
        return {"id": "hold"}

    def create_appointment(self, _values):
        self.appointment_attempts += 1
        return {"id": "appointment"}


def test_hold_slot_fails_closed_without_creating_a_hold_when_calendar_is_down():
    profile = ClinicProfile.from_config("clinic-a")
    repository = HoldTrackingRepository()
    service = AppointmentService(repository, FailingCalendar(), profile)
    patient = {"id": "patient-a", "phone_number": "+100"}
    slot = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()

    result = service.hold_slot(patient, f"general consultation:{slot}")

    assert result["success"] is False
    assert result["error_code"] == "calendar_unavailable"
    assert repository.hold_attempts == 0


def test_create_appointment_fails_closed_when_final_calendar_check_fails():
    profile = ClinicProfile.from_config("clinic-a")
    repository = HoldTrackingRepository()
    service = AppointmentService(repository, FailingCalendar(), profile)
    patient = {"id": "patient-a", "phone_number": "+100"}

    result = service.create_appointment(
        patient,
        hold_id="hold-a",
        service="General Consultation",
        patient_name="Patient A",
        doctor=None,
        confirmed=True,
    )

    assert result["success"] is False
    assert result["error_code"] == "calendar_unavailable"
    assert repository.appointment_attempts == 0


class ConversationRepository:
    def __init__(self):
        self.updates = []

    def update_conversation(self, conversation_id, values):
        self.updates.append((conversation_id, values))


def test_slot_search_marks_calendar_outage_separately_from_no_slots():
    profile = ClinicProfile.from_config("clinic-a")
    repository = ConversationRepository()
    agent = ClinicAgent.__new__(ClinicAgent)
    agent._clinic_id = profile.clinic_id
    agent._profile = profile
    agent._repository = repository
    agent._appointment_service = SimpleNamespace(calendar=FailingCalendar())
    agent._request = ContextVar("test_agent_request")
    token = agent._request.set({
        "clinic_profile": profile,
        "conversation": {"id": "conversation-a"},
    })
    try:
        result = agent._find_available_slots("General Consultation")
    finally:
        agent._request.reset(token)

    assert result["availability_unavailable"] is True
    assert result["found"] is False
    assert result["slots"] == []
    assert "safely check" in result["message"]
    assert repository.updates[0][1]["pending_booking"]["status"] == "availability_unavailable"
