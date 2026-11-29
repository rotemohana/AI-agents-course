-- Supabase migration version: 20261128191722. Narrow service-role-only API.
create function public.inventory_status() returns jsonb
language sql stable security invoker set search_path = pg_catalog, inventory
as $$
  select jsonb_build_object(
    'run_id', d.run_id, 'scenario', d.scenario, 'simulated_date', d.simulated_date,
    'deadline', d.deadline, 'currency', d.currency, 'budget', d.budget,
    'reserved', coalesce((select sum(o.total) from inventory.purchase_orders o where o.run_id=d.run_id),0),
    'products', coalesce((select jsonb_agg(jsonb_build_object(
      'sku', p.sku, 'name', p.name, 'on_hand', st.on_hand,
      'safety_stock', p.safety_stock, 'cumulative_cap', p.cumulative_cap,
      'annual_holding_rate', p.annual_holding_rate,
      'on_order', coalesce((select sum(l.quantity) from inventory.po_lines l
        join inventory.purchase_orders o on o.id=l.order_id
        where o.run_id=d.run_id and o.status='sent' and l.product_id=p.id),0),
      'reserved_units', coalesce((select sum(l.quantity) from inventory.po_lines l
        join inventory.purchase_orders o on o.id=l.order_id
        where o.run_id=d.run_id and l.product_id=p.id),0)
    ) order by p.sku) from inventory.products p join inventory.stock st on st.product_id=p.id
    where p.active), '[]'::jsonb))
  from inventory.demo_state d where d.singleton;
$$;

create function public.inventory_sales_history(requested_sku text, days_back integer default 90)
returns jsonb language plpgsql stable security invoker set search_path = pg_catalog, inventory
as $$
declare result jsonb;
begin
  if requested_sku is null or days_back is null or days_back < 1 or days_back > 180 then
    raise exception 'Provide a SKU and a history window from 1 to 180 days'; end if;
  if not exists (select 1 from inventory.products where sku=requested_sku and active) then
    raise exception 'Unknown or inactive SKU'; end if;
  select coalesce(jsonb_agg(jsonb_build_object('id',h.id,'sale_date',h.sale_date,
    'quantity',h.quantity,'annotation',h.annotation) order by h.sale_date), '[]'::jsonb)
  into result from inventory.sales_history h join inventory.products p on p.id=h.product_id
    cross join inventory.demo_state d where d.singleton and p.sku=requested_sku
    and h.sale_date >= d.simulated_date - days_back and h.sale_date < d.simulated_date;
  return result;
end;
$$;

create function public.inventory_supplier_options(requested_sku text) returns jsonb
language plpgsql stable security invoker set search_path = pg_catalog, inventory
as $$
declare result jsonb;
begin
  if not exists (select 1 from inventory.products where sku=requested_sku and active) then
    raise exception 'Unknown or inactive SKU'; end if;
  select coalesce(jsonb_agg(jsonb_build_object('supplier',s.name,'unit_price',sp.unit_price,
    'lead_days',sp.lead_days,'pack_size',sp.pack_size,'moq',sp.moq,
    'minimum_order',s.minimum_order,'order_fee',s.order_fee,'shipping_fee',s.shipping_fee,
    'free_shipping_threshold',s.free_shipping_threshold,
    'price_breaks',coalesce((select jsonb_agg(jsonb_build_object('min_quantity',b.min_quantity,
      'unit_price',b.unit_price) order by b.min_quantity) from inventory.price_breaks b
      where b.supplier_id=s.id and b.product_id=p.id),'[]'::jsonb)) order by s.name),'[]'::jsonb)
  into result from inventory.products p join inventory.supplier_products sp on sp.product_id=p.id
    join inventory.suppliers s on s.id=sp.supplier_id where p.sku=requested_sku;
  return result;
end;
$$;

create function public.inventory_messages() returns jsonb
language sql stable security invoker set search_path = pg_catalog, inventory
as $$
  select coalesce(jsonb_agg(jsonb_build_object('id',m.id,'supplier',s.name,'sku',p.sku,
    'message',m.message) order by m.id),'[]'::jsonb)
  from inventory.demo_state d join inventory.supplier_messages m on m.scenario=d.scenario
  left join inventory.suppliers s on s.id=m.supplier_id
  left join inventory.products p on p.id=m.product_id where d.singleton;
$$;

create function public.inventory_orders() returns jsonb
language sql stable security invoker set search_path = pg_catalog, inventory
as $$
  select coalesce(jsonb_agg(jsonb_build_object('id',o.id,'idempotency_key',o.idempotency_key,'supplier',s.name,'status',o.status,
    'created_on',o.created_on,'due_on',o.due_on,'received_on',o.received_on,'total',o.total,
    'lines',coalesce((select jsonb_agg(jsonb_build_object('sku',p.sku,'quantity',l.quantity,
      'unit_price',l.unit_price) order by p.sku) from inventory.po_lines l
      join inventory.products p on p.id=l.product_id where l.order_id=o.id),'[]'::jsonb))
    order by o.created_on,o.id),'[]'::jsonb)
  from inventory.demo_state d join inventory.purchase_orders o on o.run_id=d.run_id
    join inventory.suppliers s on s.id=o.supplier_id where d.singleton;
$$;

create function public.log_inventory_decision(expected_run_id uuid, decision_data jsonb) returns bigint
language plpgsql security invoker set search_path = pg_catalog, inventory
as $$
declare state inventory.demo_state%rowtype; decision_id bigint;
begin
  select * into state from inventory.demo_state where singleton for update;
  if not found then raise exception 'Demo state is missing'; end if;
  if expected_run_id is null or expected_run_id <> state.run_id then raise exception 'Run changed'; end if;
  if decision_data is null or jsonb_typeof(decision_data) <> 'object'
     or decision_data = '{}'::jsonb or octet_length(decision_data::text) > 16384 then
    raise exception 'Decision must be a nonempty JSON object of at most 16384 bytes'; end if;
  insert into inventory.agent_decisions(run_id,decision_date,scenario,decision)
    values(state.run_id,state.simulated_date,state.scenario,decision_data) returning id into decision_id;
  return decision_id;
end;
$$;

revoke all on function public.inventory_status() from public, anon, authenticated;
revoke all on function public.inventory_sales_history(text,integer) from public, anon, authenticated;
revoke all on function public.inventory_supplier_options(text) from public, anon, authenticated;
revoke all on function public.inventory_messages() from public, anon, authenticated;
revoke all on function public.inventory_orders() from public, anon, authenticated;
revoke all on function public.log_inventory_decision(uuid,jsonb) from public, anon, authenticated;
grant execute on function public.inventory_status() to service_role;
grant execute on function public.inventory_sales_history(text,integer) to service_role;
grant execute on function public.inventory_supplier_options(text) to service_role;
grant execute on function public.inventory_messages() to service_role;
grant execute on function public.inventory_orders() to service_role;
grant execute on function public.log_inventory_decision(uuid,jsonb) to service_role;
