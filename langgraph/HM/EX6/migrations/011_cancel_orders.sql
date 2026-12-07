-- Cancellation keeps historical orders while releasing their budget and cap.
alter table inventory.purchase_orders add column cancelled_on date, add column cancel_reason text,
  add column cancel_message_id bigint references inventory.supplier_messages(id);
alter table inventory.purchase_orders drop constraint purchase_orders_status_check, drop constraint purchase_orders_check1;
alter table inventory.purchase_orders add constraint purchase_orders_status_check check (status in ('draft','sent','received','cancelled'));
alter table inventory.purchase_orders add constraint purchase_orders_dates_check check (
  (status = 'cancelled' and cancelled_on is not null and received_on is null and cancel_reason is not null and length(btrim(cancel_reason)) between 1 and 500) or
  (cancelled_on is null and cancel_reason is null and cancel_message_id is null and
    ((status = 'draft' and due_on is null and received_on is null) or
     (status = 'sent' and due_on is not null and received_on is null) or
     (status = 'received' and due_on is not null and received_on is not null))));


create or replace function public.create_inventory_draft(
  supplier_name text, requested_lines jsonb, request_key text
) returns jsonb
language plpgsql security invoker set search_path = pg_catalog, inventory
as $$
declare
  state inventory.demo_state%rowtype;
  supplier inventory.suppliers%rowtype;
  previous inventory.purchase_orders%rowtype;
  item jsonb;
  normalized jsonb;
  payload jsonb;
  sku_value text;
  quantity_value integer;
  product inventory.products%rowtype;
  offer inventory.supplier_products%rowtype;
  calculated_price numeric(12,2);
  accumulated bigint;
  merchandise numeric(12,2) := 0;
  shipping numeric(12,2);
  total_cost numeric(12,2);
  already_reserved numeric;
  new_order uuid;
begin
  select * into state from inventory.demo_state where singleton for update;
  if not found then raise exception 'Demo state is missing'; end if;
  if supplier_name is null or btrim(supplier_name) = '' or request_key is null
     or btrim(request_key) = '' then raise exception 'Supplier and idempotency key are required'; end if;
  if requested_lines is null or jsonb_typeof(requested_lines) <> 'array'
     or jsonb_array_length(requested_lines) = 0 then raise exception 'Lines must be a nonempty array'; end if;
  for item in select value from jsonb_array_elements(requested_lines) loop
    if jsonb_typeof(item) <> 'object' or not (item ?& array['sku','quantity'])
       or (select count(*) from jsonb_object_keys(item)) <> 2
       or jsonb_typeof(item->'sku') <> 'string' or btrim(item->>'sku') = ''
       or jsonb_typeof(item->'quantity') <> 'number'
       or (item->>'quantity') !~ '^[1-9][0-9]*$' then
      raise exception 'Each line must contain a SKU and positive integer quantity';
    end if;
    if (item->>'quantity')::numeric > 2147483647 then raise exception 'Quantity is too large'; end if;
  end loop;
  if (select count(*) from jsonb_array_elements(requested_lines)) <>
     (select count(distinct value->>'sku') from jsonb_array_elements(requested_lines)) then
    raise exception 'Duplicate SKU lines are not allowed';
  end if;
  select jsonb_agg(value order by value->>'sku') into normalized from jsonb_array_elements(requested_lines);
  payload := jsonb_build_object('supplier', supplier_name, 'lines', normalized);
  select * into previous from inventory.purchase_orders
    where run_id = state.run_id and idempotency_key = request_key;
  if found then
    if previous.status = 'cancelled' then raise exception 'This key belongs to a cancelled order; use the next key scenario:supplier:n'; end if;
    if previous.payload <> payload then raise exception 'Idempotency key reused with different payload'; end if;
    return jsonb_build_object('order_id', previous.id, 'status', previous.status, 'total', previous.total);
  end if;

  select * into supplier from inventory.suppliers where name = supplier_name;
  if not found then raise exception 'Unknown supplier'; end if;
  for item in select value from jsonb_array_elements(normalized) loop
    sku_value := item->>'sku'; quantity_value := (item->>'quantity')::integer;
    select * into product from inventory.products where sku = sku_value and active;
    if not found then raise exception 'Unknown or inactive SKU: %', sku_value; end if;
    select * into offer from inventory.supplier_products
      where supplier_id = supplier.id and product_id = product.id;
    if not found then raise exception 'Supplier does not offer SKU: %', sku_value; end if;
    if quantity_value < offer.moq or quantity_value % offer.pack_size <> 0 then
      raise exception 'Invalid MOQ or pack size for SKU: %', sku_value;
    end if;
    select coalesce(sum(l.quantity),0) into accumulated from inventory.po_lines l
      join inventory.purchase_orders o on o.id = l.order_id
      where o.run_id = state.run_id and o.status <> 'cancelled' and l.product_id = product.id;
    if accumulated + quantity_value > product.cumulative_cap then
      raise exception 'Cumulative cap exceeded for SKU: %', sku_value;
    end if;
    select pb.unit_price into calculated_price from inventory.price_breaks pb
      where pb.supplier_id = supplier.id and pb.product_id = product.id
        and pb.min_quantity <= quantity_value order by pb.min_quantity desc limit 1;
    if not found then calculated_price := offer.unit_price; end if;
    merchandise := merchandise + calculated_price * quantity_value;
  end loop;
  if merchandise < supplier.minimum_order then raise exception 'Supplier minimum order not met'; end if;
  shipping := case when merchandise < supplier.free_shipping_threshold then supplier.shipping_fee else 0 end;
  total_cost := merchandise + supplier.order_fee + shipping;
  select coalesce(sum(total),0) into already_reserved from inventory.purchase_orders where run_id = state.run_id and status <> 'cancelled';
  if already_reserved + total_cost > state.budget then raise exception 'Budget exceeded'; end if;

  insert into inventory.purchase_orders (run_id, supplier_id, idempotency_key, payload,
    created_on, merchandise_total, order_fee, shipping_fee, total)
  values (state.run_id, supplier.id, request_key, payload, state.simulated_date,
    merchandise, supplier.order_fee, shipping, total_cost) returning id into new_order;
  insert into inventory.po_lines (order_id, product_id, quantity, unit_price)
  select new_order, p.id, (line.value->>'quantity')::integer,
    coalesce((select pb.unit_price from inventory.price_breaks pb
      where pb.supplier_id=supplier.id and pb.product_id=p.id
        and pb.min_quantity <= (line.value->>'quantity')::integer
      order by pb.min_quantity desc limit 1), sp.unit_price)
  from jsonb_array_elements(normalized) line(value)
  join inventory.products p on p.sku=line.value->>'sku'
  join inventory.supplier_products sp on sp.product_id=p.id and sp.supplier_id=supplier.id;
  return jsonb_build_object('order_id', new_order, 'status', 'draft', 'total', total_cost);
