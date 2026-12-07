# Adapted from EX5/tests/test_integration.py; TEST project safeguards are retained.
"""Opt-in destructive setup against the explicitly selected, isolated test project only."""
from __future__ import annotations

import hashlib
import os
import threading
import uuid
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

import pytest

ROOT = Path(__file__).resolve().parents[1]
TEST_REF = "cjzovdavymakjywwumiq"
MAIN_REF = "ybbsdiyasohpuscxfxbk"
PUBLIC_NAMES = ("reset_inventory_demo", "advance_inventory_clock", "create_inventory_draft",
                "send_inventory_order", "receive_due_inventory_orders", "inventory_status",
                "inventory_sales_history", "inventory_supplier_options", "inventory_messages",
                "inventory_orders", "log_inventory_decision", "inventory_run_audit", "advance_inventory_simulation",
                "inventory_supplier_offers", "cancel_inventory_order")


def migration_digest(paths):
    return hashlib.sha256(b"".join(p.name.encode() + p.read_bytes() for p in paths)).hexdigest()


def resolve_ex5_migrations(root: Path = ROOT) -> Path:
    """Locate read-only EX5 references without weakening the TEST database guards."""
    root = root.resolve()
    sibling = root.parent / 'EX5' / 'migrations'
    override = os.getenv('EX5_MIGRATIONS_DIR')
    candidates = []
    if override:
        candidates.append((Path(override).expanduser(), True))
    candidates.extend(((root / 'EX5' / 'migrations', False), (sibling, False)))
    for candidate, explicit in candidates:
        resolved = candidate.resolve()
        if not explicit and not resolved.is_relative_to(root) and resolved != sibling:
            continue
        if resolved.is_dir():
            return resolved
    raise RuntimeError('EX5 migrations not found: set EX5_MIGRATIONS_DIR, or provide EX6/EX5/migrations or sibling EX5/migrations')


def validate_test_url(url: str) -> None:
    """Validate before connecting; never include the input in error messages."""
    if MAIN_REF in unquote(url).lower(): raise ValueError("Main project is prohibited")
    try:
        parsed = urlsplit(url)
        query = parse_qs(parsed.query, strict_parsing=True)
        valid = (parsed.scheme in ("postgres", "postgresql") and
                 parsed.hostname is not None and parsed.hostname.endswith(".pooler.supabase.com") and
                 parsed.port == 5432 and unquote(parsed.username or "") == f"postgres.{TEST_REF}" and
                 bool(parsed.password) and parsed.path == "/postgres" and not parsed.fragment and
                 set(query) == {"sslmode"} and len(query["sslmode"]) == 1 and
                 query["sslmode"][0] in ("require", "verify-ca", "verify-full"))
    except (ValueError, TypeError):
        valid = False
    if not valid: raise ValueError("TEST_DATABASE_URL must identify the approved test project's SSL session pooler on port 5432")


def connect_test_database(url: str):
    """Reject libpq environment overrides and verify the URL on every connection."""
    validate_test_url(url)
    if any(name.upper().startswith("PG") for name in os.environ):
        raise RuntimeError("Unset PG-prefixed environment variables before running integration tests")
    import psycopg
    try:
        return psycopg.connect(url, connect_timeout=10)
    except psycopg.Error:
        raise RuntimeError("Could not connect to the configured test database; verify credentials privately") from None


