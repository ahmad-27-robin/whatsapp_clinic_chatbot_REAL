"""Offline checks for the production agent foundation.

Live LLM, Supabase, WhatsApp, and Google Calendar tests belong in integration
tests and require service credentials. These checks run without credentials.
"""

import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from bot.guardrails import emergency_response
from bot.clinic_profile import ClinicProfile
from bot.rag import BM25Index, _expand_query, _load_documents
from bot.schemas import KnowledgeSearchResult


def test_knowledge_documents_have_metadata():
    documents = _load_documents()
    assert documents
    assert all(document["title"] for document in documents)
    assert all(document["source"] == "knowledge\\clinic_faqs.md" for document in documents)


def test_emergency_guardrail():
    response = emergency_response("I have chest pain and cannot breathe")
    assert response is not None
    assert "urgent" in response.lower()


def test_no_answer_contract():
    result = KnowledgeSearchResult(found=False, question="unknown", fallback="staff")
    assert result.found is False
    assert result.sources == []


def test_query_expansion_keeps_original_and_adds_aliases():
    expanded = _expand_query("clinic kidr hai")
    assert "clinic kidr hai" in expanded
    assert "where" in expanded
    assert "is" in expanded


def test_bm25_retrieves_matching_knowledge_section():
    from langchain_core.documents import Document

    documents = [
        Document(
            page_content="We accept EasyPaisa and bank transfer payments.",
            metadata={"clinic_id": "main-clinic"},
        ),
        Document(
            page_content="The clinic is located on Main Boulevard.",
            metadata={"clinic_id": "main-clinic"},
        ),
    ]
    index = BM25Index(documents)

    results = index.search(
        "easypaisa se payment ho sakti",
        limit=1,
        clinic_id="main-clinic",
    )

    assert results
    assert "EasyPaisa" in results[0][0].page_content


def test_google_calendar_serializes_clinic_local_time():
    from calendar_service.google_calendar import GoogleCalendar

    calendar = GoogleCalendar.__new__(GoogleCalendar)
    calendar.profile = ClinicProfile.from_config("main-clinic")

    value = datetime(
        2026,
        9,
        30,
        5,
        30,
        tzinfo=timezone.utc,
    )

    assert calendar._local_datetime(value) == "2026-09-30T10:30:00"


if __name__ == "__main__":
    test_knowledge_documents_have_metadata()
    test_emergency_guardrail()
    test_no_answer_contract()
    print("Offline checks passed.")
