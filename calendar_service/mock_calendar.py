from datetime import datetime, timedelta
from typing import Dict, List
from zoneinfo import ZoneInfo
import config
from bot.clinic_profile import ClinicProfile
from calendar_service.base import CalendarService


class MockCalendar(CalendarService):
    """
    In-memory fake calendar. Generates a few upcoming slots per service so you
    can test the full booking conversation without any Google account.
    """

    def __init__(self, profile: ClinicProfile):
        self.profile = profile
        now = datetime.now(
            ZoneInfo(self.profile.timezone)
        ).replace(minute=0, second=0, microsecond=0)
        # Generate slots for the next three configured working days.
        self._slots: Dict[str, List[datetime]] = {}
        for service in ["general consultation", "dental checkup", "skin consultation"]:
            slots = []
            day = now
            working_days = 0
            while working_days < 3:
                day += timedelta(days=1)
                if day.weekday() not in self.profile.working_days:
                    continue
                open_hour, open_minute = (int(part) for part in self.profile.open_time.split(":"))
                close_hour, close_minute = (int(part) for part in self.profile.close_time.split(":"))
                candidate = day.replace(hour=open_hour, minute=open_minute)
                close = day.replace(hour=close_hour, minute=close_minute)
                while candidate + timedelta(minutes=self.profile.appointment_duration_min) <= close:
                    slots.append(candidate)
                    candidate += timedelta(minutes=self.profile.appointment_duration_min)
                working_days += 1
            self._slots[service.lower()] = slots
        self._booked: Dict[str, dict] = {}

    def get_available_slots(self, service_name: str, limit: int = 3):
        key = service_name.lower().strip()
        slots = self._slots.get(key, [])
        return sorted(slots)[:limit]

    def book_slot(self, service_name: str, slot: datetime, customer_name: str, customer_phone: str) -> str:
        key = service_name.lower().strip()
        if key in self._slots and slot in self._slots[key]:
            self._slots[key].remove(slot)
        event_id = f"mock-{len(self._booked) + 1}"
        self._booked[event_id] = {
            "service": service_name,
            "slot": slot,
            "customer_name": customer_name,
            "customer_phone": customer_phone,
        }
        return event_id

    def cancel_event(self, event_id: str) -> None:
        appointment = self._booked.pop(event_id, None)
        if appointment:
            self._slots.setdefault(appointment["service"].lower(), []).append(appointment["slot"])

    def reschedule_event(self, event_id: str, start: datetime, end: datetime) -> str:
        if event_id not in self._booked:
            raise ValueError("Unknown mock event")
        self._booked[event_id]["slot"] = start
        return event_id