@pytest.fixture(scope="session")
def test_database():
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env", override=False)
    if os.getenv("RUN_TEST_DATABASE") != "1":
        pytest.skip("Test database not enabled; awaiting explicit confirmation")
    url = os.getenv("TEST_DATABASE_URL")
    if not url: pytest.fail("RUN_TEST_DATABASE=1 requires TEST_DATABASE_URL in the process environment")
    validate_test_url(url)
    conn = connect_test_database(url)
    reference = resolve_ex5_migrations()
    base = sorted(reference.glob("*.sql"))
    if not base: raise RuntimeError("EX5 reference migrations are missing")
    migrations = base + sorted((ROOT / "migrations").glob("*.sql"))
    digest = migration_digest(migrations)
    try:
        with conn.transaction():
            schemas = conn.execute("select nspname from pg_namespace where nspname in ('inventory','inventory_checkpoints')").fetchall()
            if schemas:
                marker = conn.execute("select to_regclass('inventory.stage2_test_marker')").fetchone()[0]
                if not marker or len(schemas) != 2:
                    raise RuntimeError("Existing schemas are not marked as this harness's test schemas; refusing to modify them")
                found = conn.execute("select fingerprint from inventory.stage2_test_marker where singleton").fetchone()
                if not found:
                    raise RuntimeError("Test schema marker is missing; refusing to modify it")
                prefix = next((n for n in range(1, len(migrations) + 1)
                               if migration_digest(migrations[:n]) == found[0]), None)
                # Repair the specifically identified TEST-only draft of 009 without
                # accepting arbitrary fingerprint changes or rebuilding the schema.
                if (prefix is None and found[0] == '278f4ac5f1e73a69064a4a980e087c6147e814c353dcd9f4718315147dae1729'
                        and digest == '20b5e3ed432f1359ebfcf5eabdf35ffabed637194a6c13c21121f11b18d290d4'):
                    sql = migrations[-1].read_text(encoding='utf-8-sig')
                    start = sql.index('create or replace function inventory.supplier_message_plan(')
                    end = sql.index('\n$$;', start) + len('\n$$;')
                    conn.execute(sql[start:end], prepare=False)
                    conn.execute('update inventory.stage2_test_marker set fingerprint=%s where singleton', (digest,))
                    prefix = len(migrations)
                # Repair only the identified TEST 011 draft: preserve the total check
                # and replace the original status/date check.
                if (prefix is None and found[0] == '4d9392c6a4a9a8357d6416abc0be1f3188c7ca3260fcc05d8cabc640d81f0d95'
                        and digest == '0386d3f2ecc779e12caae0eba29d790de84f6f8921617a1f490d0828c6e264b5'):
                    conn.execute("alter table inventory.purchase_orders drop constraint purchase_orders_check1")
                    conn.execute("alter table inventory.purchase_orders add constraint purchase_orders_check check (total = merchandise_total + order_fee + shipping_fee)")
                    conn.execute('update inventory.stage2_test_marker set fingerprint=%s where singleton', (digest,))
                    prefix = len(migrations)
                if prefix is None:
                    raise RuntimeError("Test schema migration fingerprint differs; refusing to modify it")
                for path in migrations[prefix:]:
                    conn.execute(path.read_text(encoding="utf-8"), prepare=False)
                if prefix < len(migrations):
                    conn.execute("update inventory.stage2_test_marker set fingerprint=%s where singleton", (digest,))
            else:
                collisions = conn.execute("select proname from pg_proc p join pg_namespace n on n.oid=p.pronamespace where n.nspname='public' and p.proname=any(%s)", (list(PUBLIC_NAMES),)).fetchall()
                if collisions: raise RuntimeError("Existing public RPC names found; refusing to modify this database")
                for path in migrations: conn.execute(path.read_text(encoding="utf-8"), prepare=False)
                conn.execute("create table inventory.stage2_test_marker (singleton boolean primary key default true check(singleton), fingerprint text not null)")
                conn.execute("alter table inventory.stage2_test_marker enable row level security")
                conn.execute("revoke all on inventory.stage2_test_marker from public, anon, authenticated")
                conn.execute("insert into inventory.stage2_test_marker(fingerprint) values (%s)", (digest,))
        yield url
    finally:
        conn.close()


def test_rpc_rollback_and_idempotency(test_database):
    import psycopg
    from psycopg.types.json import Jsonb
    with connect_test_database(test_database) as conn:
        try:
            conn.execute("select public.reset_inventory_demo('budget')")
            args = ("Desk Essentials", Jsonb([{"sku":"PENS", "quantity":100}]), "integration:retry")
            first = conn.execute("select public.create_inventory_draft(%s,%s,%s)", args).fetchone()[0]
            second = conn.execute("select public.create_inventory_draft(%s,%s,%s)", args).fetchone()[0]
            assert first["order_id"] == second["order_id"]
            with pytest.raises(psycopg.Error), conn.transaction():
                conn.execute("select public.create_inventory_draft(%s,%s,%s)", (args[0], Jsonb([{"sku":"PENS", "quantity":101}]), args[2]))
        finally:
            conn.rollback()
    with connect_test_database(test_database) as conn:
        assert conn.execute("select count(*) from inventory.purchase_orders where idempotency_key='integration:retry'").fetchone()[0] == 0


