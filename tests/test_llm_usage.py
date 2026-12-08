from contextvars import ContextVar
from types import SimpleNamespace

import config
from bot.agent import ClinicAgent
from bot.clinic_profile import ClinicProfile
from bot.llm_usage import OpenAIUsageTracker, _token_usage_from_response


def test_reads_langchain_usage_and_estimates_cost_for_all_model_calls(monkeypatch):
    monkeypatch.setattr(config, "OPENAI_INPUT_PRICE_PER_1M_USD", "0.05")
    monkeypatch.setattr(config, "OPENAI_CACHED_INPUT_PRICE_PER_1M_USD", "0.005")
    monkeypatch.setattr(config, "OPENAI_OUTPUT_PRICE_PER_1M_USD", "0.40")
    tracker = OpenAIUsageTracker("gpt-5-nano")
    tracker.add_response(SimpleNamespace(usage_metadata={
        "input_tokens": 800,
        "output_tokens": 120,
        "total_tokens": 920,
        "input_token_details": {"cache_read": 200},
    }))
    tracker.add_response(SimpleNamespace(usage_metadata={
        "input_tokens": 100,
        "output_tokens": 50,
        "total_tokens": 150,
    }))

    report = tracker.report()

    assert report["llm_calls"] == 2
    assert report["usage_complete"] is True
    assert report["input_tokens"] == 900
    assert report["cached_input_tokens"] == 200
    assert report["output_tokens"] == 170
    assert report["estimated_cost_usd"] == "0.00010400"
    assert report["cost_status"] == "estimated"


def test_falls_back_to_openai_response_metadata_token_usage():
    response = SimpleNamespace(response_metadata={
        "token_usage": {
            "prompt_tokens": 40,
            "completion_tokens": 12,
            "prompt_tokens_details": {"cached_tokens": 5},
        }
    })

    assert _token_usage_from_response(response) == {
        "input_tokens": 40,
        "cached_input_tokens": 5,
        "output_tokens": 12,
    }


def test_missing_usage_is_marked_incomplete_and_cost_is_not_fabricated(monkeypatch):
    monkeypatch.setattr(config, "OPENAI_INPUT_PRICE_PER_1M_USD", "0.05")
    monkeypatch.setattr(config, "OPENAI_CACHED_INPUT_PRICE_PER_1M_USD", "0.005")
    monkeypatch.setattr(config, "OPENAI_OUTPUT_PRICE_PER_1M_USD", "0.40")
    tracker = OpenAIUsageTracker("gpt-5-nano")
    tracker.add_response(SimpleNamespace())

    report = tracker.report()

    assert report["usage_complete"] is False
    assert report["estimated_cost_usd"] is None
    assert report["cost_status"] == "usage_incomplete"


class FakeMessage:
    def __init__(self, content):
        self.content = content


class FakeConversationRepository:
    def __init__(self, patient, conversation):
        self.patient = patient
        self.conversation = conversation
        self.messages = []

    def get_or_create_patient(self, _phone):
        return self.patient

    def get_or_create_conversation(self, _phone, _patient_id):
        return self.conversation

    def message_exists(self, _provider_message_id):
        return False

    def add_message(self, _conversation_id, values):
        self.messages.append(values)
        return values

    def list_messages(self, _conversation_id, limit=10):
        return []


class FakeModel:
    def invoke(self, _messages):
        return SimpleNamespace(
            content="Your appointment options are available.",
            tool_calls=[],
            usage_metadata={
                "input_tokens": 50,
                "output_tokens": 12,
                "total_tokens": 62,
            },
        )


def test_token_usage_is_internal_metadata_and_not_in_patient_reply(monkeypatch):
    profile = ClinicProfile.from_config("clinic-a")
    patient = {
        "id": "patient-a",
        "clinic_id": "clinic-a",
        "phone_number": "+100",
    }
    conversation = {
        "id": "conversation-a",
        "clinic_id": "clinic-a",
        "phone_number": "+100",
        "patient_id": "patient-a",
        "pending_booking": {},
    }
    repository = FakeConversationRepository(patient, conversation)
    agent = ClinicAgent.__new__(ClinicAgent)
    agent._clinic_id = "clinic-a"
    agent._profile = profile
    agent._repository = repository
    agent._request = ContextVar("usage_log_test")
    agent._SystemMessage = FakeMessage
    agent._HumanMessage = FakeMessage
    agent._AIMessage = FakeMessage
    agent._model = FakeModel()
    agent._tools_by_name = {}

    response = agent.reply("+100", "Hello")

    assistant_message = next(
        message for message in repository.messages
        if message.get("role") == "assistant"
    )
    assert response.text == "Your appointment options are available."
    assert "token" not in response.text.lower()
    assert assistant_message["metadata"]["llm_usage"]["input_tokens"] == 50
