import os
from dotenv import load_dotenv

load_dotenv()

CLINIC_ID = os.getenv("CLINIC_ID", "main-clinic")
LOCAL_CHAT_MODE = os.getenv("LOCAL_CHAT_MODE", "true").lower() == "true"
LOCAL_USE_GOOGLE_CALENDAR = os.getenv("LOCAL_USE_GOOGLE_CALENDAR", "true").lower() == "true"

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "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")
CHAT_MODEL = os.getenv("CHAT_MODEL", "gpt-5-nano")
EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "text-embedding-3-small")
KNOWLEDGE_VERSION = os.getenv("KNOWLEDGE_VERSION", "2026-09-16")
KNOWLEDGE_LANGUAGE = os.getenv("KNOWLEDGE_LANGUAGE", "en")
RAG_INDEX_DIR = os.getenv("RAG_INDEX_DIR", ".rag_index")
RAG_CHUNK_SIZE = int(os.getenv("RAG_CHUNK_SIZE", "500"))
RAG_CHUNK_OVERLAP = int(os.getenv("RAG_CHUNK_OVERLAP", "80"))
RAG_RETRIEVAL_K = int(os.getenv("RAG_RETRIEVAL_K", "8"))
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

SUPABASE_URL = os.getenv("SUPABASE_URL", "")
SUPABASE_KEY = os.getenv("SUPABASE_KEY", "")
SLOT_HOLD_MINUTES = int(os.getenv("SLOT_HOLD_MINUTES", "10"))
PAYMENT_RECEIPT_REQUIRED = os.getenv("PAYMENT_RECEIPT_REQUIRED", "true").lower() == "true"
TELECONSULT_ENABLED = os.getenv("TELECONSULT_ENABLED", "false").lower() == "true"