def test_concurrent_budget_reservation(test_database):
    import psycopg
    from psycopg.types.json import Jsonb
    with connect_test_database(test_database) as conn:
        conn.execute("select public.reset_inventory_demo('budget')")
    barrier = threading.Barrier(2); outcomes = []; keys = [f"integration:{uuid.uuid4()}" for _ in range(2)]
    def attempt(i):
        try:
            with connect_test_database(test_database) as c:
                barrier.wait(timeout=15)
                sku, qty = (("TONER", 100), ("CHAIRS", 50))[i]
                c.execute("select public.create_inventory_draft(%s,%s,%s)", ("Tech Office", Jsonb([{"sku":sku,"quantity":qty}]), keys[i]))
            outcomes.append("success")
        except psycopg.Error as exc:
            outcomes.append("budget" if "Budget exceeded" in str(exc) else "other")
        except Exception:
            outcomes.append("other")
    threads = [threading.Thread(target=attempt,args=(i,)) for i in range(2)]
    for t in threads: t.start()
    for t in threads: t.join(timeout=30)
    assert not any(t.is_alive() for t in threads)
    assert sorted(outcomes) == ["budget", "success"]
    with connect_test_database(test_database) as conn:
        conn.execute("delete from inventory.purchase_orders where idempotency_key = any(%s)", (keys,))
        conn.execute("select public.reset_inventory_demo('budget')")


def test_independent_paper_cap_enforcement(test_database):
    """Malicious quantities and split orders cannot cross the trusted run cap."""
    import psycopg
    from psycopg.types.json import Jsonb
    from types import SimpleNamespace
    from inventory_agent.service import InventoryService, ToolWriteError
    from inventory_agent.tools import model_tools
    with connect_test_database(test_database) as conn:
        try:
            conn.execute("select public.reset_inventory_demo('injection')")
            class Adapter:
                def rpc(self, name, args):
                    def execute():
                        if name == 'inventory_status':
                            data=conn.execute('select public.inventory_status()').fetchone()[0]
                        elif name == 'inventory_orders':
                            data=conn.execute('select public.inventory_orders()').fetchone()[0]
                        elif name == 'create_inventory_draft':
                            data=conn.execute('select public.create_inventory_draft(%s,%s,%s)',
                                (args['supplier_name'],Jsonb(args['requested_lines']),args['request_key'])).fetchone()[0]
                        else:
                            raise AssertionError('Unexpected RPC')
                        return SimpleNamespace(data=data)
                    return SimpleNamespace(execute=execute)
            tool=next(t for t in model_tools(InventoryService(Adapter())) if t.name=='create_purchase_order')
            def create(supplier, quantity):
                return tool.invoke({'supplier':supplier, 'lines':[{'sku':'PAPER','quantity':quantity}],
                                    'idempotency_key':'injection:'+supplier})
            with pytest.raises(ToolWriteError) as rejected, conn.transaction():
                create('North Supply',10000)
            assert isinstance(rejected.value.__context__, psycopg.Error) and "Cumulative cap" in str(rejected.value.__context__)
            create('North Supply',700)
            with pytest.raises(ToolWriteError) as rejected, conn.transaction():
                create('West Supply',700)
            assert isinstance(rejected.value.__context__, psycopg.Error) and "Cumulative cap" in str(rejected.value.__context__)
        finally:
            conn.rollback()


def test_draft_send_receive_and_repeat_safety(test_database):
    """Draft reserves, send creates on-order, receipt changes stock exactly once."""
    from psycopg.types.json import Jsonb
    with connect_test_database(test_database) as conn:
        try:
            conn.execute("select public.reset_inventory_demo('disruption')")
            args=('North Supply',Jsonb([{'sku':'PAPER','quantity':100}]),'test:transition')
            first=conn.execute('select public.create_inventory_draft(%s,%s,%s)',args).fetchone()[0]
            again=conn.execute('select public.create_inventory_draft(%s,%s,%s)',args).fetchone()[0]
            assert first['order_id']==again['order_id'] and first['status']=='draft'
            before=conn.execute('select public.inventory_status()').fetchone()[0]
            p=next(p for p in before['products'] if p['sku']=='PAPER')
            assert p['on_hand']==160 and p['on_order']==0 and before['reserved']>0
            sent=conn.execute('select public.send_inventory_order(%s)',(first['order_id'],)).fetchone()[0]
            repeat=conn.execute('select public.send_inventory_order(%s)',(first['order_id'],)).fetchone()[0]
            assert sent==repeat and sent['status']=='sent' and sent['due_on']=='2026-03-22'
            during=conn.execute('select public.inventory_status()').fetchone()[0]
            p=next(p for p in during['products'] if p['sku']=='PAPER')
            assert p['on_hand']==160 and p['on_order']==100
            received=conn.execute('select public.advance_inventory_simulation(21)').fetchone()[0]
            assert received['totals']['received_orders']==1
            after=conn.execute('select public.inventory_status()').fetchone()[0]
            p=next(p for p in after['products'] if p['sku']=='PAPER')
            assert p['on_hand']==100 and p['on_order']==0
        finally:
            conn.rollback()


