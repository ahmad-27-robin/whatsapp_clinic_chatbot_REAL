BOOKING_KEYWORDS = ["book", "appointment", "slot", "schedule", "reschedule"]
CANCEL_KEYWORDS = ["cancel", "stop", "never mind", "start over"]


def classify_intent(message: str) -> str:
    text = message.lower()
    if any(word in text for word in CANCEL_KEYWORDS):
        return "cancel"
    if any(word in text for word in BOOKING_KEYWORDS):
        return "book_appointment"
    return "faq"
