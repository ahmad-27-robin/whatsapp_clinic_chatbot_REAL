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
8. Open `Table Editor` and confirm these tables exist:

```text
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

## 4. Install the Supabase Dependency

From the project directory, run:

```bash
pip install -r requirements.txt
```

The requirements file already includes `supabase`.

## 5. Configure the Remaining Services

The agent also requires:

```env
CLINIC_ID=main-clinic
OPENAI_API_KEY=your-openai-key
CHAT_MODEL=gpt-5-nano
EMBEDDING_MODEL=text-embedding-3-small

GOOGLE_SERVICE_ACCOUNT_FILE=service_account.json
GOOGLE_CALENDAR_ID=your-clinic-calendar-id
APPOINTMENT_DURATION_MIN=30

WHATSAPP_VERIFY_TOKEN=choose-a-private-webhook-token
WHATSAPP_ACCESS_TOKEN=your-meta-access-token
WHATSAPP_PHONE_NUMBER_ID=your-whatsapp-phone-number-id

SLOT_HOLD_MINUTES=10
PAYMENT_RECEIPT_REQUIRED=true
```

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
- Add scheduled cleanup for expired appointment holds.
- Add monitoring for failed calendar/database transactions.
- Test cancellation and rescheduling with real clinic policy.