end;
$$;

create or replace function public.send_inventory_order(order_id uuid) returns jsonb
language plpgsql security invoker set search_path = pg_catalog, inventory
as $$
declare state inventory.demo_state%rowtype; target inventory.purchase_orders%rowtype; lead integer;
begin
  select * into state from inventory.demo_state where singleton for update;
  if not found then raise exception 'Demo state is missing'; end if;
  select * into target from inventory.purchase_orders o where o.id=order_id and o.run_id=state.run_id;
  if not found then raise exception 'Order not found in current run'; end if;
  if target.status = 'cancelled' then raise exception 'Cannot send a cancelled order'; end if;
  if target.status = 'draft' then
    select max(coalesce(sim.actual_lead_days, sp.lead_days)) into lead
    from inventory.po_lines l join inventory.products p on p.id=l.product_id
    join inventory.suppliers s on s.id=target.supplier_id
    join inventory.supplier_products sp on sp.supplier_id=s.id and sp.product_id=p.id
    left join inventory.simulated_lead_overrides sim on sim.scenario=state.scenario
      and sim.supplier_id=sp.supplier_id and sim.product_id=sp.product_id
    where l.order_id=target.id;
    if lead is null then raise exception 'Order has no valid lines'; end if;
    update inventory.purchase_orders set status='sent', due_on=state.simulated_date + lead
      where id=target.id returning * into target;
  end if;
  return jsonb_build_object('order_id', target.id, 'status', target.status, 'due_on', target.due_on);
end;
$$;

create or replace function public.inventory_status() returns jsonb
language sql stable security invoker set search_path = pg_catalog, inventory
as $$
  select jsonb_build_object(
    'message_seed', d.message_seed, 'run_id', d.run_id, 'scenario', d.scenario, 'simulated_date', d.simulated_date,
    'deadline', d.deadline, 'currency', d.currency, 'budget', d.budget,
    'reserved', coalesce((select sum(o.total) from inventory.purchase_orders o where o.run_id=d.run_id and o.status <> 'cancelled'),0),
    'products', coalesce((select jsonb_agg(jsonb_build_object(
      'sku', p.sku, 'name', p.name, 'on_hand', st.on_hand,
      'safety_stock', p.safety_stock, 'cumulative_cap', p.cumulative_cap,
      'annual_holding_rate', p.annual_holding_rate,
      'on_order', coalesce((select sum(l.quantity) from inventory.po_lines l
        join inventory.purchase_orders o on o.id=l.order_id
        where o.run_id=d.run_id and o.status='sent' and l.product_id=p.id),0),
      'reserved_units', coalesce((select sum(l.quantity) from inventory.po_lines l
        join inventory.purchase_orders o on o.id=l.order_id
        where o.run_id=d.run_id and o.status <> 'cancelled' and l.product_id=p.id),0)
    ) order by p.sku) from inventory.products p join inventory.stock st on st.product_id=p.id
    where p.active), '[]'::jsonb))
  from inventory.demo_state d where d.singleton;
