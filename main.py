import hashlib
import hmac
import json
import logging
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, Query
from fastapi.responses import HTMLResponse, PlainTextResponse
from pydantic import BaseModel, Field

import config
import bot.core as core
import whatsapp.client as wa

app = FastAPI()
logger = logging.getLogger(__name__)


def _valid_meta_signature(raw_body: bytes, signature_header: str, app_secret: str) -> bool:
    """Validate Meta's X-Hub-Signature-256 value against the raw request body."""
    if not app_secret or not signature_header:
        return False
    algorithm, separator, digest = signature_header.partition("=")
    if algorithm != "sha256" or not separator or len(digest) != 64:
        return False
    try:
        supplied_digest = bytes.fromhex(digest)
    except ValueError:
        return False
    expected_digest = hmac.new(
        app_secret.encode("utf-8"), raw_body, hashlib.sha256
    ).digest()
    return hmac.compare_digest(expected_digest, supplied_digest)


class LocalChatMessage(BaseModel):
    session_id: str = Field(min_length=1, max_length=100)
    message: str = Field(min_length=1, max_length=4000)


@app.get("/webhook")
def verify_webhook(
    hub_mode: str = Query(None, alias="hub.mode"),
    hub_challenge: str = Query(None, alias="hub.challenge"),
    hub_verify_token: str = Query(None, alias="hub.verify_token"),
):
    """Meta calls this once when you register the webhook URL."""
    if hub_mode == "subscribe" and hub_verify_token == config.WHATSAPP_VERIFY_TOKEN:
        return PlainTextResponse(hub_challenge)
    return PlainTextResponse("Verification failed", status_code=403)


@app.post("/webhook")
async def receive_message(request: Request):
    """Meta calls this every time a customer sends a message."""
    if not config.META_APP_SECRET:
        logger.error("META_APP_SECRET is not configured; rejecting WhatsApp webhook")
        raise HTTPException(
            status_code=503,
            detail="Webhook signature verification is not configured",
        )

    raw_body = await request.body()
    signature = request.headers.get("x-hub-signature-256")
    if not signature:
        raise HTTPException(status_code=401, detail="Missing webhook signature")
    if not _valid_meta_signature(raw_body, signature, config.META_APP_SECRET):
        raise HTTPException(status_code=403, detail="Invalid webhook signature")

    try:
        payload = json.loads(raw_body)
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise HTTPException(status_code=400, detail="Invalid webhook payload")
    parsed = wa.parse_incoming(payload)
    if parsed is None:
        return {"status": "ignored"}

    (
        phone,
        text,
        has_image,
        media_id,
        provider_message_id,
        business_phone_number_id,
    ) = parsed
    clinic_id = core.resolve_clinic_id(
        business_phone_number_id
    )
    reply = core.handle_message(
        phone,
        text,
        has_image=has_image,
        media_id=media_id,
        provider_message_id=provider_message_id,
        clinic_id=clinic_id,
    )
    if reply:
        account = core.get_whatsapp_account(clinic_id)
        wa.send_message(
            phone,
            reply,
            access_token=(account or {}).get("access_token"),
            phone_number_id=(account or {}).get("phone_number_id"),
        )
    return {"status": "ok"}


@app.get("/")
def health_check():
    return {"status": "running", "clinic_id": config.CLINIC_ID}


@app.get("/local-chat", response_class=HTMLResponse)
def local_chat_page():
    if not config.LOCAL_CHAT_MODE:
        return HTMLResponse(
            "Set LOCAL_CHAT_MODE=true in .env and restart the server to use the local test client.",
            status_code=400,
        )
    page = Path(__file__).parent / "web" / "local_chat.html"
    return HTMLResponse(page.read_text(encoding="utf-8"))


@app.post("/local-chat/message")
def local_chat_message(payload: LocalChatMessage):
    if not config.LOCAL_CHAT_MODE:
        return {"detail": "LOCAL_CHAT_MODE=true is required for the local test client."}
    reply = core.handle_message(f"local:{payload.session_id}", payload.message)
    return {"reply": reply}
