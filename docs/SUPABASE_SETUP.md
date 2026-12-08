# Supabase Setup

## 1. Create the Project

1. Open `https://supabase.com/dashboard`.
2. Sign in or create an account.
3. Select `New project`.
4. Choose an organization.
5. Set the project name, for example `clinic-support-agent`.
6. Create a strong database password and store it securely.
7. Choose a region close to the clinic and its patients.
8. Select `Create new project` and wait for the project to finish provisioning.

## 2. Create the Database Tables

1. Open the project dashboard.
2. Select `SQL Editor` in the left sidebar.
3. Select `New query`.
4. Open this repository file:
   `supabase/schema.sql`
5. Copy the complete contents of that file.
6. Paste the contents into the Supabase SQL editor.
7. Select `Run`.
8. For an existing database, run the migration in:
   `supabase/migrations/202610150001_reclaim_expired_appointment_holds.sql`
   (new databases should run it after `schema.sql` as well).
   If Supabase still reports `PGRST202` after applying it, run
   `NOTIFY pgrst, 'reload schema';` in the SQL Editor and retry.
9. Open `Table Editor` and confirm these tables exist:

```text
clinics
patients
conversations
conversation_messages
appointment_holds
appointments
payment_receipts
tool_call_logs
human_handoffs
```

The SQL enables Row Level Security and creates no public policies. This is
intentional because the backend uses the server-only service-role key.

## 2.1 Configure Each Clinic

The `clinics` table now stores settings that used to live in `config.py`:

```sql
insert into clinics (
    id,
    name,
    doctor_name,
    doctor_specialty,
    timezone,
    working_days,
    open_time,
    close_time,
    google_calendar_id,
    whatsapp_phone_number_id,
    knowledge_language,
    appointment_duration_min,
    slot_hold_minutes,
    payment_receipt_required,
    teleconsult_enabled
) values (
    'main-clinic',
    'Main Clinic',
    'Dr. Ayesha Malik',
    'General Physician',
    'Asia/Karachi',
    '{0,2,4}',
    '10:00',
    '18:00',
    'your-google-calendar-id',
    'your-meta-phone-number-id',
    'en',
    30,
    10,
    true,
    false
);
```

Add one row per clinic. `whatsapp_phone_number_id` is how incoming Meta
webhooks are routed to the correct clinic. The Google service account must have
access to every calendar referenced by these rows.

For clinic-specific RAG documents, add a file at:

```text
knowledge/<clinic_id>/clinic_faqs.md
```

The default `knowledge/clinic_faqs.md` remains the fallback for the configured
development clinic only. Do not use it as shared production knowledge for
multiple clinics.

## 3. Get the Backend Credentials

1. Open `Project Settings`.
2. Select `API`.
3. Copy `Project URL`.
4. Under `Project API keys`, copy the `service_role` key.
5. Do not use the `anon` key for this backend.
6. Do not put the service-role key in frontend code, Git, screenshots, or a
   public deployment variable.

Add these values to the project's `.env` file:

```env
SUPABASE_URL=https://your-project-id.supabase.co
SUPABASE_KEY=your-service-role-key
```

The `.env` file belongs beside `main.py` and must not be committed.

`RAG_CACHE_SIGNING_KEY` is optional. To persist and reuse the FAISS vector cache,
set it to a securely generated 32-byte random key (for example, generate 64 hex
characters with Python's `secrets.token_hex(32)`) in the deployment environment.
Without it, the app rebuilds the vector index in memory and does not trust a
cache from `.rag_index`. Never store the signing key alongside the cache.

## 4. Install the Supabase Dependency

From the project directory, run:

```bash
pip install -r requirements.txt
```

The requirements file already includes `supabase`.

Per-message OpenAI usage is written to the server log as `openai_message_usage`
and saved internally in each assistant message's `metadata.llm_usage`; it is
never appended to the WhatsApp reply. The rates below default to standard
`gpt-5-nano` pricing per million tokens. If `CHAT_MODEL` changes, set the rates
to the model's current input, cached-input, and output prices from the
[OpenAI API pricing page](https://developers.openai.com/api/docs/pricing). The
reported amount is an estimate from token usage; Meta's WhatsApp delivery fees
are separate.

## 5. Configure the Remaining Services

The agent also requires:

```env
CLINIC_ID=main-clinic
OPENAI_API_KEY=your-openai-key
CHAT_MODEL=gpt-5-nano
OPENAI_INPUT_PRICE_PER_1M_USD=0.05
OPENAI_CACHED_INPUT_PRICE_PER_1M_USD=0.005
OPENAI_OUTPUT_PRICE_PER_1M_USD=0.40
EMBEDDING_MODEL=text-embedding-3-small
RAG_CACHE_SIGNING_KEY=optional-64-character-random-key

GOOGLE_SERVICE_ACCOUNT_FILE=service_account.json
GOOGLE_CALENDAR_ID=your-clinic-calendar-id
APPOINTMENT_DURATION_MIN=30

WHATSAPP_VERIFY_TOKEN=choose-a-private-webhook-token
WHATSAPP_ACCESS_TOKEN=your-meta-access-token
WHATSAPP_PHONE_NUMBER_ID=your-whatsapp-phone-number-id
META_APP_SECRET=your-meta-app-secret

SLOT_HOLD_MINUTES=10
PAYMENT_RECEIPT_REQUIRED=true
```

Get `META_APP_SECRET` from your Meta app's **App settings → Basic → App
Secret**. It is separate from the webhook verify token and WhatsApp access
token. Keep it server-side and set it in the deployment environment. The POST
webhook rejects requests with a missing or invalid `X-Hub-Signature-256`
signature, and fails closed with HTTP 503 if this secret is not configured.

## 6. Verify the Database Connection

Start the application:

```bash
uvicorn main:app --reload
```

Open:

```text
http://127.0.0.1:8000/
```

You should receive a response containing `status: running` and your clinic ID.

After the first test WhatsApp message, open `Table Editor` and verify that a
row appears in:

```text
patients
conversations
conversation_messages
```

After a successful booking, verify rows in:

```text
appointments
tool_call_logs
```

## 7. Important Security Rules

- Never use `SUPABASE_KEY` in browser or mobile client code.
- Never expose the service-role key in API responses.
- Never commit `.env` or `service_account.json`.
- Limit dashboard access to clinic administrators.
- Rotate the service-role key if it is exposed.
- Keep payment media out of ordinary logs.
- Use a separate Supabase project for development and production.

## 8. Before Production

- Add a database backup policy.
- Add staff authentication for reviewing handoffs and receipts.
- Add a storage bucket for receipt media with private access.
- Apply the expired-hold migration so hold requests reclaim expired rows atomically.
- Add monitoring for failed calendar/database transactions.
- Test cancellation and rescheduling with real clinic policy.
