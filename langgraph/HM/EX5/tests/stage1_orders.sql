-- Runs against the selected demo database; all fixture mutations and orders roll back.
begin;
create function pg_temp.expect_error(statement text, expected text) returns void language plpgsql as $$
declare message text;
begin
  begin execute statement; exception when others then message := sqlerrm; end;
  if message is null then raise exception 'Expected error containing %, got success', expected; end if;
  if position(lower(expected) in lower(message)) = 0 then
    raise exception 'Expected error containing %, got %', expected, message;
  end if;
end $$;
do $$
declare result jsonb; again jsonb; sale_id bigint; after_id bigint; order_id uuid; initial_stock integer; run uuid;
begin
  select h.id into sale_id from inventory.sales_history h join inventory.products p on p.id=h.product_id
    where p.sku='PENS' and h.sale_date='2026-02-14';
  perform public.reset_inventory_demo('budget');
  if jsonb_array_length(public.inventory_status()->'products') <> 12 then raise exception 'Inventory read failed'; end if;
  if jsonb_array_length(public.inventory_sales_history('PENS',90)) <> 90 then raise exception 'Sales history read failed'; end if;
  if jsonb_array_length(public.inventory_supplier_options('PENS')) <> 2 then raise exception 'Supplier options read failed'; end if;
  if jsonb_array_length(public.inventory_messages()) <> 1 then raise exception 'Scenario messages read failed'; end if;
  select run_id into run from inventory.demo_state where singleton;
  perform public.log_inventory_decision(run, '{"reason":"test"}'::jsonb);
  perform pg_temp.expect_error($q$select public.log_inventory_decision('00000000-0000-0000-0000-000000000000','{"reason":"test"}')$q$,'Run changed');
  select h.id into after_id from inventory.sales_history h join inventory.products p on p.id=h.product_id
    where p.sku='PENS' and h.sale_date='2026-02-14';
  if sale_id <> after_id then raise exception 'Sales ID changed on reset'; end if;
  perform pg_temp.expect_error($q$select public.create_inventory_draft('Desk Essentials','[{"sku":"PENS","quantity":1},{"sku":"PENS","quantity":1}]','dup')$q$,'Duplicate SKU');
  perform pg_temp.expect_error($q$select public.create_inventory_draft('Desk Essentials','[{"sku":"PENS","quantity":1.5}]','frac')$q$,'positive integer');
  perform pg_temp.expect_error($q$select public.create_inventory_draft('Desk Essentials','[{"sku":"PENS","quantity":0}]','zero')$q$,'positive integer');
  perform pg_temp.expect_error($q$select public.create_inventory_draft('Desk Essentials','[{"sku":"PAPER","quantity":1}]','not_offered')$q$,'does not offer');
  update inventory.supplier_products set pack_size=10, moq=20 where supplier_id=(select id from inventory.suppliers where name='Desk Essentials') and product_id=(select id from inventory.products where sku='PENS');
  perform pg_temp.expect_error($q$select public.create_inventory_draft('Desk Essentials','[{"sku":"PENS","quantity":10}]','moq')$q$,'MOQ');
  perform pg_temp.expect_error($q$select public.create_inventory_draft('Desk Essentials','[{"sku":"PENS","quantity":21}]','pack')$q$,'pack');
  update inventory.supplier_products set pack_size=1, moq=1 where supplier_id=(select id from inventory.suppliers where name='Desk Essentials') and product_id=(select id from inventory.products where sku='PENS');
  update inventory.suppliers set minimum_order=1000 where name='Desk Essentials';
  perform pg_temp.expect_error($q$select public.create_inventory_draft('Desk Essentials','[{"sku":"PENS","quantity":100}]','minimum')$q$,'minimum');
  update inventory.suppliers set minimum_order=0 where name='Desk Essentials';
  result := public.create_inventory_draft('Desk Essentials','[{"sku":"PENS","quantity":100},{"sku":"NOTEBOOKS","quantity":100},{"sku":"MARKERS","quantity":100}]','combined');
  if (result->>'total')::numeric <> 620 then raise exception 'Combined cost incorrect: %', result; end if;
  again := public.create_inventory_draft('Desk Essentials','[{"sku":"MARKERS","quantity":100},{"sku":"PENS","quantity":100},{"sku":"NOTEBOOKS","quantity":100}]','combined');
  if result->>'order_id' <> again->>'order_id' then raise exception 'Idempotency failed'; end if;
  if not exists (select 1 from jsonb_array_elements(public.inventory_orders()) x where x->>'idempotency_key'='combined') then
    raise exception 'Order read RPC omitted idempotency key'; end if;
  perform pg_temp.expect_error($q$select public.create_inventory_draft('Desk Essentials','[{"sku":"PENS","quantity":101}]','combined')$q$,'different payload');
  perform public.reset_inventory_demo('budget');
  result := public.create_inventory_draft('Desk Essentials','[{"sku":"PENS","quantity":100}]','pens');
  again := public.create_inventory_draft('Desk Essentials','[{"sku":"NOTEBOOKS","quantity":100}]','notebooks');
  if (result->>'total')::numeric + (again->>'total')::numeric +
     (public.create_inventory_draft('Desk Essentials','[{"sku":"MARKERS","quantity":100}]','markers')->>'total')::numeric <> 750 then
     raise exception 'Separate order costs incorrect'; end if;
  perform public.reset_inventory_demo('budget');
  result := public.create_inventory_draft('Desk Essentials','[{"sku":"PENS","quantity":500}]','pens-discount');
  if (result->>'total')::numeric <> 525 then raise exception 'Pen discount incorrect'; end if;
  result := public.create_inventory_draft('North Supply','[{"sku":"PAPER","quantity":500}]','paper-discount');
  if (result->>'total')::numeric <> 2420 then raise exception 'Paper discount incorrect'; end if;
  perform public.reset_inventory_demo('budget');
  result := public.create_inventory_draft('North Supply','[{"sku":"PAPER","quantity":700}]','cap1');
  perform pg_temp.expect_error($q$select public.create_inventory_draft('West Supply','[{"sku":"PAPER","quantity":501}]','cap2')$q$,'cap');
  perform public.reset_inventory_demo('budget');
  result := public.create_inventory_draft('Tech Office','[{"sku":"TONER","quantity":100}]','toner');
  if (result->>'total')::numeric <> 11430 then raise exception 'Toner cost incorrect'; end if;
  perform pg_temp.expect_error($q$select public.create_inventory_draft('Tech Office','[{"sku":"CHAIRS","quantity":50}]','chair')$q$,'Budget');
  perform public.reset_inventory_demo('budget');
  result := public.create_inventory_draft('Tech Office','[{"sku":"CHAIRS","quantity":50}]','chair');
  if (result->>'total')::numeric <> 8580 then raise exception 'Chair cost incorrect'; end if;
  perform public.reset_inventory_demo('disruption');
  result := public.create_inventory_draft('North Supply','[{"sku":"PAPER","quantity":100}]','paper');
  order_id := (result->>'order_id')::uuid;
  select on_hand into initial_stock from inventory.stock where product_id=(select id from inventory.products where sku='PAPER');
  result := public.send_inventory_order(order_id);
  if result->>'due_on' <> '2026-03-22' then raise exception 'Override due date incorrect: %',result; end if;
  if (select (x->>'on_order')::integer from jsonb_array_elements(public.inventory_status()->'products') x where x->>'sku'='PAPER') <> 100 then
    raise exception 'Sent quantity missing from on_order'; end if;
  again := public.send_inventory_order(order_id);
  if result <> again then raise exception 'Sending is not idempotent'; end if;
  result := public.receive_due_inventory_orders();
  if (result->>'received_orders')::integer <> 0 then raise exception 'Early receipt'; end if;
  perform public.advance_inventory_clock(21);
  result := public.receive_due_inventory_orders();
  if (result->>'received_orders')::integer <> 1 then raise exception 'Due receipt failed: %',result; end if;
  result := public.receive_due_inventory_orders();
  if (result->>'received_orders')::integer <> 0 then raise exception 'Receipt is not idempotent'; end if;
  if (select (x->>'on_order')::integer from jsonb_array_elements(public.inventory_status()->'products') x where x->>'sku'='PAPER') <> 0 then
    raise exception 'Received quantity still counted as on_order'; end if;
  if (select on_hand from inventory.stock where product_id=(select id from inventory.products where sku='PAPER')) <> initial_stock + 100 then raise exception 'Stock receipt incorrect'; end if;
end $$;
rollback;
select 'stage1_orders: all assertions passed; transaction rolled back' as result;
