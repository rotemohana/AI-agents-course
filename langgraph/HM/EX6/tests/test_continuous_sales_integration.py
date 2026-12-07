"""Continuous-sales integration checks; all operations target the verified TEST project."""
import pytest
from psycopg.types.json import Jsonb
from tests.test_integration import test_database, connect_test_database


def call(conn, sql, args=()):
    return conn.execute(sql, args).fetchone()[0]


def reset(conn, scenario='disruption'):
    return call(conn, 'select public.reset_inventory_demo(%s)', (scenario,))


def paper_status(conn):
    return next(p for p in call(conn, 'select public.inventory_status()')['products'] if p['sku']=='PAPER')


def test_seven_days_then_stockout(test_database):
    with connect_test_database(test_database) as conn:
        try:
            run = reset(conn)
            result = call(conn, 'select public.advance_inventory_simulation(7)')
            assert result['from']=='2026-03-01' and result['to']=='2026-03-08'
            assert len(result['days'])==7 and result['totals']['by_sku']['PAPER']=={'sold':140,'unmet':0}
            assert paper_status(conn)['on_hand']==20
            rows = conn.execute('select sale_date, quantity, demand_quantity, unmet_quantity from inventory.sales_history where run_id=%s order by sale_date',(run,)).fetchall()
            assert len(rows)==7 and all(q==d==20 and u==0 for _,q,d,u in rows)
            more = call(conn, 'select public.advance_inventory_simulation(2)')
            assert [(d['sales'][0]['sold'],d['sales'][0]['unmet']) for d in more['days']]==[(20,0),(0,20)]
            assert paper_status(conn)['on_hand']==0
            history=call(conn, "select public.inventory_sales_history('PAPER',90)")
            assert len(history)==90 and sum(row['unmet_quantity'] for row in history)==20
        finally: conn.rollback()


def test_receipt_precedes_sales_on_due_day(test_database):
    with connect_test_database(test_database) as conn:
        try:
            reset(conn)
            order=call(conn,'select public.create_inventory_draft(%s,%s,%s)',('West Supply',Jsonb([{'sku':'PAPER','quantity':100}]),'test:receipt'))
            sent=call(conn,'select public.send_inventory_order(%s)',(order['order_id'],))
            assert sent['due_on']=='2026-03-04'
            conn.execute("update inventory.stock set on_hand=0 where product_id=(select id from inventory.products where sku='PAPER')")
            result=call(conn,'select public.advance_inventory_simulation(4)')
            due_day=result['days'][3]
            assert due_day['date']=='2026-03-04' and due_day['received_orders']==1
            assert due_day['sales'][0]['sold']==20 and paper_status(conn)['on_hand']==80
            assert call(conn,'select received_on from inventory.purchase_orders where id=%s',(order['order_id'],)).isoformat()=='2026-03-04'
        finally: conn.rollback()


def test_delivery_on_final_date_is_received_without_selling_it(test_database):
    with connect_test_database(test_database) as conn:
        try:
            reset(conn)
            order=call(conn,'select public.create_inventory_draft(%s,%s,%s)',('West Supply',Jsonb([{'sku':'PAPER','quantity':100}]),'test:final-day'))
            call(conn,'select public.send_inventory_order(%s)',(order['order_id'],))
            result=call(conn,'select public.advance_inventory_simulation(3)')
            assert result['to']=='2026-03-04' and result['totals']['received_orders']==1
            assert paper_status(conn)['on_hand']==200
        finally: conn.rollback()


def test_sales_after_deadline_and_run_isolation(test_database):
    with connect_test_database(test_database) as conn:
        try:
            old_run=reset(conn)
            result=call(conn,'select public.advance_inventory_simulation(17)')
            assert result['days'][-1]['date']=='2026-03-17'
            assert result['days'][-1]['sales'][0]['demand']==20
            old_count=call(conn,'select count(*) from inventory.sales_history where run_id=%s',(old_run,))
            new_run=reset(conn)
            call(conn,'select public.advance_inventory_simulation(2)')
            assert call(conn,'select count(*) from inventory.sales_history where run_id=%s',(old_run,))==old_count
            history=call(conn,"select public.inventory_sales_history('PAPER',90)")
            assert len(history)==90
            assert len({r['sale_date'] for r in history})==90
            assert call(conn,'select count(*) from inventory.sales_history where run_id=%s',(new_run,))==2
            reset(conn,'consolidation')
            result=call(conn,'select public.advance_inventory_simulation(1)')
            marker=next(s for s in result['days'][0]['sales'] if s['sku']=='MARKERS')
            assert marker['demand']==8
        finally: conn.rollback()


def test_invalid_days_and_subsequent_advance(test_database):
    import psycopg
    with connect_test_database(test_database) as conn:
        try:
            reset(conn)
            for days in (0,61,-1,None):
                with pytest.raises(psycopg.Error), conn.transaction():
                    call(conn,'select public.advance_inventory_simulation(%s)',(days,))
            first=call(conn,'select public.advance_inventory_simulation(2)')
            second=call(conn,'select public.advance_inventory_simulation(2)')
            assert first['to']==second['from']=='2026-03-03' and second['to']=='2026-03-05'
        finally: conn.rollback()
