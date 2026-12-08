from contextvars import ContextVar

from bot.agent import ClinicAgent
from bot.clinic_profile import ClinicProfile


class ConversationRepository:
    def __init__(self):
        self.conversation_updates = []
        self.patient_name_updates = 0

    def update_conversation(self, conversation_id, values):
        self.conversation_updates.append((conversation_id, values))

    def update_patient_name(self, patient_id, name):
        self.patient_name_updates += 1


def _agent_without_general_consultation():
    profile = ClinicProfile.from_mapping(
        {
            "services": (
                {"name": "Dental Checkup", "price": 2500, "duration_minutes": 45},
            )
        },
        clinic_id="clinic-a",
    )
    repository = ConversationRepository()
    agent = ClinicAgent.__new__(ClinicAgent)
    agent._clinic_id = profile.clinic_id
    agent._profile = profile
    agent._repository = repository
    agent._request = ContextVar("test_service_configuration")
    agent._request.set({
        "clinic_profile": profile,
        "conversation": {"id": "conversation-a", "pending_booking": {"hold_id": "hold-stale"}},
        "patient": {"id": "patient-a", "phone_number": "+100"},
    })
    return agent, repository


def test_slot_search_returns_service_configuration_error_instead_of_stop_iteration():
    agent, repository = _agent_without_general_consultation()

    result = agent._find_available_slots("General Consultation")

    assert result["found"] is False
    assert result["error_code"] == "service_not_configured"
    assert result["available_services"] == ["Dental Checkup"]
    assert "currently configured" in result["message"]
    pending = repository.conversation_updates[0][1]["pending_booking"]
    assert pending["status"] == "service_not_configured"
    assert pending["available_slots"] == []
    assert pending["hold_id"] == "hold-stale"


def test_stale_hold_cannot_be_booked_after_its_service_is_removed_from_configuration():
    agent, repository = _agent_without_general_consultation()

    result = agent._create_appointment(
        hold_id="hold-stale",
        service="General Consultation",
        patient_name="Patient A",
        confirmed=True,
    )

    assert result["success"] is False
    assert result["error_code"] == "service_not_configured"
    assert repository.patient_name_updates == 0