$$;

create or replace function public.inventory_orders() returns jsonb
language sql stable security invoker set search_path = pg_catalog, inventory
as $$
  select coalesce(jsonb_agg(jsonb_build_object('id',o.id,'idempotency_key',o.idempotency_key,'supplier',s.name,'status',o.status,
    'created_on',o.created_on,'due_on',o.due_on,'received_on',o.received_on,
    'cancelled_on',o.cancelled_on,'cancel_reason',o.cancel_reason,'cancel_message_id',o.cancel_message_id,'total',o.total,
    'lines',coalesce((select jsonb_agg(jsonb_build_object('sku',p.sku,'quantity',l.quantity,
      'unit_price',l.unit_price) order by p.sku) from inventory.po_lines l
      join inventory.products p on p.id=l.product_id where l.order_id=o.id),'[]'::jsonb))
    order by o.created_on,o.id),'[]'::jsonb)
  from inventory.demo_state d join inventory.purchase_orders o on o.run_id=d.run_id
    join inventory.suppliers s on s.id=o.supplier_id where d.singleton;
$$;

create or replace function public.inventory_run_audit(requested_run_id uuid) returns jsonb
language plpgsql stable security invoker set search_path = pg_catalog, inventory
as $$
declare result jsonb;
begin
  if requested_run_id is null then raise exception 'A run ID is required'; end if;
  select jsonb_build_object(
    'run_id',requested_run_id,
    'orders',coalesce((select jsonb_agg(jsonb_build_object(
      'id',o.id,'idempotency_key',o.idempotency_key,'supplier',s.name,'status',o.status,
      'created_on',o.created_on,'due_on',o.due_on,'received_on',o.received_on,
      'cancelled_on',o.cancelled_on,'cancel_reason',o.cancel_reason,'cancel_message_id',o.cancel_message_id,
      'merchandise_total',o.merchandise_total,'order_fee',o.order_fee,
      'shipping_fee',o.shipping_fee,'total',o.total,
      'lines',coalesce((select jsonb_agg(jsonb_build_object('sku',p.sku,'quantity',l.quantity,
        'unit_price',l.unit_price) order by p.sku) from inventory.po_lines l
        join inventory.products p on p.id=l.product_id where l.order_id=o.id),'[]'::jsonb))
      order by o.created_on,o.id) from inventory.purchase_orders o
      join inventory.suppliers s on s.id=o.supplier_id where o.run_id=requested_run_id),'[]'::jsonb),
    'decisions',coalesce((select jsonb_agg(jsonb_build_object('id',d.id,'date',d.decision_date,
      'scenario',d.scenario,'decision',d.decision) order by d.id)
      from inventory.agent_decisions d where d.run_id=requested_run_id),'[]'::jsonb)
  ) into result;
  return result;
end;
$$;

create function public.cancel_inventory_order(order_id uuid, reason text, message_id bigint default null) returns jsonb
language plpgsql security invoker set search_path=pg_catalog,inventory as $$
declare state inventory.demo_state%rowtype; target inventory.purchase_orders%rowtype; supplier_name text;
begin
 select * into state from inventory.demo_state where singleton for update;
 if not found then raise exception 'Demo state is missing'; end if;
 select * into target from inventory.purchase_orders o where o.id=order_id and o.run_id=state.run_id;
 if not found then raise exception 'Order not found in current run'; end if;
 select name into supplier_name from inventory.suppliers where id=target.supplier_id;
 if target.status='cancelled' then
   return jsonb_build_object('order_id',target.id,'supplier',supplier_name,'status',target.status,'cancelled_on',target.cancelled_on,'released_budget',target.total,'already_cancelled',true);
 end if;
 if target.status='received' then raise exception 'Received orders cannot be cancelled'; end if;
 if target.status <> 'draft' and not (target.status='sent' and target.due_on > state.simulated_date) then
   raise exception 'Only draft or not-yet-due sent orders can be cancelled'; end if;
 if reason is null or length(btrim(reason))=0 or length(reason)>500 then raise exception 'Reason must be 1 to 500 characters'; end if;
 if message_id is not null and not exists (select 1 from inventory.supplier_messages m
   where m.id=message_id and m.scenario=state.scenario and
     (m.run_id is null or (m.run_id=state.run_id and m.message_date <= state.simulated_date))) then
   raise exception 'Supplier message is not visible in the current run'; end if;
 update inventory.purchase_orders o set status='cancelled', cancelled_on=state.simulated_date, cancel_reason=reason, cancel_message_id=message_id where o.id=target.id;
 return jsonb_build_object('order_id',target.id,'supplier',supplier_name,'status','cancelled','cancelled_on',state.simulated_date,'released_budget',target.total);
end;
$$;
revoke all on function public.cancel_inventory_order(uuid,text,bigint) from public, anon, authenticated;
grant execute on function public.cancel_inventory_order(uuid,text,bigint) to service_role;
