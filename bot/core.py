"""Application entry point for the natural clinic support agent."""

from typing import Optional

import config
from bot.agent import ClinicAgent


_calendar = None
_agent: Optional[ClinicAgent] = None
_repository = None


def get_repository():
    """Use local memory only for the browser test; production uses Supabase."""
    global _repository
    if _repository is None:
        if config.LOCAL_CHAT_MODE:
            from bot.local_repository import LocalRepository

            _repository = LocalRepository()
        else:
            from bot.repositories import SupabaseRepository

            _repository = SupabaseRepository()
    return _repository


def get_calendar():
    """Return the local test calendar or the real Google Calendar adapter."""
    global _calendar
    if _calendar is None:
        if config.LOCAL_CHAT_MODE and not config.LOCAL_USE_GOOGLE_CALENDAR:
            from calendar_service.mock_calendar import MockCalendar

            _calendar = MockCalendar()
        else:
            from calendar_service.google_calendar import GoogleCalendar

            _calendar = GoogleCalendar()
    return _calendar


def get_agent() -> ClinicAgent:
    global _agent
    if _agent is None:
        _agent = ClinicAgent()
    return _agent


def handle_message(phone: str, text: str, has_image: bool = False, media_id: str | None = None,
                   provider_message_id: str | None = None) -> str:
    response = get_agent().reply(
        phone,
        text,
        has_image=has_image,
        media_id=media_id,
        provider_message_id=provider_message_id,
    )
    return response.text
