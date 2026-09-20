# Clinic WhatsApp Customer Support Agent

An LLM-powered WhatsApp customer support agent for clinics. It uses natural
conversation, RAG answers from approved clinic documents, and validated tools
for Google Calendar and appointment workflows.

See `docs/CLINIC_AGENT_SPEC.md` for the product and architecture specification.
See `bot/schemas.py` for the typed domain and tool contracts.
See `docs/SUPABASE_SETUP.md` for the database setup and SQL instructions.

## Configure and run the agent

```bash
pip install -r requirements.txt   # or just: pip install fastapi uvicorn python-dotenv requests pytest
cp .env.example .env
python cli_test.py
```

Configure the OpenAI, Google Calendar, and WhatsApp values in `.env`, then chat
with it like a customer:
```
You: Hi, I'd like to book an appointment.
Bot: Sure, I can help with that. What service are you looking for?
You: General consultation
Bot: Great — our next available slot is Wednesday, 17 Sep, 10:00 AM. Does that work for you?
You: yes
Bot: Perfect. Please share your full name.
You: Ali Khan
Bot: Thanks, Ali Khan. Your appointment: ... Please send a screenshot of your payment receipt to confirm.
You: IMG
Bot: Thank you! We've received your payment. Your appointment is confirmed...
```

Run the automated test suite:
```bash
python tests/test_conversation.py
```

## Going real: Step by step

### 1. OpenAI (for the agent and RAG answers)
- Get an API key from platform.openai.com.
- Put it in `.env` as `OPENAI_API_KEY`.
- Install the real-mode deps: `pip install langchain langchain-openai langchain-community faiss-cpu`.

### 2. Google Calendar
- Create a project at console.cloud.google.com, enable the "Google Calendar API".
- Create a Service Account, download its JSON key, save as `service_account.json`.
- Share the clinic's Google Calendar with the service account's email
  (Calendar Settings → Share with specific people → give "Make changes to events").
- Set `GOOGLE_CALENDAR_ID` in `.env` to the clinic's calendar ID.
- Install: `pip install google-api-python-client google-auth google-auth-oauthlib`.

### 3. WhatsApp (Meta Cloud API)
- Create an app at developers.facebook.com, add the WhatsApp product.
- Use the free test number for development.
- Set `WHATSAPP_ACCESS_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID`, and `WHATSAPP_VERIFY_TOKEN` in `.env`.
- Run the server: `uvicorn main:app --reload`
- Expose it publicly for Meta's webhook: `ngrok http 8000`
- Paste the ngrok URL + `/webhook` into Meta's webhook config, with your verify token.

At this point you have the real end-to-end product: real WhatsApp number →
real calendar checking/booking → real RAG-grounded FAQ answers.

## Architecture (why it's built this way)

Each piece is isolated so you can upgrade one without touching the others:

```
main.py              -> only wires WhatsApp webhook to bot.core, no logic itself
bot/core.py          -> entry point for the natural agent
bot/agent.py         -> LLM conversation loop and tool orchestration
bot/schemas.py       -> typed domain and tool contracts
bot/rag.py           -> approved knowledge retrieval and grounded answers
calendar_service/    -> Google Calendar adapter
whatsapp/client.py   -> WhatsApp API details, isolated from bot logic
```

The agent is separated from its tools, calendar adapter, and knowledge retriever
so each part can be tested and replaced independently.

## Next increment: adding Supabase (Phase 3)

Right now, `bot/state.py`'s `StateStore` keeps conversation state in a Python
dict in memory — it resets every time the server restarts, and won't work if
you ever run more than one server instance.

To swap in Supabase **without touching bot/core.py at all**:

1. Create a Supabase project, and a table:
   ```sql
   create table conversations (
     phone text primary key,
     stage text,
     service text,
     chosen_slot timestamptz,
     customer_name text,
     updated_at timestamptz default now()
   );
   ```
2. Create `bot/supabase_state.py` implementing the exact same two methods as
   `StateStore` (`get(phone)` and `save(phone, state)`), but backed by
   `supabase-py` calls instead of a dict.
3. In `bot/core.py`, change one line:
   ```python
   # from bot.state import StateStore
   from bot.supabase_state import SupabaseStateStore as StateStore
   ```
   Everything else — the whole booking flow, RAG, calendar — keeps working
   unchanged, because they only ever call `_state_store.get()` / `.save()`.

This is the pattern to keep using for every future increment (multi-tenant
clinic configs, appointment history, analytics): add a new module behind the
same interface, then flip one import line.

## Next increment: business logic ideas

Once the above is solid, natural additions (each isolated, same pattern):
- `bot/reminders.py` — a scheduled job that queries Supabase for appointments
  in the next 24h/2h and sends WhatsApp reminders.
- Multi-service durations — store per-service duration in Supabase instead of
  the single `APPOINTMENT_DURATION_MIN` constant.
- Human handoff — when `_faq_answerer` returns its "not sure" fallback, tag
  the conversation for a human and notify staff via WhatsApp.
- Multi-tenant — add a `clinic_id` to every Supabase table and to `ConversationState`,
  and load each clinic's own knowledge base / calendar ID based on which WhatsApp
  number the message came in on.
