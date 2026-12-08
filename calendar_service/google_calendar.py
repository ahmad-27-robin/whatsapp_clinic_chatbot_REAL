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
import logging
from typing import List
from zoneinfo import ZoneInfo

from bot.clinic_profile import ClinicProfile
from calendar_service.base import CalendarAvailabilityError, CalendarService

DAYS_TO_LOOK_AHEAD = 7
GOOGLE_HTTP_TIMEOUT_SECONDS = 8
FREEBUSY_MAX_RETRIES = 1
RETRYABLE_HTTP_STATUSES = {408, 429, 500, 502, 503, 504}
logger = logging.getLogger(__name__)


class GoogleCalendar(CalendarService):
    def __init__(self, profile: ClinicProfile):
        from google.oauth2 import service_account
        from googleapiclient.discovery import build
        import httplib2
        from google_auth_httplib2 import AuthorizedHttp

        creds = service_account.Credentials.from_service_account_file(
            profile.google_service_account_file,
            scopes=["https://www.googleapis.com/auth/calendar"],
        )
        # Bound each network attempt; retries must not leave a webhook hanging
        # on the HTTP transport's much longer default timeout.
        authorized_http = AuthorizedHttp(
            creds,
            http=httplib2.Http(timeout=GOOGLE_HTTP_TIMEOUT_SECONDS),
        )
        self.service = build(
            "calendar",
            "v3",
            http=authorized_http,
            cache_discovery=False,
        )
        self.profile = profile
        self.calendar_id = profile.google_calendar_id

    def _local_datetime(self, value: datetime) -> str:
        clinic_zone = ZoneInfo(self.profile.timezone)
        localized = (
            value.replace(tzinfo=clinic_zone)
            if value.tzinfo is None
            else value.astimezone(clinic_zone)
        )
        return localized.replace(tzinfo=None).isoformat(timespec="seconds")

    def _busy_times(self, time_min: datetime, time_max: datetime):
        body = {
            "timeMin": time_min.astimezone(timezone.utc).isoformat(),
            "timeMax": time_max.astimezone(timezone.utc).isoformat(),
            "items": [{"id": self.calendar_id}],
        }
        try:
            result = self.service.freebusy().query(body=body).execute(
                num_retries=FREEBUSY_MAX_RETRIES
            )
        except Exception as exc:
            status_code = getattr(getattr(exc, "resp", None), "status", None)
            if status_code is None:
                status_code = getattr(exc, "status_code", None)
            try:
                status_code = int(status_code) if status_code is not None else None
            except (TypeError, ValueError):
                status_code = None
            retryable = (
                status_code in RETRYABLE_HTTP_STATUSES
                if status_code is not None
                else True  # No HTTP response usually means a transport failure.
            )
            logger.warning(
                "Google Calendar freebusy query failed "
                "(status=%s, retryable=%s, error_type=%s)",
                status_code,
                retryable,
                type(exc).__name__,
            )
            raise CalendarAvailabilityError(
                "Google Calendar availability could not be verified",
                retryable=retryable,
                status_code=status_code,
            ) from exc

        try:
            calendar_result = result.get("calendars", {}).get(self.calendar_id)
            if not isinstance(calendar_result, dict):
                raise ValueError("Freebusy response did not include the requested calendar")
            if calendar_result.get("errors"):
                raise ValueError("Freebusy response contains calendar errors")
            busy = calendar_result.get("busy")
            if not isinstance(busy, list):
                raise ValueError("Freebusy response did not include a valid busy list")
            return busy
        except (AttributeError, TypeError, ValueError) as exc:
            logger.exception("Google Calendar returned an invalid freebusy response")
            raise CalendarAvailabilityError(
                "Google Calendar availability response was invalid",
                retryable=False,
            ) from exc

    def get_available_slots(self, service_name: str, limit: int = 3) -> List[datetime]:
        clinic_zone = ZoneInfo(self.profile.timezone)
        now = datetime.now(clinic_zone)
        busy = self._busy_times(now, now + timedelta(days=DAYS_TO_LOOK_AHEAD))
        try:
            busy_ranges = []
            for interval in busy:
                busy_start = datetime.fromisoformat(
                    interval["start"].replace("Z", "+00:00")
                ).astimezone(clinic_zone)
                busy_end = datetime.fromisoformat(
                    interval["end"].replace("Z", "+00:00")
                ).astimezone(clinic_zone)
                if busy_end <= busy_start:
                    raise ValueError("Busy interval end must be after its start")
                busy_ranges.append((busy_start, busy_end))
        except (KeyError, TypeError, ValueError) as exc:
            logger.exception("Google Calendar returned malformed busy intervals")
            raise CalendarAvailabilityError(
                "Google Calendar availability response was invalid",
                retryable=False,
            ) from exc

        available = []
        day = now.date()
        for _ in range(DAYS_TO_LOOK_AHEAD):
            if day.weekday() not in self.profile.working_days:
                day += timedelta(days=1)
                continue
            open_time = time.fromisoformat(self.profile.open_time)
            close_time = time.fromisoformat(self.profile.close_time)
            candidate = datetime.combine(day, open_time, tzinfo=clinic_zone)
            close = datetime.combine(day, close_time, tzinfo=clinic_zone)
            while candidate + timedelta(minutes=self.profile.appointment_duration_min) <= close:
                if candidate <= now:
                    candidate += timedelta(minutes=self.profile.appointment_duration_min)
                    continue
                candidate_end = candidate + timedelta(minutes=self.profile.appointment_duration_min)
                overlaps = any(candidate < b_end and candidate_end > b_start for b_start, b_end in busy_ranges)
                if not overlaps:
                    available.append(candidate)
                if len(available) >= limit:
                    return available
                candidate += timedelta(minutes=self.profile.appointment_duration_min)
            day += timedelta(days=1)
        return available

    def book_slot(self, service_name: str, slot: datetime, customer_name: str, customer_phone: str) -> str:
        event = {
            "summary": f"{service_name} - {customer_name}",
            "description": f"Booked via WhatsApp bot. Customer phone: {customer_phone}",
            "start": {
                "dateTime": self._local_datetime(slot),
                "timeZone": self.profile.timezone,
            },
            "end": {
                "dateTime": self._local_datetime(
                    slot + timedelta(minutes=self.profile.appointment_duration_min)
                ),
                "timeZone": self.profile.timezone,
            },
        }
        created = self.service.events().insert(calendarId=self.calendar_id, body=event).execute()
        return created["id"]

    def cancel_event(self, event_id: str) -> None:
        self.service.events().delete(calendarId=self.calendar_id, eventId=event_id).execute()

    def reschedule_event(self, event_id: str, start: datetime, end: datetime) -> str:
        event = self.service.events().get(calendarId=self.calendar_id, eventId=event_id).execute()
        event["start"] = {
            "dateTime": self._local_datetime(start),
            "timeZone": self.profile.timezone,
        }
        event["end"] = {
            "dateTime": self._local_datetime(end),
            "timeZone": self.profile.timezone,
        }
        updated = self.service.events().update(
            calendarId=self.calendar_id,
            eventId=event_id,
            body=event,
        ).execute()
        return updated["id"]
