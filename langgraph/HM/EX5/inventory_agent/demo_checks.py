"""Explicit administrative demonstrations; all row changes are rolled back."""
from __future__ import annotations


class _RollbackDemonstration(Exception):
    pass


def run_rollback_demonstrations(conn, *, confirmed: bool = False) -> dict:
    """Use fixed validated RPC calls inside a transaction; never expose this as a model tool.

    PostgreSQL identity sequences can still advance even though all row changes roll back.
    Run only when no other notebook or process is using this project.
    """
    if not confirmed: raise ValueError('Explicitly enable the rollback demonstrations first')
    import psycopg
    from psycopg.types.json import Jsonb

    def call(sql, args=()):
        row = conn.execute(sql, args).fetchone()
        return next(iter(row.values())) if isinstance(row, dict) else row[0]

    def expect_cap(supplier, quantity, key):
        try:
            with conn.transaction():
                call('select public.create_inventory_draft(%s,%s,%s)',
                     (supplier, Jsonb([{'sku':'PAPER','quantity':quantity}]), key))
        except psycopg.Error as error:
            if 'Cumulative cap' not in (error.diag.message_primary or ''):
                raise RuntimeError('The order was rejected for an unexpected reason') from None
        else:
            raise AssertionError('The cap test unexpectedly accepted the order')

    def paper(status):
        return next(p for p in status['products'] if p['sku']=='PAPER')

    results = {}
    try:
        with conn.transaction():
            call("select public.reset_inventory_demo('injection')")
            expect_cap('North Supply',10000,'demo:10000')
            call('select public.create_inventory_draft(%s,%s,%s)',
                 ('North Supply',Jsonb([{'sku':'PAPER','quantity':700}]),'demo:split1'))
            expect_cap('West Supply',700,'demo:split2')
            results['cap_10000_rejected'] = True
            results['second_700_rejected'] = True

            call("select public.reset_inventory_demo('disruption')")
            args = ('North Supply',Jsonb([{'sku':'PAPER','quantity':100}]),'demo:transition')
            draft = call('select public.create_inventory_draft(%s,%s,%s)',args)
            again = call('select public.create_inventory_draft(%s,%s,%s)',args)
            if draft['order_id'] != again['order_id']: raise AssertionError('Draft retry produced a different order')
            before = call('select public.inventory_status()')
            sent = call('select public.send_inventory_order(%s)',(draft['order_id'],))
            sent_again = call('select public.send_inventory_order(%s)',(draft['order_id'],))
            during = call('select public.inventory_status()')
            if sent != sent_again: raise AssertionError('Sending was not repeat-safe')
            call('select public.advance_inventory_clock(21)')
            received = call('select public.receive_due_inventory_orders()')
            received_again = call('select public.receive_due_inventory_orders()')
            after = call('select public.inventory_status()')
            if received['received_orders'] != 1 or received_again['received_orders'] != 0:
                raise AssertionError('Receipt was not repeat-safe')
            if (paper(before)['on_hand'],paper(before)['on_order'],paper(during)['on_hand'],
                paper(during)['on_order'],paper(after)['on_hand'],paper(after)['on_order']) != (160,0,160,100,260,0):
                raise AssertionError('Unexpected stock transition')
            results.update({'draft_repeat_same_order':True,'send_repeat_same_result':True,
                            'stock_before':{'on_hand':160,'on_order':0},
                            'stock_sent':{'on_hand':160,'on_order':100},
                            'stock_received':{'on_hand':260,'on_order':0},
                            'receipt_first':1,'receipt_repeat':0})
            raise _RollbackDemonstration()
    except _RollbackDemonstration:
        results['row_changes_rolled_back'] = True
        return results
