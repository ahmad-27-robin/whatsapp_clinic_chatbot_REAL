from datetime import datetime, timedelta, timezone

from bot.local_repository import LocalRepository


def _repository() -> LocalRepository:
    repository = LocalRepository.__new__(LocalRepository)
    repository.clinic_id = "clinic-a"
    repository.holds = {}
    return repository


def _hold_values(slot_start: datetime, expires_at: datetime, **overrides):
    values = {
        "clinic_id": "clinic-a",
        "patient_id": "patient-1",
        "slot_id": "consultation:slot",
        "service": "consultation",
        "slot_start": slot_start.isoformat(),
        "slot_end": (slot_start + timedelta(minutes=30)).isoformat(),
        "expires_at": expires_at.isoformat(),
    }
    values.update(overrides)
    return values


def test_expired_hold_is_removed_and_same_slot_can_be_held_again():
    repository = _repository()
    slot_start = datetime.now(timezone.utc) + timedelta(days=1)
    expired = repository.create_hold(
        _hold_values(slot_start, datetime.now(timezone.utc) - timedelta(minutes=1))
    )

    replacement = repository.create_hold(
        _hold_values(slot_start, datetime.now(timezone.utc) + timedelta(minutes=10), patient_id="patient-2")
    )

    assert replacement is not None
    assert expired["id"] not in repository.holds
    assert repository.get_hold(replacement["id"], "patient-2") == replacement


def test_active_hold_still_blocks_the_same_slot():
    repository = _repository()
    slot_start = datetime.now(timezone.utc) + timedelta(days=1)
    first = repository.create_hold(
        _hold_values(slot_start, datetime.now(timezone.utc) + timedelta(minutes=10))
    )

    second = repository.create_hold(
        _hold_values(slot_start, datetime.now(timezone.utc) + timedelta(minutes=10), patient_id="patient-2")
    )

    assert first is not None
    assert second is None
    assert len(repository.holds) == 1
