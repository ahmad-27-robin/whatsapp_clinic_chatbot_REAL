"""Application entry point for the natural clinic support agent."""

from typing import Optional

import config
from bot.agent import ClinicAgent


_calendars = {}
_agents = {}
_repositories = {}


def get_repository(clinic_id: str | None = None):
    """Use local memory only for the browser test; production uses Supabase."""
    clinic_id = clinic_id or config.CLINIC_ID
    if clinic_id not in _repositories:
        if config.LOCAL_CHAT_MODE:
            from bot.local_repository import LocalRepository

            _repositories[clinic_id] = LocalRepository(clinic_id)
        else:
            from bot.repositories import SupabaseRepository

            _repositories[clinic_id] = SupabaseRepository(clinic_id)
    return _repositories[clinic_id]


def get_calendar(clinic_id: str | None = None, profile=None):
    """Return the local test calendar or the real Google Calendar adapter."""
    clinic_id = clinic_id or config.CLINIC_ID
    if clinic_id not in _calendars:
        profile = profile or get_repository(clinic_id).get_clinic_profile()
        if config.LOCAL_CHAT_MODE and not config.LOCAL_USE_GOOGLE_CALENDAR:
            from calendar_service.mock_calendar import MockCalendar

            _calendars[clinic_id] = MockCalendar(profile)
        else:
            from calendar_service.google_calendar import GoogleCalendar

            _calendars[clinic_id] = GoogleCalendar(profile)
    return _calendars[clinic_id]


def get_agent(clinic_id: str | None = None) -> ClinicAgent:
    clinic_id = clinic_id or config.CLINIC_ID
    if clinic_id not in _agents:
        _agents[clinic_id] = ClinicAgent(clinic_id)
    return _agents[clinic_id]


def resolve_clinic_id(whatsapp_phone_number_id: str | None) -> str:
    if not whatsapp_phone_number_id or config.LOCAL_CHAT_MODE:
        return config.CLINIC_ID

    from bot.repositories import SupabaseRepository

    directory = SupabaseRepository()
    return (
        directory.resolve_clinic_id(whatsapp_phone_number_id)
        or config.CLINIC_ID
    )


def get_whatsapp_account(clinic_id: str | None = None):
    clinic_id = clinic_id or config.CLINIC_ID
    if config.LOCAL_CHAT_MODE:
        return {
            "phone_number_id": config.WHATSAPP_PHONE_NUMBER_ID,
            "access_token": config.WHATSAPP_ACCESS_TOKEN,
        }
    return get_repository(clinic_id).get_whatsapp_account(clinic_id)


def handle_message(phone: str, text: str, has_image: bool = False, media_id: str | None = None,
                   provider_message_id: str | None = None,
                   clinic_id: str | None = None) -> str:
    response = get_agent(clinic_id).reply(
        phone,
        text,
        has_image=has_image,
        media_id=media_id,
        provider_message_id=provider_message_id,
    )
    return response.text
