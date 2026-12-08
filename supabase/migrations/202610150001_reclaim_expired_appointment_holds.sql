-- Apply once to existing Supabase projects after schema.sql.
-- Expired rows are reclaimed during each hold request, so no scheduler or
-- pg_cron extension is required for slots to become available again.

create or replace function public.create_appointment_hold(hold_data jsonb)
returns setof public.appointment_holds
language plpgsql
security invoker
set search_path = public
as $$
declare
    requested_clinic_id text := hold_data ->> 'clinic_id';
    requested_slot_start timestamptz := (hold_data ->> 'slot_start')::timestamptz;
    requested_slot_end timestamptz := (hold_data ->> 'slot_end')::timestamptz;
begin
    -- Serialize attempts for this exact clinic/slot before removing stale
    -- rows. The unique constraint remains the final guard against duplicates.
    perform pg_advisory_xact_lock(
        hashtext(requested_clinic_id),
        hashtext(
            extract(epoch from requested_slot_start)::text || '|' ||
            extract(epoch from requested_slot_end)::text
        )
    );

    -- Opportunistic global cleanup also prevents expired rows from building
    -- up indefinitely when appointments are actively being created.
    delete from public.appointment_holds
    where expires_at <= clock_timestamp();

    if (hold_data ->> 'expires_at')::timestamptz <= clock_timestamp() then
        return;
    end if;

    return query
    insert into public.appointment_holds (
        clinic_id,
        patient_id,
        slot_id,
        service,
        doctor,
        slot_start,
        slot_end,
        expires_at
    ) values (
        requested_clinic_id,
        (hold_data ->> 'patient_id')::uuid,
        hold_data ->> 'slot_id',
        hold_data ->> 'service',
        hold_data ->> 'doctor',
        requested_slot_start,
        requested_slot_end,
        (hold_data ->> 'expires_at')::timestamptz
    )
    on conflict (clinic_id, slot_start, slot_end) do nothing
    returning *;
end;
$$;

revoke all on function public.create_appointment_hold(jsonb) from public;
revoke all on function public.create_appointment_hold(jsonb) from anon, authenticated;
grant execute on function public.create_appointment_hold(jsonb) to service_role;
