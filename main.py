from fastapi import FastAPI, Request, Query
from fastapi.responses import HTMLResponse, PlainTextResponse
from pydantic import BaseModel, Field
from pathlib import Path

import config
import bot.core as core
import whatsapp.client as wa

app = FastAPI()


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
    payload = await request.json()
    parsed = wa.parse_incoming(payload)
    if parsed is None:
        return {"status": "ignored"}

    phone, text, has_image, media_id, provider_message_id = parsed
    reply = core.handle_message(
        phone,
        text,
        has_image=has_image,
        media_id=media_id,
        provider_message_id=provider_message_id,
    )
    if reply:
        wa.send_message(phone, reply)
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