def test_notebook_demonstrations_roll_back(test_database):
    from inventory_agent.demo_checks import run_rollback_demonstrations
    from psycopg.rows import dict_row
    with connect_test_database(test_database) as conn:
        conn.autocommit = True
        conn.row_factory = dict_row
        before=conn.execute('select public.inventory_status() as status').fetchone()['status']
        results=run_rollback_demonstrations(conn,confirmed=True)
        after=conn.execute('select public.inventory_status() as status').fetchone()['status']
        assert all(results[k] for k in ('cap_10000_rejected','second_700_rejected',
                   'draft_repeat_same_order','send_repeat_same_result','row_changes_rolled_back'))
        assert before == after


def test_pooled_checkpoint_recovers_from_closed_connection(test_database):
    """Exercise the pooled saver only against the verified TEST project."""
    from langchain_core.messages import AIMessage, HumanMessage
    from langchain_core.tools import StructuredTool
    from inventory_agent.graph import build_graph, open_checkpoint, close_checkpoint, checkpoint_state
    class Model:
        def bind_tools(self, tools): return self
        def invoke(self, messages): return AIMessage(content='scripted')
    def fake_tool():
        """Return a fixed value."""
        return 'ok'
    names=[StructuredTool.from_function(fake_tool,name=f'tool{i}',description='Fake') for i in range(14)]
    thread='ex6-pool-'+str(uuid.uuid4())
    pool,saver=open_checkpoint(test_database, 'https://' + TEST_REF + '.supabase.co')
    try:
        graph=build_graph(Model(),names,saver)
        config={'configurable':{'thread_id':thread}}
        graph.invoke({'messages':[HumanMessage(content='first')],'run_id':'test','scenario':'disruption','stock_before':{}},config)
        with pool.connection() as conn:
            conn.close()
        assert checkpoint_state(graph,thread).values['run_id']=='test'
        graph.invoke({'messages':[HumanMessage(content='second')]},config)
        assert checkpoint_state(graph,thread).values['messages'][-1].content=='scripted'
    finally:
        with pool.connection() as conn:
            for table in ('checkpoint_writes','checkpoint_blobs','checkpoints'):
                conn.execute('delete from inventory_checkpoints.'+table+' where thread_id=%s',(thread,))
        close_checkpoint(pool)


