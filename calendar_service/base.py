from abc import ABC, abstractmethod
from datetime import datetime
from typing import List, Optional


PUBLIC_AVAILABILITY_FAILURE_MESSAGE = (
    "I can't safely check appointment times right now. Please try again shortly "
    "or contact the clinic."
)


class CalendarAvailabilityError(RuntimeError):
    """Availability could not be verified; callers must not assume free time."""

    def __init__(self, message: str, *, retryable: bool, status_code: int | None = None):
        super().__init__(message)
        self.retryable = retryable
        self.status_code = status_code
        self.error_code = "calendar_unavailable"


class CalendarService(ABC):
    """Any calendar backend (mock or real Google Calendar) implements this."""

    @abstractmethod
    def get_available_slots(self, service_name: str, limit: int = 3) -> List[datetime]:
        """Return the next `limit` open slots for a given service."""
        raise NotImplementedError

    @abstractmethod
    def book_slot(
        self,
        service_name: str,
        slot: datetime,
        customer_name: str,
        customer_phone: str,
    ) -> str:
        """Book the slot and return an event id / confirmation reference."""
        raise NotImplementedError

    def cancel_event(self, event_id: str) -> None:
        raise NotImplementedError

    def reschedule_event(self, event_id: str, start, end) -> str:
        raise NotImplementedError
