# Clinic Customer Support Agent Specification

## 1. Purpose

The clinic bot will become a natural, multilingual customer support agent for WhatsApp. It should understand ordinary conversation instead of requiring keywords or exposing internal intents.

The agent will answer clinic questions from approved documents, help patients find and manage appointments, collect required information, handle payment-receipt workflows, and transfer uncertain or sensitive conversations to clinic staff.

The language model handles conversation and chooses the next action. Deterministic application code validates and executes every external action.

## 2. Product Principles

- Speak naturally and warmly, like a capable clinic front-desk employee.
- Never mention intents, routing, tools, prompts, or internal stages to patients.
- Ask only for information that is missing.
- Remember information already provided in the conversation.
- Answer more than one question in a single message when possible.
- Use clinic documents for clinic-specific facts.
- Never invent prices, doctors, policies, opening hours, or availability.
- Never confirm an appointment until the calendar backend confirms it.
- Ask for explicit confirmation before booking, cancelling, or rescheduling.
- Do not diagnose, prescribe, or replace a clinician.
- Escalate emergencies, uncertain medical questions, and staff requests.
- Keep messages concise and easy to read on WhatsApp.

## 3. Supported Customer Capabilities

### Information

- Clinic hours, holidays, location, parking, contact information
- Services, prices, duration, and preparation instructions
- Doctors, specialties, and working days
- Payment methods and receipt requirements
- Cancellation, rescheduling, and insurance policies

### Appointments

- Find appointments by service, doctor, date, and time preference
- Suggest several available slots
- Temporarily hold a selected slot
- Collect or confirm patient details
- Create an appointment after explicit confirmation
- Look up upcoming appointments
- Cancel an appointment according to clinic policy
- Reschedule an appointment
- Send a booking reference and appointment summary

### Support

- Receive payment receipts and attach them to the correct pending appointment
- Explain that receipt verification is pending when manual review is required
- Escalate to clinic staff
- Continue an appointment conversation after answering an unrelated FAQ

## 4. Target Conversation Architecture

```text
WhatsApp webhook
    -> message persistence and deduplication
    -> conversation loader
    -> safety pre-check
    -> LLM agent with history and context
    -> validated tool call, if needed
    -> domain service execution
    -> tool result returned to LLM
    -> natural response
    -> message and audit persistence
    -> WhatsApp response
```

The LLM is not allowed to directly access the database, calendar, payment system, or arbitrary code. It can only request approved tools. Each tool validates its arguments and applies business rules before performing an action.

## 5. Agent Tools

The first production tool set is:

```text
search_knowledge(question, clinic_id)
get_services(clinic_id)
find_available_slots(service, doctor, date_from, date_to, time_preference)
hold_slot(slot_id, patient_id)
get_patient_appointments(patient_id)
create_appointment(held_slot_id, service, doctor, patient_id)
cancel_appointment(appointment_id, patient_id)
reschedule_appointment(appointment_id, new_slot_id, patient_id)
attach_payment_receipt(appointment_id, media_id, patient_id)
request_human_help(reason, conversation_id)
```

Tool calls are implementation details. The customer sees only the final natural response.

## 6. Appointment Workflow

```text
1. Understand what the patient wants.
2. Ask for only missing service, doctor, date, or time information.
3. Find real available slots.
4. Present clear choices.
5. Hold the selected slot with an expiry time.
6. Collect or confirm the patient name and required details.
7. Ask for final confirmation.
8. Create the calendar appointment atomically.
9. Send a confirmation with service, doctor, date, time, location, and reference.
```

The patient can interrupt this workflow with another question. The agent answers it and then resumes using the saved booking context.

A slot hold is required to reduce double booking. The backend must re-check availability while creating the appointment.

Availability responses are authoritative snapshots. The backend calculates the
earliest and latest free slots after removing past times, calendar conflicts,
and active holds. The agent must show only returned slots. If a patient asks
for a specific time, the backend performs a fresh exact-time check and returns
only available or unavailable, without revealing another patient's identity.

## 7. Knowledge and RAG Policy

The knowledge base is the source of truth for clinic facts. The agent must call `search_knowledge` when it needs information that may be specific to the clinic.

Documents should eventually be separated into:

- `services.md`
- `doctors.md`
- `hours.md`
- `payment.md`
- `policies.md`
- `preparation.md`
- `emergency-guidance.md`

Every indexed chunk should contain metadata such as `clinic_id`, `document_type`, `language`, `effective_date`, and `source`.

The retrieval layer must:

- Search using conversation context, not only the latest sentence.
- Support both semantic and keyword retrieval.
- Apply clinic and language filters.
- Apply a relevance threshold.
- Return source metadata for auditing.
- Return no answer when evidence is insufficient.
- Tell the agent to escalate rather than guess.

The implemented retrieval contract is `search_knowledge(question, clinic_id)`.
It returns `found`, `confidence`, and a list of sources containing title,
content, source path, clinic ID, document type, language, version, and
relevance. The LLM is responsible for natural wording; the retrieval layer is
responsible for evidence and refusing low-confidence answers.

## 8. Medical Safety

The agent is an administrative support assistant, not a doctor.

It must not:

- Diagnose a condition
- Prescribe medicine
- Change a dose or treatment plan
- Interpret test results as a definitive diagnosis
- Present general information as personal medical advice

Messages suggesting an emergency must receive an immediate safety response advising urgent medical care or local emergency services. The conversation should also be marked for staff review where appropriate.

## 9. Payment Receipt Policy

Receiving an image is not the same as verifying payment.

```text
image received
    -> attach image to the pending appointment
    -> payment status = receipt_received
    -> staff or payment provider verifies it
    -> payment status = verified or rejected
    -> appointment becomes confirmed only according to clinic policy
```

The agent must never claim that payment is verified unless the payment service or staff system confirms it.

## 10. Persistence Requirements

The prototype's in-memory state must be replaced before production use.

Persist:

- Patients
- Conversations
- Every inbound and outbound message
- Pending booking context
- Appointments
- Payment receipts and verification status
- Tool calls and results
- Human handoffs
- WhatsApp message IDs for deduplication

All tenant-specific records must include `clinic_id`, even if the first deployment serves one clinic.

## 11. Reliability and Security Requirements

- Deduplicate webhook messages by provider message ID.
- Process webhook work asynchronously and return quickly to Meta.
- Add timeouts and retries for LLM, calendar, and WhatsApp calls.
- Use idempotency keys when creating appointments.
- Re-check slot availability at booking time.
- Do not log API keys, full medical details, or payment images in plain text.
- Restrict tool access to the current patient and clinic.
- Encrypt sensitive data at rest and in transit.
- Track agent actions for staff auditing.
- Expire stale slot holds and incomplete bookings.

## 12. Implementation Phases

### Phase 1: Agent foundation

- Add typed domain models.
- Add conversation history behind a repository interface.
- Add the LLM agent loop.
- Add `search_knowledge`.
- Keep the mock calendar.

### Phase 2: Natural booking

- Add service and slot tools.
- Add slot holds.
- Add confirmation gates.
- Support interruptions and resumed booking context.

### Phase 3: Persistent production state

- Move state and history to Supabase or PostgreSQL.
- Add message deduplication.
- Add appointment records and audit logs.

### Phase 4: Full appointment management

- Add lookup, cancellation, and rescheduling.
- Add clinic policies and authorization checks.
- Add reminders and staff notifications.

### Phase 5: Safety and operations

- Add emergency handling and human handoff.
- Add receipt verification.
- Add monitoring, tracing, rate limits, and failure recovery.

### Phase 6: Evaluation and launch

- Test realistic conversations.
- Test tool failures and duplicate webhooks.
- Test double-booking races.
- Test unsupported medical questions.
- Review conversations with clinic staff before opening to real patients.

## 13. Definition of Done for the First Slice

The first implementation is ready when a user can:

- Ask an FAQ in ordinary language.
- Ask an FAQ while booking.
- Request an appointment without using the word "appointment".
- Give preferences in multiple messages.
- Change preferences during the flow.
- See real mock-calendar slots.
- Confirm a slot explicitly.
- Receive a correct booking summary.
- Ask to cancel or start over naturally.
- Receive an honest fallback when information is unavailable.

The existing `intent.py` should remain during this migration and be removed only after this behavior is covered by tests.
