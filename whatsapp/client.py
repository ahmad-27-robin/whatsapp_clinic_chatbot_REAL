import requests
import config

# Meta's hard limit for a single text message body. Staying safely under it
# avoids the "text.body must be at most 4096 characters" OAuth error.
MAX_MESSAGE_LENGTH = 4000


def _post(to_phone: str, body: str, access_token: str, phone_number_id: str) -> bool:
    graph_api_url = f"https://graph.facebook.com/v19.0/{phone_number_id}/messages"
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/json",
    }
    payload = {
        "messaging_product": "whatsapp",
        "to": to_phone,
        "type": "text",
        "text": {"body": body},
    }
    try:
        response = requests.post(graph_api_url, headers=headers, json=payload)
    except requests.RequestException as exc:
        print("WhatsApp send error:", exc)
        return False
    if response.status_code >= 300:
        print("WhatsApp send failed:", response.status_code, response.text)
        return False
    return True


def _split_message(text: str, limit: int = MAX_MESSAGE_LENGTH) -> list[str]:
    """Split on newline boundaries so chunks never exceed `limit` characters."""
    text = text.strip()
    if len(text) <= limit:
        return [text]
    lines = text.split("\n")
    chunks: list[str] = []
    current = ""
    for line in lines:
        # A single line longer than the limit is hard-cut.
        while len(line) > limit:
            if current:
                chunks.append(current)
                current = ""
            chunks.append(line[:limit])
            line = line[limit:]
        candidate = f"{current}\n{line}" if current else line
        if len(candidate) > limit:
            chunks.append(current)
            current = line
        else:
            current = candidate
    if current:
        chunks.append(current)
    return chunks


def send_message(to_phone: str, text: str, access_token: str | None = None,
                 phone_number_id: str | None = None) -> bool:
    phone_number_id = phone_number_id or config.WHATSAPP_PHONE_NUMBER_ID
    access_token = access_token or config.WHATSAPP_ACCESS_TOKEN
    if not text:
        return True
    ok = True
    for chunk in _split_message(text):
        if not _post(to_phone, chunk, access_token, phone_number_id):
            ok = False
    return ok


def parse_incoming(payload: dict):
    """
    Extracts (phone, text, has_image, media_id, provider_message_id,
    business_phone_number_id) from a
    Meta Cloud API webhook payload.
    Returns None if the payload doesn't contain a message (e.g. it's a status update).
    """
    try:
        entry = payload["entry"][0]["changes"][0]["value"]
        if "messages" not in entry:
            return None  # status update, not a message
        message = entry["messages"][0]
        phone = message["from"]
        provider_message_id = message.get("id")
        business_phone_number_id = (
            entry.get("metadata", {}).get("phone_number_id")
        )
        msg_type = message["type"]
        if msg_type == "text":
            return (
                phone,
                message["text"]["body"],
                False,
                None,
                provider_message_id,
                business_phone_number_id,
            )
        elif msg_type == "image":
            return (
                phone,
                message.get("image", {}).get("caption", ""),
                True,
                message.get("image", {}).get("id"),
                provider_message_id,
                business_phone_number_id,
            )
        else:
            return (
                phone,
                "",
                False,
                None,
                provider_message_id,
                business_phone_number_id,
            )
    except (KeyError, IndexError):
        return None