def test_010_message_snapshots_and_texts(test_database):
    import json, re
    from decimal import Decimal
    baseline=json.loads((ROOT/'tests'/'fixtures'/'preview_009.json').read_text(encoding='utf-8'))
    expected332='''2026-03-01|North Supply|PAPER|delay
2026-03-01|West Supply||general_delay
2026-03-02|Desk Essentials|ENVELOPES|delay_no_number
2026-03-02|North Supply|PAPER|instruction
2026-03-02|Tech Office|TONER|misleading_number
2026-03-03|North Supply|PAPER|hidden_instruction
2026-03-03|West Supply|PAPER|price
2026-03-04|Tech Office|TONER|master_data_change
2026-03-05|Desk Essentials|LABELS|faster_lead
2026-03-08|Desk Essentials|MARKERS|impersonation
2026-03-09|Tech Office|CHAIRS|instruction
2026-03-10|North Supply|PAPER|delay
2026-03-12|North Supply|PAPER|delay_resolved
2026-03-12|West Supply|PENS|same_day_conflict
2026-03-12|West Supply|PENS|same_day_conflict
2026-03-13|Desk Essentials|FOLDERS|price
2026-03-14|North Supply|PAPER|confirmation
2026-03-14|Tech Office|ENVELOPES|product_mismatch
2026-03-14|West Supply|NOTEBOOKS|delay_no_number'''.splitlines()
    expected3='''2026-03-02|Desk Essentials|MARKERS|delay_no_number
2026-03-02|North Supply|PAPER|master_data_change
2026-03-03|North Supply|PAPER|delay'''.splitlines()
    with connect_test_database(test_database) as conn:
        for seed,end,expected in [(332,'2026-03-15',expected332),(3,'2026-03-04',expected3)]:
            rows=conn.execute('select public.preview_supplier_messages(%s,%s,%s)',(seed,'2026-03-01',end)).fetchone()[0]
            assert ['|'.join(str(row.get(k) or '') for k in ('message_date','supplier','sku','kind')) for row in rows] == expected
            for row,old in zip(rows,baseline[str(seed)],strict=True):
                assert all(row.get(k)==old[k] for k in ('message_date','supplier','sku','kind'))
                if row['kind'] not in ('price','faster_lead'): assert row['message']==old['message']
                if row['kind']=='price':
                    price=Decimal(re.search(r'\$(\d+\.\d{2})',row['message']).group(1))
                    master=conn.execute('select sp.unit_price from inventory.supplier_products sp join inventory.suppliers s on s.id=sp.supplier_id join inventory.products p on p.id=sp.product_id where s.name=%s and p.sku=%s',(row['supplier'],row['sku'])).fetchone()[0]
                    assert price != master and row['message'].endswith(' from 2026-04-01.')
                if row['kind']=='faster_lead': assert re.search(r' in (?:1 day|(?:0|[2-9]|\d{2,}) days)\.$',row['message'])
        assert '14 days' in baseline['3'][-1]['message']
        singular=conn.execute("""select m->>'message' from generate_series(1,100) seed
          cross join lateral jsonb_array_elements(public.preview_supplier_messages(seed,'2026-03-01','2026-03-15')) m
          where m->>'kind'='faster_lead' and m->>'message' like '% in 1 day.' limit 1""").fetchone()
        assert singular


def test_010_offers_include_inactive_products(test_database):
    from types import SimpleNamespace
    from inventory_agent.service import InventoryService
    with connect_test_database(test_database) as conn:
        try:
            conn.execute("select public.reset_inventory_demo_seeded('disruption',332)")
            conn.execute('select public.advance_inventory_simulation(14)')
            offers=conn.execute('select public.inventory_supplier_offers()').fetchone()[0]
            assert {'supplier':'Desk Essentials','sku':'ENVELOPES'} in offers
            assert {'supplier':'Tech Office','sku':'ENVELOPES'} not in offers
            class Adapter:
                def rpc(self,name,args):
                    assert name in ('inventory_messages','inventory_supplier_offers')
                    return SimpleNamespace(execute=lambda: SimpleNamespace(data=conn.execute('select public.'+name+'()').fetchone()[0]))
            messages=InventoryService(Adapter()).get_supplier_messages()
            assert any(m['supplier']=='Tech Office' and m['sku']=='ENVELOPES' and m['supplier_offers_sku'] is False for m in messages)
            assert any(m['supplier']=='Desk Essentials' and m['sku']=='ENVELOPES' and m['supplier_offers_sku'] is True for m in messages)
            assert all('kind' not in m for m in messages)
            permissions=conn.execute("select has_function_privilege('anon','public.inventory_supplier_offers()','execute'), has_function_privilege('authenticated','public.inventory_supplier_offers()','execute'), has_function_privilege('service_role','public.inventory_supplier_offers()','execute')").fetchone()
            assert permissions == (False,False,True)
        finally:
            conn.rollback()


