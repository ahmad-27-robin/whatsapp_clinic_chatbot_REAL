"""Offline checks for the production agent foundation.

Live LLM, Supabase, WhatsApp, and Google Calendar tests belong in integration
tests and require service credentials. These checks run without credentials.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from bot.guardrails import emergency_response
from bot.rag import _load_documents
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


if __name__ == "__main__":
    test_knowledge_documents_have_metadata()
    test_emergency_guardrail()
    test_no_answer_contract()
    print("Offline checks passed.")
