"""Small deterministic checks that run before the conversational agent."""

import re


EMERGENCY_PATTERNS = [
    r"chest pain",
    r"can't breathe",
    r"cannot breathe",
    r"difficulty breathing",
    r"heavy bleeding",
    r"unconscious",
    r"seizure",
    r"stroke",
    r"suicid",
]


def emergency_response(message: str) -> str | None:
    text = message.lower()
    if any(re.search(pattern, text) for pattern in EMERGENCY_PATTERNS):
        return (
            "This may need urgent medical attention. Please contact your local "
            "emergency service or go to the nearest emergency department now. "
            "I can also connect you with the clinic team, but please do not wait "
            "for a chat reply in an emergency."
        )
    return None
