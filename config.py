import os
from dotenv import load_dotenv

load_dotenv()

CLINIC_ID = os.getenv("CLINIC_ID", "main-clinic")
LOCAL_CHAT_MODE = os.getenv("LOCAL_CHAT_MODE", "true").lower() == "true"
LOCAL_USE_GOOGLE_CALENDAR = os.getenv("LOCAL_USE_GOOGLE_CALENDAR", "true").lower() == "true"

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
CHAT_MODEL = os.getenv("CHAT_MODEL", "gpt-5-nano")
_DEFAULT_CHAT_MODEL_PRICES = {
    # Standard API pricing per million tokens; override these in .env when
    # changing models, endpoints, or pricing tiers.
    "gpt-5-nano": ("0.05", "0.40", "0.005"),
}
_default_input_price, _default_output_price, _default_cached_input_price = (
    _DEFAULT_CHAT_MODEL_PRICES.get(CHAT_MODEL, ("", "", ""))
)
OPENAI_INPUT_PRICE_PER_1M_USD = os.getenv(
    "OPENAI_INPUT_PRICE_PER_1M_USD", _default_input_price
)
OPENAI_OUTPUT_PRICE_PER_1M_USD = os.getenv(
    "OPENAI_OUTPUT_PRICE_PER_1M_USD", _default_output_price
)
OPENAI_CACHED_INPUT_PRICE_PER_1M_USD = os.getenv(
    "OPENAI_CACHED_INPUT_PRICE_PER_1M_USD", _default_cached_input_price
)
EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "text-embedding-3-small")
KNOWLEDGE_VERSION = os.getenv("KNOWLEDGE_VERSION", "2026-09-16")
KNOWLEDGE_LANGUAGE = os.getenv("KNOWLEDGE_LANGUAGE", "en")
RAG_INDEX_DIR = os.getenv("RAG_INDEX_DIR", ".rag_index")
RAG_CACHE_SIGNING_KEY = os.getenv("RAG_CACHE_SIGNING_KEY", "")
RAG_CHUNK_SIZE = int(os.getenv("RAG_CHUNK_SIZE", "500"))
RAG_CHUNK_OVERLAP = int(os.getenv("RAG_CHUNK_OVERLAP", "80"))
RAG_RETRIEVAL_K = int(os.getenv("RAG_RETRIEVAL_K", "8"))
RAG_LEXICAL_K = int(os.getenv("RAG_LEXICAL_K", "8"))
RAG_RRF_K = int(os.getenv("RAG_RRF_K", "60"))
RAG_SEMANTIC_MIN_RELEVANCE = float(
    os.getenv("RAG_SEMANTIC_MIN_RELEVANCE", "0.25")
)
RAG_MAX_SOURCES = int(os.getenv("RAG_MAX_SOURCES", "4"))
RAG_MIN_RELEVANCE = float(os.getenv("RAG_MIN_RELEVANCE", "0.45"))

# This clinic has one doctor and one calendar.
CLINIC_DOCTOR_NAME = os.getenv("CLINIC_DOCTOR_NAME", "Dr. Ayesha Malik")
CLINIC_DOCTOR_SPECIALTY = os.getenv("CLINIC_DOCTOR_SPECIALTY", "General Physician")
CLINIC_TIMEZONE = os.getenv("CLINIC_TIMEZONE", "Asia/Karachi")
CLINIC_WORKING_DAYS = tuple(
    int(day.strip()) for day in os.getenv("CLINIC_WORKING_DAYS", "0,2,4").split(",") if day.strip()
)
CLINIC_OPEN_TIME = os.getenv("CLINIC_OPEN_TIME", "10:00")
CLINIC_CLOSE_TIME = os.getenv("CLINIC_CLOSE_TIME", "18:00")

GOOGLE_SERVICE_ACCOUNT_FILE = os.getenv("GOOGLE_SERVICE_ACCOUNT_FILE", "service_account.json")
GOOGLE_CALENDAR_ID = os.getenv("GOOGLE_CALENDAR_ID", "classroom110982309920183695214@group.calendar.google.com")
APPOINTMENT_DURATION_MIN = int(os.getenv("APPOINTMENT_DURATION_MIN", "30"))

WHATSAPP_VERIFY_TOKEN = os.getenv("WHATSAPP_VERIFY_TOKEN", "dev-verify-token")
WHATSAPP_ACCESS_TOKEN = os.getenv("WHATSAPP_ACCESS_TOKEN", "")
WHATSAPP_PHONE_NUMBER_ID = os.getenv("WHATSAPP_PHONE_NUMBER_ID", "")
META_APP_SECRET = os.getenv("META_APP_SECRET", "")

SUPABASE_URL = os.getenv("SUPABASE_URL", "")
SUPABASE_KEY = os.getenv("SUPABASE_KEY", "")
SLOT_HOLD_MINUTES = int(os.getenv("SLOT_HOLD_MINUTES", "10"))
PAYMENT_RECEIPT_REQUIRED = os.getenv("PAYMENT_RECEIPT_REQUIRED", "true").lower() == "true"
TELECONSULT_ENABLED = os.getenv("TELECONSULT_ENABLED", "false").lower() == "true"
