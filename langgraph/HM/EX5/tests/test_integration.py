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
                "inventory_orders", "log_inventory_decision", "inventory_run_audit")


def migration_digest(paths):
    return hashlib.sha256(b"".join(p.name.encode() + p.read_bytes() for p in paths)).hexdigest()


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
    if os.getenv("RUN_TEST_DATABASE") != "1":
        pytest.skip("Test database not enabled; awaiting explicit confirmation")
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")
    url = os.getenv("TEST_DATABASE_URL")
    if not url: pytest.skip("TEST_DATABASE_URL is missing")
    validate_test_url(url)
    conn = connect_test_database(url)
    migrations = sorted((ROOT / "migrations").glob("*.sql"))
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
    from inventory_agent.service import InventoryService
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
            with pytest.raises(psycopg.Error, match="Cumulative cap"), conn.transaction():
                create('North Supply',10000)
            create('North Supply',700)
            with pytest.raises(psycopg.Error, match="Cumulative cap"), conn.transaction():
                create('West Supply',700)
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
            conn.execute('select public.advance_inventory_clock(21)')
            received=conn.execute('select public.receive_due_inventory_orders()').fetchone()[0]
            repeated=conn.execute('select public.receive_due_inventory_orders()').fetchone()[0]
            assert received['received_orders']==1 and repeated['received_orders']==0
            after=conn.execute('select public.inventory_status()').fetchone()[0]
            p=next(p for p in after['products'] if p['sku']=='PAPER')
            assert p['on_hand']==260 and p['on_order']==0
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
