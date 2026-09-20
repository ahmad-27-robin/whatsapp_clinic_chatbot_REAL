import requests
import config

GRAPH_API_URL = f"https://graph.facebook.com/v19.0/{config.WHATSAPP_PHONE_NUMBER_ID}/messages"


def send_message(to_phone: str, text: str) -> None:
    headers = {
        "Authorization": f"Bearer {config.WHATSAPP_ACCESS_TOKEN}",
        "Content-Type": "application/json",
    }
    payload = {
        "messaging_product": "whatsapp",
        "to": to_phone,
        "type": "text",
        "text": {"body": text},
    }
    response = requests.post(GRAPH_API_URL, headers=headers, json=payload)
    if response.status_code >= 300:
        print("WhatsApp send failed:", response.status_code, response.text)


def parse_incoming(payload: dict):
    """
    Extracts (phone, text, has_image, media_id, provider_message_id) from a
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
        msg_type = message["type"]
        if msg_type == "text":
            return phone, message["text"]["body"], False, None, provider_message_id
        elif msg_type == "image":
            return phone, message.get("image", {}).get("caption", ""), True, message.get("image", {}).get("id"), provider_message_id
        else:
            return phone, "", False, None, provider_message_id
    except (KeyError, IndexError):
        return None
