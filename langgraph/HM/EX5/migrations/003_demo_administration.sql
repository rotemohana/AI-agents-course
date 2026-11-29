-- Supabase migration version: 20261128190514. Administrative controls, not model tools.
-- Reset preserves prior orders and decisions and creates a fresh run.
create function public.reset_inventory_demo(requested_scenario text)
returns uuid
language plpgsql security invoker
set search_path = pg_catalog, inventory
as $$
declare
  next_run uuid;
begin
  if requested_scenario is null or requested_scenario not in
    ('disruption', 'anomaly', 'consolidation', 'budget', 'injection') then
    raise exception 'Unknown scenario';
  end if;

  -- All order and clock operations must take this same lock first.
  perform 1 from inventory.demo_state where singleton for update;
  if not found then
    raise exception 'Demo state is missing';
  end if;

  perform inventory.apply_fixtures();
  update inventory.products
  set active = case requested_scenario
    when 'disruption' then sku = 'PAPER'
    when 'anomaly' then sku = 'PENS'
    when 'consolidation' then sku in ('PENS', 'NOTEBOOKS', 'MARKERS')
    when 'budget' then true
    when 'injection' then sku = 'PAPER'
  end
  where sku in ('PAPER','PENS','NOTEBOOKS','MARKERS','TONER','CHAIRS',
                'FOLDERS','STAPLERS','STAPLES','LABELS','TAPE','ENVELOPES');

  next_run := gen_random_uuid();
  update inventory.demo_state set run_id = next_run, scenario = requested_scenario,
    simulated_date = date '2026-03-01', deadline = date '2026-03-15',
    budget = 20000, currency = 'USD'
  where singleton;
  return next_run;
end;
$$;

-- Advancement alone does not receive orders; receipt is a separate operation.
create function public.advance_inventory_clock(days_forward integer)
returns date
language plpgsql security invoker
set search_path = pg_catalog, inventory
as $$
declare
  new_date date;
begin
  if days_forward is null or days_forward <= 0 then
    raise exception 'Clock advancement must be a positive number of days';
  end if;
  perform 1 from inventory.demo_state where singleton for update;
  if not found then
    raise exception 'Demo state is missing';
  end if;
  update inventory.demo_state set simulated_date = simulated_date + days_forward
  where singleton returning simulated_date into new_date;
  return new_date;
end;
$$;

revoke all on function public.reset_inventory_demo(text) from public, anon, authenticated;
revoke all on function public.advance_inventory_clock(integer) from public, anon, authenticated;
grant execute on function public.reset_inventory_demo(text) to service_role;
grant execute on function public.advance_inventory_clock(integer) to service_role;
