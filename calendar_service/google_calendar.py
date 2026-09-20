"""
Real Google Calendar integration.

Setup required before this works:
1. Go to console.cloud.google.com -> create a project.
2. Enable the "Google Calendar API" for that project.
3. Create a Service Account (IAM & Admin -> Service Accounts), and download its
   JSON key file. Save it as service_account.json in this project (or point
   GOOGLE_SERVICE_ACCOUNT_FILE at it).
4. Open Google Calendar (the clinic's calendar) -> Settings -> "Share with
   specific people" -> add the service account's email (looks like
   xxx@xxx.iam.gserviceaccount.com) with "Make changes to events" permission.
5. Set GOOGLE_CALENDAR_ID in .env (the clinic's calendar ID, found in Calendar
   Settings -> Integrate calendar -> Calendar ID. "primary" works if it's the
   service account's own calendar, but normally you'll use the clinic's real
   calendar ID).

This module imports the Google client libraries lazily (inside __init__) so
that mock-mode testing doesn't require them to be installed at all.
"""

from datetime import datetime, timedelta, time, timezone
from typing import List
from zoneinfo import ZoneInfo

import config
from calendar_service.base import CalendarService

DAYS_TO_LOOK_AHEAD = 7


class GoogleCalendar(CalendarService):
    def __init__(self):
        from google.oauth2 import service_account
        from googleapiclient.discovery import build

        creds = service_account.Credentials.from_service_account_file(
            config.GOOGLE_SERVICE_ACCOUNT_FILE,
            scopes=["https://www.googleapis.com/auth/calendar"],
        )
        self.service = build("calendar", "v3", credentials=creds)
        self.calendar_id = config.GOOGLE_CALENDAR_ID

    def _busy_times(self, time_min: datetime, time_max: datetime):
        body = {
            "timeMin": time_min.astimezone(timezone.utc).isoformat(),
            "timeMax": time_max.astimezone(timezone.utc).isoformat(),
            "items": [{"id": self.calendar_id}],
        }
        result = self.service.freebusy().query(body=body).execute()
        return result["calendars"][self.calendar_id]["busy"]

    def get_available_slots(self, service_name: str, limit: int = 3) -> List[datetime]:
        clinic_zone = ZoneInfo(config.CLINIC_TIMEZONE)
        now = datetime.now(clinic_zone)
        busy = self._busy_times(now, now + timedelta(days=DAYS_TO_LOOK_AHEAD))
        busy_ranges = [
            (datetime.fromisoformat(b["start"].replace("Z", "+00:00")).astimezone(clinic_zone),
             datetime.fromisoformat(b["end"].replace("Z", "+00:00")).astimezone(clinic_zone))
            for b in busy
        ]

        available = []
        day = now.date()
        for _ in range(DAYS_TO_LOOK_AHEAD):
            if day.weekday() not in config.CLINIC_WORKING_DAYS:
                day += timedelta(days=1)
                continue
            open_time = time.fromisoformat(config.CLINIC_OPEN_TIME)
            close_time = time.fromisoformat(config.CLINIC_CLOSE_TIME)
            candidate = datetime.combine(day, open_time, tzinfo=clinic_zone)
            close = datetime.combine(day, close_time, tzinfo=clinic_zone)
            while candidate + timedelta(minutes=config.APPOINTMENT_DURATION_MIN) <= close:
                if candidate <= now:
                    candidate += timedelta(minutes=config.APPOINTMENT_DURATION_MIN)
                    continue
                candidate_end = candidate + timedelta(minutes=config.APPOINTMENT_DURATION_MIN)
                overlaps = any(candidate < b_end and candidate_end > b_start for b_start, b_end in busy_ranges)
                if not overlaps:
                    available.append(candidate)
                if len(available) >= limit:
                    return available
                candidate += timedelta(minutes=config.APPOINTMENT_DURATION_MIN)
            day += timedelta(days=1)
        return available

    def book_slot(self, service_name: str, slot: datetime, customer_name: str, customer_phone: str) -> str:
        event = {
            "summary": f"{service_name} - {customer_name}",
            "description": f"Booked via WhatsApp bot. Customer phone: {customer_phone}",
            "start": {"dateTime": slot.isoformat(), "timeZone": "Asia/Karachi"},
            "end": {
                "dateTime": (slot + timedelta(minutes=config.APPOINTMENT_DURATION_MIN)).isoformat(),
                "timeZone": "Asia/Karachi",
            },
        }
        created = self.service.events().insert(calendarId=self.calendar_id, body=event).execute()
        return created["id"]

    def cancel_event(self, event_id: str) -> None:
        self.service.events().delete(calendarId=self.calendar_id, eventId=event_id).execute()

    def reschedule_event(self, event_id: str, start: datetime, end: datetime) -> str:
        event = self.service.events().get(calendarId=self.calendar_id, eventId=event_id).execute()
        event["start"] = {"dateTime": start.isoformat(), "timeZone": "Asia/Karachi"}
        event["end"] = {"dateTime": end.isoformat(), "timeZone": "Asia/Karachi"}
        updated = self.service.events().update(
            calendarId=self.calendar_id,
            eventId=event_id,
            body=event,
        ).execute()
        return updated["id"]
