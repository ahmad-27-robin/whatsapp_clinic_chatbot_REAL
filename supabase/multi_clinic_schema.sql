-- Run after schema.sql to support one Railway deployment for many clinics.

create table if not exists clinics (
    id text primary key,
    name text not null,
    doctor_name text not null,
    doctor_specialty text not null,
    timezone text not null default 'Asia/Karachi',
    working_days integer[] not null default '{0,2,4}',
    opening_time time not null default '10:00',
    closing_time time not null default '18:00',
    payment_policy text not null default 'after_booking'
        check (payment_policy in ('before_booking', 'after_booking', 'optional', 'not_discussed')),
    knowledge_base_path text,
    active boolean not null default true,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);

create table if not exists whatsapp_accounts (
    id uuid primary key default gen_random_uuid(),
    clinic_id text not null references clinics(id) on delete cascade,
    phone_number_id text not null unique,
    display_phone_number text,
    access_token text not null,
    verify_token text not null,
    active boolean not null default true,
    created_at timestamptz not null default now()
);

create table if not exists google_calendar_accounts (
    id uuid primary key default gen_random_uuid(),
    clinic_id text not null references clinics(id) on delete cascade,
    calendar_id text not null,
    service_account_file text,
    active boolean not null default true,
    created_at timestamptz not null default now(),
    unique (clinic_id)
);

create table if not exists staff_members (
    id uuid primary key default gen_random_uuid(),
    clinic_id text not null references clinics(id) on delete cascade,
    phone_number text not null,
    full_name text not null,
    role text not null check (role in ('doctor', 'receptionist', 'payment_reviewer', 'admin')),
    active boolean not null default true,
    created_at timestamptz not null default now(),
    unique (clinic_id, phone_number)
);

create table if not exists clinic_services (
    id uuid primary key default gen_random_uuid(),
    clinic_id text not null references clinics(id) on delete cascade,
    name text not null,
    price numeric(12, 2),
    duration_minutes integer not null default 30,
    active boolean not null default true,
    unique (clinic_id, name)
);

alter table clinics enable row level security;
alter table whatsapp_accounts enable row level security;
alter table google_calendar_accounts enable row level security;
alter table staff_members enable row level security;
alter table clinic_services enable row level security;

-- Backend-only tables. Use the service-role key from Railway.
