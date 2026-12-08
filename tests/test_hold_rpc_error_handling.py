from datetime import datetime, timedelta, timezone

from bot.appointment_service import AppointmentService
from bot.clinic_profile import ClinicProfile
from bot.repositories import HoldRPCNotInstalled, SupabaseRepository


class MissingRPCApiError(Exception):
    code = "PGRST202"


class FailingRPC:
    def execute(self):
        raise MissingRPCApiError("Function is absent from schema cache")


class SupabaseClientWithMissingHoldRPC:
    def rpc(self, function_name, params):
        assert function_name == "create_appointment_hold"
        assert "hold_data" in params
        return FailingRPC()


def test_missing_hold_rpc_is_mapped_to_a_clear_setup_error():
    repository = SupabaseRepository.__new__(SupabaseRepository)
    repository.client = SupabaseClientWithMissingHoldRPC()

    try:
        repository.create_hold({"clinic_id": "clinic-a"})
    except HoldRPCNotInstalled as exc:
        assert "migration" in str(exc)
    else:
        raise AssertionError("Missing RPC should not be treated as an occupied slot")


class RepositoryWithMissingHoldRPC:
    def create_hold(self, _values):
        raise HoldRPCNotInstalled("Apply the hold migration")


class AvailableCalendar:
    def __init__(self, slot):
        self.slot = slot

    def get_available_slots(self, _service, limit=50):
        return [self.slot]


def test_missing_hold_rpc_returns_booking_unavailable_instead_of_webhook_crash():
    profile = ClinicProfile.from_config("clinic-a")
    slot = datetime.now(timezone.utc) + timedelta(days=1)
    service = AppointmentService(
        RepositoryWithMissingHoldRPC(),
        AvailableCalendar(slot),
        profile,
    )

    result = service.hold_slot(
        {"id": "patient-a", "phone_number": "+100"},
        f"general consultation:{slot.isoformat()}",
    )

    assert result["success"] is False
    assert result["error_code"] == "booking_unavailable"
    assert "secure that appointment" in result["error"]
