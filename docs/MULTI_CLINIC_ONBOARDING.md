# Multi-Clinic Onboarding

The production target is one Railway deployment serving many clinics. Add the
multi-clinic tables by running:

```text
supabase/schema.sql
supabase/multi_clinic_schema.sql
supabase/migrations/202610150001_reclaim_expired_appointment_holds.sql
```

## Clinic Setup

Each clinic receives one row in `clinics`:

```sql
insert into clinics (
    id, name, doctor_name, doctor_specialty, timezone,
    working_days, opening_time, closing_time, payment_policy
) values (
    'clinic-ahmad',
    'Ahmad Medical Clinic',
    'Dr. Ayesha Malik',
    'General Physician',
    'Asia/Karachi',
    '{0,2,4}',
    '10:00',
    '18:00',
    'after_booking'
);
```

Then add:

- One `whatsapp_accounts` row with the Meta Phone Number ID and token.
- One `google_calendar_accounts` row with the clinic Calendar ID.
- One or more `staff_members` rows with doctor/receptionist numbers.
- One or more `clinic_services` rows with prices and durations.

The WhatsApp webhook identifies the clinic from Meta's incoming
`phone_number_id`. The agent then loads that clinic's doctor, schedule,
calendar, services, payment policy, staff, and knowledge base.

## Staff Booking Notification

After a booking succeeds, the doctor or staff receives:

```text
New appointment booked

Patient: Ahmad Ghafoor
Service: General Consultation
Doctor: Dr. Ayesha Malik
Time: Friday, 10:00 AM
Reference: CL-12345678
Payment: PENDING
```

The notification is operational only. The patient agent does not expose staff
messages or private staff workflows.

If the patient later sends a receipt, staff receives a receipt-review notice.
Staff verification should happen through a protected staff dashboard or an
allowlisted staff WhatsApp workflow such as `VERIFY CL-12345678`. The sender
must be checked against `staff_members`; the LLM must never decide whether a
person is authorized to verify a payment.

Meta may require an approved WhatsApp template when sending a notification
outside the active WhatsApp customer-care window.
