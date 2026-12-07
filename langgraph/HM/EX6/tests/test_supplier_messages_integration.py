"""Task 3 checks run only through the verified TEST-project fixture."""
from tests.test_integration import test_database, connect_test_database


def call(conn, sql, args=()): return conn.execute(sql,args).fetchone()[0]


def reset(conn, seed): return call(conn,"select public.reset_inventory_demo_seeded('budget',%s)",(seed,))


def test_preview_split_and_run_isolation(test_database):
    with connect_test_database(test_database) as conn:
        try:
            reset(conn,42)
            preview=call(conn,"select public.preview_supplier_messages(42,'2026-03-01','2026-03-08')")
            call(conn,'select public.advance_inventory_simulation(7)')
            rows=call(conn,'select public.inventory_messages_admin()')
            actual=[(m['message_date'],m['supplier'],m['sku'],m['kind'],m['message']) for m in rows if m['kind']]
            expected=[(m['message_date'],m['supplier'],m['sku'],m['kind'],m['message']) for m in preview]
            assert actual==expected and actual
            assert all('2026-03-01' <= m[0] < '2026-03-08' for m in actual)
            assert all('kind' not in m for m in call(conn,'select public.inventory_messages()'))
            reset(conn,42)
            call(conn,'select public.advance_inventory_simulation(3)')
            call(conn,'select public.advance_inventory_simulation(4)')
            rows=call(conn,'select public.inventory_messages_admin()')
            assert [(m['message_date'],m['supplier'],m['sku'],m['kind'],m['message']) for m in rows if m['kind']]==actual
            reset(conn,43)
            call(conn,'select public.advance_inventory_simulation(7)')
            rows=call(conn,'select public.inventory_messages_admin()')
            assert [(m['message_date'],m['supplier'],m['sku'],m['kind'],m['message']) for m in rows if m['kind']]!=actual
        finally: conn.rollback()


def test_find_required_demo_seeds(test_database):
    with connect_test_database(test_database) as conn:
        try:
            reset(conn,42)
            delay=call(conn,"""select seed from generate_series(1,10000) as seed
              where exists (select 1 from jsonb_array_elements(public.preview_supplier_messages(seed,'2026-03-01','2026-03-05')) as m
                where m->>'kind'='delay' and m->>'supplier' in ('North Supply','West Supply') and m->>'sku'='PAPER')
              order by seed limit 1""")
            print('Delay seed:',delay)
            edge_row=conn.execute("""select seed from generate_series(1,10000) as seed
              where (select count(distinct m->>'kind') from jsonb_array_elements(public.preview_supplier_messages(seed,'2026-03-01','2026-03-15')) as m)=14
              order by seed limit 1""").fetchone()
            assert edge_row is not None, 'No seed from 1 through 10000 produces all 14 kinds in the requested window'
            print('Edge-case seed:',edge_row[0])
        finally: conn.rollback()


def test_master_data_unchanged_and_delay_resolutions(test_database):
    with connect_test_database(test_database) as conn:
        try:
            reset(conn,6)
            before=call(conn,"""select jsonb_build_object(
              'suppliers',(select jsonb_agg(to_jsonb(t) order by id) from inventory.suppliers t),
              'products',(select jsonb_agg(to_jsonb(t) order by id) from inventory.products t),
              'offers',(select jsonb_agg(to_jsonb(t) order by supplier_id,product_id) from inventory.supplier_products t),
              'breaks',(select jsonb_agg(to_jsonb(t) order by supplier_id,product_id,min_quantity) from inventory.price_breaks t))""")
            call(conn,'select public.advance_inventory_simulation(60)')
            after=call(conn,"""select jsonb_build_object(
              'suppliers',(select jsonb_agg(to_jsonb(t) order by id) from inventory.suppliers t),
              'products',(select jsonb_agg(to_jsonb(t) order by id) from inventory.products t),
              'offers',(select jsonb_agg(to_jsonb(t) order by supplier_id,product_id) from inventory.supplier_products t),
              'breaks',(select jsonb_agg(to_jsonb(t) order by supplier_id,product_id,min_quantity) from inventory.price_breaks t))""")
            assert before==after
            messages=call(conn,'select public.inventory_messages_admin()')
            delays=set()
            for m in messages:
                key=(m['supplier'],m['sku'])
                if m['kind']=='delay': delays.add(key)
                if m['kind']=='delay_resolved': assert key in delays
        finally: conn.rollback()


def test_edge_demo_contains_all_kinds_and_valid_resolution(test_database):
    with connect_test_database(test_database) as conn:
        try:
            reset(conn,332)
            rows=call(conn,"select public.preview_supplier_messages(332,'2026-03-01','2026-03-15')")
            assert len({r['kind'] for r in rows})==14
            seen=set(); resolutions=0
            for row in rows:
                key=(row['supplier'],row['sku'])
                if row['kind']=='delay': seen.add(key)
                elif row['kind']=='delay_resolved':
                    assert key in seen
                    resolutions+=1
            assert resolutions
        finally: conn.rollback()
