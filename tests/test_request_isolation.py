import asyncio
import hashlib
import hmac
import json
from datetime import datetime

from starlette.requests import Request

from bot.agent import ClinicAgent
from bot.repositories import SupabaseRepository
import main


class WrongConversationRepository:
    def get_or_create_patient(self, phone):
        return {"id": "patient-b", "clinic_id": "clinic-1", "phone_number": "+200"}

    def get_or_create_conversation(self, phone, patient_id):
        return {
            "id": "conversation-b",
            "clinic_id": "clinic-1",
            "phone_number": "+200",
            "patient_id": "patient-b",
            "pending_booking": {},
        }


def test_agent_fails_closed_if_repository_returns_another_users_records():
    agent = ClinicAgent.__new__(ClinicAgent)
    agent._clinic_id = "clinic-1"
    agent._repository = WrongConversationRepository()

    response = agent.reply("+100", "Hello")

    assert "couldn't safely match" in response.text
    assert "no booking action was taken" in response.text


def test_requested_time_never_matches_a_different_slot_or_invalid_text():
    noon = datetime.fromisoformat("2026-10-14T12:00:00+05:00")
    twelve_thirty = datetime.fromisoformat("2026-10-14T12:30:00+05:00")
    midnight = datetime.fromisoformat("2026-10-14T00:00:00+05:00")

    assert ClinicAgent._matches_time_preference(noon, "12")
    assert not ClinicAgent._matches_time_preference(twelve_thirty, "12")
    assert ClinicAgent._matches_time_preference(twelve_thirty, "12:30 PM")
    assert not ClinicAgent._matches_time_preference(noon, "sometime around lunch")
    assert ClinicAgent._matches_time_preference(midnight, "12 AM")


class FakeQuery:
    def __init__(self, rows):
        self.rows = rows
        self.descending = None

    def select(self, *_args):
        return self

    def eq(self, *_args):
        return self

    def order(self, _column, desc=False):
        self.descending = desc
        return self

    def limit(self, limit):
        self.limit_value = limit
        return self

    def execute(self):
        rows = sorted(self.rows, key=lambda row: row["created_at"], reverse=self.descending)
        return type("Response", (), {"data": rows[: self.limit_value]})()


class FakeSupabaseClient:
    def __init__(self, rows):
        self.query = FakeQuery(rows)

    def table(self, _name):
        return self.query


def test_list_messages_returns_latest_limit_in_chronological_order():
    rows = [{"created_at": f"2026-10-12T10:{minute:02}:00Z"} for minute in range(15)]
    repository = SupabaseRepository.__new__(SupabaseRepository)
    repository.client = FakeSupabaseClient(rows)

    result = repository.list_messages("conversation-a", limit=10)

    assert [row["created_at"] for row in result] == [
        f"2026-10-12T10:{minute:02}:00Z" for minute in range(5, 15)
    ]


def make_webhook_request(payload, app_secret=None):
    body = json.dumps(payload).encode()
    sent = False

    async def receive():
        nonlocal sent
        if sent:
            return {"type": "http.request", "body": b"", "more_body": False}
        sent = True
        return {"type": "http.request", "body": body, "more_body": False}

    scope = {
        "type": "http",
        "method": "POST",
        "path": "/webhook",
        "headers": [
            (b"content-type", b"application/json"),
            *(
                [(b"x-hub-signature-256", b"sha256=" + hmac.new(
                    app_secret.encode("utf-8"), body, hashlib.sha256
                ).hexdigest().encode("ascii"))]
                if app_secret else []
            ),
        ],
        "query_string": b"",
        "server": ("testserver", 80),
        "client": ("testclient", 123),
        "scheme": "http",
        "http_version": "1.1",
    }
    return Request(scope, receive)


def test_webhook_sends_each_reply_to_the_sender_of_that_message(monkeypatch):
    sent_to = []
    app_secret = "test-meta-app-secret"
    monkeypatch.setattr(main.config, "META_APP_SECRET", app_secret)
    monkeypatch.setattr(main.core, "resolve_clinic_id", lambda _business_id: "clinic-1")
    monkeypatch.setattr(main.core, "handle_message", lambda phone, *_args, **_kwargs: f"reply for {phone}")
    monkeypatch.setattr(main.core, "get_whatsapp_account", lambda _clinic_id: {"access_token": "test", "phone_number_id": "business"})
    monkeypatch.setattr(main.wa, "send_message", lambda phone, text, **_kwargs: sent_to.append((phone, text)))

    async def deliver(phone, message_id):
        payload = {
            "entry": [{"changes": [{"value": {
                "metadata": {"phone_number_id": "business"},
                "messages": [{"from": phone, "id": message_id, "type": "text", "text": {"body": "Confirm booking"}}],
            }}]}]
        }
        return await main.receive_message(
            make_webhook_request(payload, app_secret=app_secret)
        )

    asyncio.run(deliver("+100", "wamid-a"))
    asyncio.run(deliver("+200", "wamid-b"))

    assert sent_to == [("+100", "reply for +100"), ("+200", "reply for +200")]