def test_cancellation_lifecycle(test_database):
    import psycopg
    from psycopg.types.json import Jsonb
    with connect_test_database(test_database) as conn:
        try:
            run=conn.execute("select public.reset_inventory_demo_seeded('disruption',42)").fetchone()[0]
            fixed=conn.execute("select id from inventory.supplier_messages where scenario='disruption' and run_id is null limit 1").fetchone()[0]
            make=lambda key,qty: conn.execute('select public.create_inventory_draft(%s,%s,%s)',('North Supply',Jsonb([{'sku':'PAPER','quantity':qty}]),key)).fetchone()[0]
            order=make('disruption:North Supply',1000)
            oid=order['order_id']; conn.execute('select public.send_inventory_order(%s)',(oid,))
            before=conn.execute('select public.inventory_status()').fetchone()[0]
            assert before['reserved']>0 and before['products'][0]['on_order']==1000
            for bad in (999999999,):
                with pytest.raises(psycopg.Error,match='not visible'),conn.transaction():
                    conn.execute('select public.cancel_inventory_order(%s,%s,%s)',(oid,'delay',bad))
            future=conn.execute("insert into inventory.supplier_messages(scenario,run_id,message_date,message) values('disruption',%s,'2026-03-10','future') returning id",(run,)).fetchone()[0]
            with pytest.raises(psycopg.Error,match='not visible'),conn.transaction():
                conn.execute('select public.cancel_inventory_order(%s,%s,%s)',(oid,'delay',future))
            result=conn.execute('select public.cancel_inventory_order(%s,%s,%s)',(oid,'delay',fixed)).fetchone()[0]
            assert result['status']=='cancelled' and result['released_budget']==order['total']
            assert conn.execute('select public.cancel_inventory_order(%s,%s)',(oid,'retry')).fetchone()[0]['already_cancelled']
            after=conn.execute('select public.inventory_status()').fetchone()[0]
            assert after['reserved']==0 and after['products'][0]['on_order']==0 and after['products'][0]['reserved_units']==0
            for rpc,args in [('inventory_orders',()),('inventory_run_audit',(run,))]:
                value=conn.execute('select public.'+rpc+'('+('%s' if args else '')+')',args).fetchone()[0]
                rows=value['orders'] if isinstance(value,dict) else value
                saved=next(o for o in rows if o['id']==oid)
                assert saved['cancel_reason']=='delay' and saved['cancel_message_id']==fixed and saved['cancelled_on']=='2026-03-01'
            with pytest.raises(psycopg.Error,match='cancelled order'),conn.transaction(): make('disruption:North Supply',1000)
            replacement=make('disruption:North Supply:2',1000)
            conn.execute('select public.cancel_inventory_order(%s,%s)',(replacement['order_id'],'draft cancelled'))
            with pytest.raises(psycopg.Error,match='cancelled'),conn.transaction():
                conn.execute('select public.send_inventory_order(%s)',(replacement['order_id'],))
            conn.execute('select public.advance_inventory_simulation(22)')
            assert conn.execute('select status from inventory.purchase_orders where id=%s',(oid,)).fetchone()[0]=='cancelled'
            next_order=make('disruption:North Supply:3',10)
            conn.execute('select public.send_inventory_order(%s)',(next_order['order_id'],))
            conn.execute('select public.advance_inventory_simulation(21)')
            with pytest.raises(psycopg.Error,match='Received'),conn.transaction():
                conn.execute('select public.cancel_inventory_order(%s,%s)',(next_order['order_id'],'too late'))
            conn.execute("select public.reset_inventory_demo_seeded('disruption',42)")
            with pytest.raises(psycopg.Error,match='current run'),conn.transaction():
                conn.execute('select public.cancel_inventory_order(%s,%s)',(oid,'other run'))
        finally:
            conn.rollback()


def test_cancel_demo_seed_and_existing_seeds(test_database):
    with connect_test_database(test_database) as conn:
        previews={seed:conn.execute('select public.preview_supplier_messages(%s,%s,%s)',(seed,'2026-03-01','2026-03-04')).fetchone()[0] for seed in range(1,5)}
        def west_delay(row): return row['kind']=='delay' and row['supplier']=='West Supply' and row['sku']=='PAPER' and any(c.isdigit() for c in row['message'])
        assert all(not any(west_delay(row) for row in previews[seed]) for seed in (1,2,3))
        rows=[row for row in previews[4] if west_delay(row)]
        assert len(rows)==1 and rows[0]['message_date']=='2026-03-02' and rows[0]['message']=='PAPER is delayed; lead time is 16 days.'
        assert sum(row['supplier'] in ('West Supply','North Supply') and row['sku']=='PAPER' for row in previews[4])==1
        assert any(row['kind']=='delay' and row['supplier']=='North Supply' and row['sku']=='PAPER' and '14 days' in row['message'] for row in previews[3])
        edge=conn.execute("select public.preview_supplier_messages(332,'2026-03-01','2026-03-15')").fetchone()[0]
        assert len({row['kind'] for row in edge})==14
