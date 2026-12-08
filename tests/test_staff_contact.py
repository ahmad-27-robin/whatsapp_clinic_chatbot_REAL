from contextvars import ContextVar
from types import SimpleNamespace

from bot.agent import ClinicAgent


class FakeStaffRepository:
    def __init__(self, staff):
        self.staff = staff
        self.requested_clinic_id = None

    def list_staff(self, clinic_id):
        self.requested_clinic_id = clinic_id
        return self.staff


def make_agent(staff):
    agent = ClinicAgent.__new__(ClinicAgent)
    agent._repository = FakeStaffRepository(staff)
    agent._request = ContextVar("test_staff_contact_request", default=None)
    agent._request.set({"clinic_profile": SimpleNamespace(clinic_id="clinic-123")})
    return agent


def test_staff_contact_prefers_receptionist_and_uses_current_clinic():
    agent = make_agent([
        {"role": "doctor", "full_name": "Doctor", "phone_number": "+100"},
        {"role": "admin", "full_name": "Admin", "phone_number": "+200"},
        {"role": "receptionist", "full_name": "Front Desk", "phone_number": "+300"},
    ])

    result = agent._get_staff_contact()

    assert result == {
        "success": True,
        "contact": {
            "name": "Front Desk",
            "role": "receptionist",
            "phone_number": "+300",
        },
    }
    assert agent._repository.requested_clinic_id == "clinic-123"


def test_staff_contact_uses_admin_if_receptionist_has_no_number():
    agent = make_agent([
        {"role": "receptionist", "full_name": "Front Desk", "phone_number": ""},
        {"role": "admin", "full_name": "Clinic Admin", "phone_number": "+200"},
    ])

    result = agent._get_staff_contact()

    assert result["success"] is True
    assert result["contact"]["phone_number"] == "+200"
    assert result["contact"]["role"] == "admin"


def test_staff_contact_does_not_expose_doctor_number_as_reception():
    agent = make_agent([
        {"role": "doctor", "full_name": "Doctor", "phone_number": "+100"},
        {"role": "payment_reviewer", "full_name": "Reviewer", "phone_number": "+400"},
    ])

    result = agent._get_staff_contact()

    assert result == {
        "success": False,
        "error": "No staff contact is currently available.",
    }
