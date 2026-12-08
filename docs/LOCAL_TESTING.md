# Local Agent Testing

This browser client tests the same natural LLM agent without Meta WhatsApp.
It uses a local in-memory repository and local calendar only when
`LOCAL_CHAT_MODE=true`. Production mode still uses Supabase and Google Calendar.
The current clinic configuration assumes one doctor and one Google Calendar.

## 1. Install Dependencies

Open a terminal in the folder containing `main.py` and run:

```bash
pip install -r requirements.txt
```

## 2. Create Local Environment Settings

Create `.env` beside `main.py` and set:

```env
LOCAL_CHAT_MODE=true
LOCAL_USE_GOOGLE_CALENDAR=false
CLINIC_ID=main-clinic
OPENAI_API_KEY=your-openai-key
CHAT_MODEL=gpt-5-nano
EMBEDDING_MODEL=text-embedding-3-small
KNOWLEDGE_VERSION=2026-09-16
KNOWLEDGE_LANGUAGE=en
RAG_INDEX_DIR=.rag_index
RAG_MIN_RELEVANCE=0.45
```

For local testing, Supabase, Google Calendar, and Meta credentials are not
needed. The LLM and embeddings still need an OpenAI key because this tests the
real agent and RAG behavior, not a keyword mock.

## 3. Start the Server

```bash
uvicorn main:app --reload --port 8000
```

Open this URL in your browser:

```text
http://127.0.0.1:8000/local-chat
```

## 4. What to Test

Try these messages:

```text
Hi
How are you doing?
What time are you open on Sunday?
Do you accept insurance?
What doctors do you have?
I want to see a dentist next week
How much is a dental checkup?
Tuesday afternoon would be best
The second time works for me
My name is Ali Khan
Yes, please book it
```

Also test interruptions:

```text
I want to book a dentist appointment
Before that, where are you located?
Are you open on Sunday?
Now show me Tuesday appointments
```

The local calendar contains sample slots. It does not create real Google
Calendar events.

The local chat behaves like WhatsApp: press `Enter` to send, use `Shift+Enter`
for a new line, see double ticks on sent messages, and see an animated typing
indicator while the agent is generating a response.

## Test With the Real Google Calendar

You can keep the browser test client and local in-memory conversation storage
while using the real Google Calendar. This does not require Meta or Supabase.

Create a separate Google Calendar for testing, for example:

```text
Clinic Agent Test Calendar
```

Share that calendar with the service-account email and give it `Make changes to
events` permission. Put its calendar ID in `.env` together with the service
account JSON path:

```env
LOCAL_CHAT_MODE=true
LOCAL_USE_GOOGLE_CALENDAR=true
GOOGLE_SERVICE_ACCOUNT_FILE=service_account.json
GOOGLE_CALENDAR_ID=your-test-calendar-id
CLINIC_TIMEZONE=Asia/Karachi
```

Restart the server after changing `.env`:

```bash
uvicorn main:app --reload --port 8000
```

The agent will now:

- Read real busy times from the test calendar.
- Offer only real free slots.
- Create a real Google Calendar event when booking succeeds.
- Delete the event when the patient cancels.
- Move the event when the patient reschedules.

Keep the same browser session while testing because local appointment records
are stored in memory. To test cancellation, use a conversation like:

```text
Show my appointments
Cancel my appointment
Yes, cancel it
```

Then confirm in Google Calendar that the event was removed. To test
rescheduling:

```text
I want to reschedule my appointment
Show me another available time
That time works, please reschedule it
Yes, reschedule it
```

Do not use the clinic's production calendar until this full flow has been
tested successfully. Restarting the server clears the local appointment record;
it does not automatically remove an event that was already created in Google
Calendar.

## 5. Reset the Local Conversation

The browser stores a local session ID. To start fresh, open browser developer
tools and run:

```javascript
localStorage.removeItem('clinic-local-session')
```

Then refresh the page. Restarting the server also clears the local repository.

## 6. Configure Google Calendar for Production

1. Open `https://console.cloud.google.com/`.
2. Create a project or select the clinic project.
3. Open `APIs & Services` -> `Library`.
4. Search for `Google Calendar API`.
5. Select it and press `Enable`.
6. Open `IAM & Admin` -> `Service Accounts`.
7. Select `Create service account`.
8. Give it a name such as `clinic-calendar-agent`.
9. Finish creation. Project-level roles are not required for normal calendar access.
10. Open the new service account.
11. Open `Keys` -> `Add key` -> `Create new key` -> `JSON`.
12. Download the JSON file.
13. Place it beside `main.py` and set its path in `.env`:

```env
GOOGLE_SERVICE_ACCOUNT_FILE=service_account.json
```

14. Copy the service account email from Google Cloud. It looks similar to:

```text
clinic-calendar-agent@your-project.iam.gserviceaccount.com
```

15. Open the clinic's Google Calendar.
16. Open `Settings and sharing` for the calendar.
17. Under `Share with specific people or groups`, add the service account email.
18. Give it `Make changes to events` permission.
19. Under `Integrate calendar`, copy the `Calendar ID`.
20. Set it in `.env`:

```env
GOOGLE_CALENDAR_ID=the-clinic-calendar-id
```

21. Set:

```env
LOCAL_CHAT_MODE=false
```

The production agent will then use Google Calendar instead of the local sample
calendar.

## 7. Switch From Local to Production

Production also requires the Supabase setup in `docs/SUPABASE_SETUP.md` and
Meta WhatsApp credentials. Set the following values before switching off local
mode:

```env
LOCAL_CHAT_MODE=false
SUPABASE_URL=...
SUPABASE_KEY=...
OPENAI_API_KEY=...
GOOGLE_SERVICE_ACCOUNT_FILE=service_account.json
GOOGLE_CALENDAR_ID=...
WHATSAPP_ACCESS_TOKEN=...
WHATSAPP_PHONE_NUMBER_ID=...
WHATSAPP_VERIFY_TOKEN=...
META_APP_SECRET=...
```

The public POST webhook requires Meta's `X-Hub-Signature-256` signature. For
local webhook testing, configure your Meta App Secret and send a correctly
signed request; the local chat endpoint does not use the webhook.
