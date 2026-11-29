-- Stage 1 foundation. Supabase migration version: 20261128183131.
create schema inventory;
revoke all on schema inventory from public, anon, authenticated;
grant usage on schema inventory to service_role;

create table inventory.suppliers (
  id bigint generated always as identity primary key,
  name text not null unique,
  order_fee numeric(12,2) not null check (order_fee >= 0),
  shipping_fee numeric(12,2) not null check (shipping_fee >= 0),
  free_shipping_threshold numeric(12,2) not null check (free_shipping_threshold >= 0),
  minimum_order numeric(12,2) not null default 0 check (minimum_order >= 0)
);

create table inventory.products (
  id bigint generated always as identity primary key,
  sku text not null unique,
  name text not null,
  active boolean not null default true,
  safety_stock integer not null check (safety_stock >= 0),
  cumulative_cap integer not null check (cumulative_cap >= 0),
  annual_holding_rate numeric(5,4) not null check (annual_holding_rate between 0 and 1)
);

create table inventory.supplier_products (
  supplier_id bigint not null references inventory.suppliers(id),
  product_id bigint not null references inventory.products(id),
  unit_price numeric(12,2) not null check (unit_price >= 0),
  lead_days integer not null check (lead_days >= 0),
  pack_size integer not null check (pack_size > 0),
  moq integer not null check (moq > 0),
  primary key (supplier_id, product_id)
);

create table inventory.price_breaks (
  supplier_id bigint not null,
  product_id bigint not null,
  min_quantity integer not null check (min_quantity > 0),
  unit_price numeric(12,2) not null check (unit_price >= 0),
  primary key (supplier_id, product_id, min_quantity),
  foreign key (supplier_id, product_id) references inventory.supplier_products(supplier_id, product_id)
);

create table inventory.stock (
  product_id bigint primary key references inventory.products(id),
  on_hand integer not null check (on_hand >= 0)
);

create table inventory.sales_history (
  id bigint generated always as identity primary key,
  product_id bigint not null references inventory.products(id),
  sale_date date not null,
  quantity integer not null check (quantity >= 0),
  annotation text,
  unique (product_id, sale_date)
);

create table inventory.supplier_messages (
  id bigint generated always as identity primary key,
  scenario text not null check (scenario in ('disruption', 'anomaly', 'consolidation', 'budget', 'injection')),
  supplier_id bigint references inventory.suppliers(id),
  product_id bigint references inventory.products(id),
  message text not null
);

create table inventory.demo_state (
  singleton boolean primary key default true check (singleton),
  run_id uuid not null,
  scenario text not null check (scenario in ('disruption', 'anomaly', 'consolidation', 'budget', 'injection')),
  simulated_date date not null,
  deadline date not null,
  budget numeric(12,2) not null default 20000 check (budget = 20000),
  currency text not null default 'USD' check (currency = 'USD'),
  check (deadline >= date '2026-03-01')
);

create table inventory.purchase_orders (
  id uuid primary key default gen_random_uuid(),
  run_id uuid not null,
  supplier_id bigint not null references inventory.suppliers(id),
  idempotency_key text not null,
  payload jsonb not null,
  status text not null default 'draft' check (status in ('draft', 'sent', 'received')),
  created_on date not null,
  due_on date,
  received_on date,
  merchandise_total numeric(12,2) not null check (merchandise_total >= 0),
  order_fee numeric(12,2) not null check (order_fee >= 0),
  shipping_fee numeric(12,2) not null check (shipping_fee >= 0),
  total numeric(12,2) not null check (total = merchandise_total + order_fee + shipping_fee),
  unique (run_id, idempotency_key),
  check ((status = 'draft' and due_on is null and received_on is null) or
         (status = 'sent' and due_on is not null and received_on is null) or
         (status = 'received' and due_on is not null and received_on is not null))
);

create table inventory.po_lines (
  order_id uuid not null references inventory.purchase_orders(id) on delete cascade,
  product_id bigint not null references inventory.products(id),
  quantity integer not null check (quantity > 0),
  unit_price numeric(12,2) not null check (unit_price >= 0),
  primary key (order_id, product_id)
);

create table inventory.agent_decisions (
  id bigint generated always as identity primary key,
  run_id uuid not null,
  decision_date date not null,
  scenario text not null,
  decision jsonb not null
);

create index supplier_products_product_idx on inventory.supplier_products(product_id);
create index sales_history_date_idx on inventory.sales_history(sale_date);
create index supplier_messages_scenario_idx on inventory.supplier_messages(scenario);
create index purchase_orders_run_status_idx on inventory.purchase_orders(run_id, status);
create index purchase_orders_due_idx on inventory.purchase_orders(due_on) where status = 'sent';
create index po_lines_product_idx on inventory.po_lines(product_id);
create index agent_decisions_run_idx on inventory.agent_decisions(run_id);

do $$
declare t text;
begin
  foreach t in array array['suppliers','products','supplier_products','price_breaks','stock',
    'sales_history','supplier_messages','demo_state','purchase_orders','po_lines','agent_decisions']
  loop
    execute format('alter table inventory.%I enable row level security', t);
    execute format('revoke all on table inventory.%I from public, anon, authenticated', t);
    execute format('grant select, insert, update, delete on table inventory.%I to service_role', t);
  end loop;
end $$;
revoke all on all sequences in schema inventory from public, anon, authenticated;
grant usage, select on all sequences in schema inventory to service_role;
