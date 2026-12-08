-- Run this once in Supabase Dashboard -> SQL Editor.
-- The backend must use the Supabase service-role key; never expose it to a browser.

create extension if not exists pgcrypto;

create table if not exists clinics (
    id text primary key,
    name text not null,
    doctor_name text not null,
    doctor_specialty text not null,
    timezone text not null default 'Asia/Karachi',
    working_days integer[] not null default '{0,2,4}',
    open_time time not null default '10:00',
    close_time time not null default '18:00',
    google_calendar_id text not null,
    whatsapp_phone_number_id text unique,
    knowledge_language text not null default 'en',
    appointment_duration_min integer not null default 30,
    slot_hold_minutes integer not null default 10,
    payment_receipt_required boolean not null default true,
    teleconsult_enabled boolean not null default false,
    enabled boolean not null default true,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);

alter table clinics enable row level security;

create table if not exists patients (
    id uuid primary key default gen_random_uuid(),
    clinic_id text not null,
    phone_number text not null,
    full_name text,
    language text,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    unique (clinic_id, phone_number)
);

create table if not exists conversations (
    id uuid primary key default gen_random_uuid(),
    clinic_id text not null,
    patient_id uuid references patients(id) on delete set null,
    phone_number text not null,
    pending_booking jsonb not null default '{}'::jsonb,
    active_appointment_id uuid,
    handoff_status text not null default 'none',
    updated_at timestamptz not null default now(),
    unique (clinic_id, phone_number)
);

create table if not exists conversation_messages (
    id uuid primary key default gen_random_uuid(),
    conversation_id uuid not null references conversations(id) on delete cascade,
    role text not null check (role in ('user', 'assistant', 'tool', 'system')),
    content text not null default '',
    provider_message_id text,
    media_id text,
    metadata jsonb not null default '{}'::jsonb,
    created_at timestamptz not null default now(),
    unique (provider_message_id)
);

create index if not exists conversation_messages_conversation_created_idx
    on conversation_messages(conversation_id, created_at);

create table if not exists appointment_holds (
    id uuid primary key default gen_random_uuid(),
    clinic_id text not null,
    patient_id uuid not null references patients(id) on delete cascade,
    slot_id text not null,
    service text not null,
    doctor text,
    slot_start timestamptz not null,
    slot_end timestamptz not null,
    expires_at timestamptz not null,
    created_at timestamptz not null default now(),
    unique (clinic_id, slot_start, slot_end)
);

create index if not exists appointment_holds_expiry_idx on appointment_holds(expires_at);

create table if not exists appointments (
    id uuid primary key default gen_random_uuid(),
    clinic_id text not null,
    patient_id uuid not null references patients(id) on delete restrict,
    service text not null,
    doctor text,
    slot_start timestamptz not null,
    slot_end timestamptz not null,
    status text not null default 'pending',
    payment_status text not null default 'not_required',
    calendar_event_id text,
    confirmation_reference text not null unique,
    cancellation_reason text,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);

create index if not exists appointments_patient_status_idx
    on appointments(patient_id, status, slot_start);

create table if not exists payment_receipts (
    id uuid primary key default gen_random_uuid(),
    clinic_id text not null,
    appointment_id uuid not null references appointments(id) on delete cascade,
    patient_id uuid not null references patients(id) on delete restrict,
    media_id text not null,
    status text not null default 'receipt_received',
    reviewer_note text,
    received_at timestamptz not null default now(),
    verified_at timestamptz
);

create table if not exists tool_call_logs (
    id uuid primary key default gen_random_uuid(),
    clinic_id text not null,
    conversation_id uuid references conversations(id) on delete set null,
    tool_name text not null,
    arguments jsonb not null default '{}'::jsonb,
    result jsonb,
    created_at timestamptz not null default now()
);

create table if not exists human_handoffs (
    id uuid primary key default gen_random_uuid(),
    clinic_id text not null,
    conversation_id uuid references conversations(id) on delete set null,
    patient_id uuid references patients(id) on delete set null,
    reason text not null,
    status text not null default 'requested',
    created_at timestamptz not null default now(),
    resolved_at timestamptz
);

-- Backend-only tables. Keep RLS enabled and do not create public policies.
alter table patients enable row level security;
alter table conversations enable row level security;
alter table conversation_messages enable row level security;
alter table appointment_holds enable row level security;
alter table appointments enable row level security;
alter table payment_receipts enable row level security;
alter table tool_call_logs enable row level security;
alter table human_handoffs enable row level security;
