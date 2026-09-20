from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional, Dict


@dataclass
class ConversationState:
    stage: str = "start"  # start -> choosing_service -> confirming_slot -> awaiting_name -> awaiting_payment -> confirmed
    service: Optional[str] = None
    proposed_slots: list = field(default_factory=list)
    chosen_slot: Optional[datetime] = None
    customer_name: Optional[str] = None


class StateStore:
    """
    In-memory store keyed by phone number.

    This is the ONE class you swap out in Phase 3 to plug in Supabase —
    everything else in bot/core.py just calls get() and save(), so replacing
    this with a Supabase-backed version doesn't touch any other file.
    """

    def __init__(self):
        self._states: Dict[str, ConversationState] = {}

    def get(self, phone: str) -> ConversationState:
        if phone not in self._states:
            self._states[phone] = ConversationState()
        return self._states[phone]

    def save(self, phone: str, state: ConversationState) -> None:
        self._states[phone] = state

    def reset(self, phone: str) -> None:
        self._states[phone] = ConversationState()
