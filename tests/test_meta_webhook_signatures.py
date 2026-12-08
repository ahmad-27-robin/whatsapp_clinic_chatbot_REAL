import asyncio
import hashlib
import hmac

import pytest
from fastapi import HTTPException
from starlette.requests import Request

import main


def _request(body: bytes, signature: str | None = None) -> Request:
    sent = False

    async def receive():
        nonlocal sent
        if sent:
            return {"type": "http.request", "body": b"", "more_body": False}
        sent = True
        return {"type": "http.request", "body": body, "more_body": False}

    headers = [(b"content-type", b"application/json")]
    if signature is not None:
        headers.append((b"x-hub-signature-256", signature.encode("ascii")))
    return Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/webhook",
            "headers": headers,
            "query_string": b"",
            "server": ("testserver", 80),
            "client": ("testclient", 123),
            "scheme": "http",
            "http_version": "1.1",
        },
        receive,
    )


def _signature(body: bytes, app_secret: str) -> str:
    digest = hmac.new(app_secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def test_valid_meta_signature_allows_webhook_processing(monkeypatch):
    secret = "test-meta-secret"
    body = b'{"entry":[]}'
    monkeypatch.setattr(main.config, "META_APP_SECRET", secret)

    result = asyncio.run(main.receive_message(_request(body, _signature(body, secret))))

    assert result == {"status": "ignored"}


@pytest.mark.parametrize("signature", [None, "sha256=invalid", "sha1=abcd"])
def test_missing_or_invalid_signature_is_rejected_before_payload_processing(
    monkeypatch, signature
):
    secret = "test-meta-secret"
    body = b'{"entry":[]}'
    monkeypatch.setattr(main.config, "META_APP_SECRET", secret)
    monkeypatch.setattr(
        main.wa,
        "parse_incoming",
        lambda _payload: pytest.fail("Rejected request reached WhatsApp parser"),
    )

    with pytest.raises(HTTPException) as raised:
        asyncio.run(main.receive_message(_request(body, signature)))

    assert raised.value.status_code == (401 if signature is None else 403)


def test_body_tampering_invalidates_a_previously_valid_signature(monkeypatch):
    secret = "test-meta-secret"
    original_body = b'{"entry":[]}'
    tampered_body = b'{"entry":[{"forged":true}]}'
    monkeypatch.setattr(main.config, "META_APP_SECRET", secret)

    with pytest.raises(HTTPException) as raised:
        asyncio.run(
            main.receive_message(
                _request(tampered_body, _signature(original_body, secret))
            )
        )

    assert raised.value.status_code == 403


def test_missing_app_secret_fails_closed_even_with_a_signature(monkeypatch):
    body = b'{"entry":[]}'
    monkeypatch.setattr(main.config, "META_APP_SECRET", "")

    with pytest.raises(HTTPException) as raised:
        asyncio.run(main.receive_message(_request(body, _signature(body, "secret"))))

    assert raised.value.status_code == 503
