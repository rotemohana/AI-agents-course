-- Supabase migration version: 20261129115753.
-- Returns historical orders and decisions for exactly one run; never exposed as a model tool.
create function public.inventory_run_audit(requested_run_id uuid) returns jsonb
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
revoke all on function public.inventory_run_audit(uuid) from public, anon, authenticated;
grant execute on function public.inventory_run_audit(uuid) to service_role;
