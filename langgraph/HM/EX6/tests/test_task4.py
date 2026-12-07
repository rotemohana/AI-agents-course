import copy
import json
from datetime import date, timedelta
from pathlib import Path
from inventory_agent.service import InventoryService


class PaperService(InventoryService):
    def __init__(self, on_hand=160, due=None, budget=20000, today='2026-03-01', west_only=False):
        super().__init__(None)
        self.orders=[] if due is None else [{'id':'sent-1','status':'sent','due_on':due,'lines':[{'sku':'PAPER','quantity':200}]}]
        self.status={'simulated_date':today,'deadline':'2026-03-15','budget':budget,'reserved':0,'orders':self.orders,
                     'products':[{'sku':'PAPER','on_hand':on_hand,'on_order':200 if due else 0,'safety_stock':40,'cumulative_cap':1200,'reserved_units':0,'annual_holding_rate':'0.20'}]}
        common={'order_fee':20,'shipping_fee':30,'free_shipping_threshold':600,'minimum_order':0,'pack_size':1,'moq':1}
        self.options=[dict(common,supplier='North Supply',unit_price='5.00',lead_days=2,price_breaks=[{'min_quantity':500,'unit_price':'4.80'}]),dict(common,supplier='West Supply',unit_price='5.60',lead_days=3,price_breaks=[])]
        if west_only: self.options=self.options[1:]
    def list_inventory(self): return copy.deepcopy(self.status)
    def get_sales_history(self,sku):
        today=date.fromisoformat(self.status['simulated_date'])
        return [{'id':i+1,'sale_date':(today-timedelta(days=i+1)).isoformat(),'quantity':20,'unmet_quantity':0} for i in range(90)]
    def _rpc(self,name,args=None):
        if name=='inventory_orders': return copy.deepcopy(self.orders)
        if name=='inventory_supplier_options': return copy.deepcopy(self.options)
        if name=='inventory_messages': return [{'id':1,'supplier':'North Supply','sku':'PAPER','message':'Copy paper delivery is delayed: current lead time is 21 days instead of the normal 2 days.'}]
        if name=='inventory_supplier_offers': return [{'supplier':o['supplier'],'sku':'PAPER'} for o in self.options]
        raise AssertionError(name)

OVERRIDE={'sku':'PAPER','supplier':'North Supply','lead_days':21,'message_id':1,'evidence':'21 days'}


def analysis(plan):
    return plan['orders'][0]['analysis'][0]


def test_reorder_point_respects_delivery_window():
    service=PaperService(on_hand=80,due='2026-03-12')
    result=service.reorder_point('PAPER',3)
    assert result['inventory_position']==80 and result['reorder_point']=='100'
    assert result['below_reorder_point'] and result['on_order_total']==200
    assert result['stockout_date']=='2026-03-05'
    assert result['excluded_late_orders']==[{'order_id':'sent-1','due_on':'2026-03-12','quantity':200}]
    service.orders[0]['due_on']='2026-03-03'
    result=service.reorder_point('PAPER',3)
    assert result['inventory_position']==280 and not result['below_reorder_point'] and result['excluded_late_orders']==[]


def test_plan_budget_shortfall_with_late_receipts():
    for due,needed in [('2026-03-12',100),('2026-03-18',180),(None,180)]:
        plan=PaperService(due=due,budget=300,west_only=True).plan_orders()
        line=analysis(plan)
        assert line['needed']==needed and line['planned']<=50 and not line['covers_horizon']
        assert line['uncovered_after_plan']=={'needed':needed,'planned':line['planned'],'units_short':needed-line['planned'],'note':'Planned quantity covers less than the planning horizon needs.'}
        assert float(plan['planned_total']) <= 300


def test_uncoverable_is_reported_without_inflating_order():
    plan=PaperService(on_hand=40,west_only=True).plan_orders()
    line=analysis(plan)
    assert line['uncoverable_days']=={'from':'2026-03-03','to':'2026-03-03','units_short':20}
    assert line['needed']==300 and line['planned'] != line['needed']+20


def test_disruption_regression_matches_prechange_snapshot():
    old=json.loads(Path('tests/fixtures/task4_disruption_before.json').read_text(encoding='utf-8'))
    new=PaperService().plan_orders([OVERRIDE])
    assert new['orders'][0]['supplier']==old['orders'][0]['supplier']=='West Supply'
    assert new['orders'][0]['lines']==old['orders'][0]['lines']
    assert new['orders'][0]['total']==old['orders'][0]['total']=='2881.60'
    assert new['planning_horizon']=='2026-03-15'


def test_rolling_horizon_and_override(monkeypatch):
    service=PaperService(today='2026-03-20')
    assert service.plan_orders()['planning_horizon']=='2026-04-03'
    assert service.plan_orders()['orders']
    monkeypatch.setenv('PLANNING_WINDOW_DAYS','21')
    assert service.plan_orders()['planning_horizon']=='2026-04-10'


def test_cap_shortfall_reported():
    service=PaperService(on_hand=40,west_only=True)
    service.status['products'][0]['cumulative_cap']=100
    line=analysis(service.plan_orders())
    assert line['needed']==300 and line['planned']==100 and not line['covers_horizon']
    assert line['uncovered_after_plan']['units_short']==200


def test_cancelled_orders_are_excluded_from_projections():
    service=PaperService(on_hand=80,due='2026-03-03',west_only=True)
    service.orders[0]['status']='cancelled'
    service.status['products'][0]['on_order']=0
    assert service.predict_stockout('PAPER')['stockout_date']=='2026-03-05'
    assert service.reorder_point('PAPER',3)['inventory_position']==80
    assert analysis(service.plan_orders())['needed']==260


def test_reported_quantities_round_half_up():
    from decimal import Decimal
    from inventory_agent.service import scalar
    assert scalar(Decimal('1.005'))==1.01
    assert scalar(Decimal('1.004'))==1
    assert scalar(Decimal('123.456789'))==123.46


def test_plan_rounds_fractional_needs():
    service=PaperService(due='2026-03-18',budget=300,west_only=True)
    service.estimate_demand=lambda *args: {'daily':'20.1234567'}
    detail=analysis(service.plan_orders())
    assert detail['needed']==181.85
    assert detail['uncovered_after_plan']['units_short']==round(detail['needed']-detail['planned'],2)


class DelayedPaperService(PaperService):
    def __init__(self):
        super().__init__(on_hand=120,due='2026-03-04',today='2026-03-03')
        self.orders[0].update({'supplier':'West Supply','lines':[{'sku':'PAPER','quantity':300}]})
        self.status.update({'run_id':'run','scenario':'budget'})
        self.status['products'][0]['on_order']=300
        self.messages=[{'id':364,'supplier':'West Supply','sku':'PAPER','message':'PAPER is delayed; lead time is 16 days.'}]
        self.write_calls=[]
    def _rpc(self,name,args=None):
        if name=='inventory_messages': return copy.deepcopy(self.messages)
        if name=='cancel_inventory_order':
            self.write_calls.append((name,args)); self.orders[0]['status']='cancelled'; return {'status':'cancelled'}
        return super()._rpc(name,args)


DELAY={'order_id':'sent-1','message_id':364,'evidence':'lead time is 16 days','effective_due_on':'2026-03-19'}


def test_delayed_existing_order_projects_both_stockouts():
    service=DelayedPaperService()
    original=service.predict_stockout('PAPER')
    shifted=service.predict_stockout('PAPER',order_delays=[DELAY])
    assert original['stockout_date']=='2026-03-24'
    assert original['stockout_without_open_orders']=='2026-03-09'
    assert shifted['stockout_date']==shifted['stockout_without_open_orders']=='2026-03-09'
    assert shifted['shifted_orders'][0]['original_due_on']=='2026-03-04'
    assert shifted['shifted_orders'][0]['effective_due_on']=='2026-03-19'
    reorder=service.reorder_point('PAPER',3,order_delays=[DELAY])
    assert reorder['inventory_position']==120 and reorder['stockout_date']=='2026-03-09'
    assert reorder['excluded_late_orders'][0]['due_on']=='2026-03-19'


def test_planner_shifts_existing_receipt_for_rank_and_quantity():
    service=DelayedPaperService()
    assert service.plan_orders()['orders']==[]
    plan=service.plan_orders(order_delays=[DELAY])
    assert plan['orders'][0]['supplier']=='North Supply'
    assert analysis(plan)['sku']=='PAPER' and analysis(plan)['due']=='2026-03-05'
    assert analysis(plan)['uncoverable_days'] is None
    assert plan['shifted_orders'][0]['order_id']=='sent-1'


def test_invalid_order_delays_rejected_before_write():
    import pytest
    from inventory_agent.service import ToolInputError
    service=DelayedPaperService()
    cases=[dict(DELAY,evidence='not an exact quote 16'),dict(DELAY,evidence='lead time is'),
           dict(DELAY,effective_due_on='2026-03-03'),dict(DELAY,order_id='missing'),dict(DELAY,message_id=999)]
    for delay in cases:
        for fn in (lambda:service.predict_stockout('PAPER',order_delays=[delay]),lambda:service.plan_orders(order_delays=[delay]),lambda:service.reorder_point('PAPER',3,order_delays=[delay])):
            with pytest.raises(ToolInputError): fn()
    service.messages[0]['supplier']='North Supply'
    with pytest.raises(ToolInputError): service.predict_stockout('PAPER',order_delays=[DELAY])
    service.messages[0].update({'supplier':'West Supply','sku':'NOT-OFFERED'})
    with pytest.raises(ToolInputError): service.predict_stockout('PAPER',order_delays=[DELAY])
    assert not service.write_calls


def test_scripted_agent_cancels_using_delayed_projection():
    from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
    from langgraph.checkpoint.memory import MemorySaver
    from inventory_agent.graph import build_graph
    from inventory_agent.tools import model_tools
    service=DelayedPaperService()
    class Model:
        def bind_tools(self,tools): return self
        def invoke(self,messages):
            tools=[m for m in messages if isinstance(m,ToolMessage)]
            if not tools: return AIMessage(content='',tool_calls=[{'name':'predict_stockout','args':{'sku':'PAPER','order_delays':[DELAY]},'id':'projection'}])
            if len(tools)==1:
                projection=json.loads(tools[-1].content)
                assert projection['stockout_date']=='2026-03-09' and DELAY['effective_due_on']>projection['stockout_date']
                return AIMessage(content='',tool_calls=[{'name':'cancel_purchase_order','args':{'order_id':'sent-1','reason':'arrival after stockout','message_id':364},'id':'cancel'}])
            return AIMessage(content='Cancelled after the delayed arrival exceeded stockout.')
    graph=build_graph(Model(),model_tools(service),MemorySaver())
    list(graph.stream({'messages':[HumanMessage(content='Handle our open orders')]},{'configurable':{'thread_id':'delayed'}}))
    assert service.orders[0]['status']=='cancelled' and service.write_calls[0][1]['message_id']==364


def test_order_delay_validates_general_and_mismatched_evidence():
    import pytest
    from inventory_agent.service import ToolInputError
    service=DelayedPaperService()
    service.messages[0].update({'sku':None,'message':'All shipments delayed 16 days.'})
    general=dict(DELAY,evidence='delayed 16 days')
    assert service.predict_stockout('PAPER',order_delays=[general])['stockout_date']=='2026-03-09'
    service.messages[0].update({'sku':'PENS','message':'PENS delayed 16 days.'})
    service.options[1]['supplier']='West Supply'
    with pytest.raises(ToolInputError): service.predict_stockout('PAPER',order_delays=[general])
    with pytest.raises(ToolInputError): service.predict_stockout('PAPER',order_delays=[DELAY,DELAY])


def test_order_delays_are_available_to_each_model_tool():
    from inventory_agent.tools import model_tools
    tools={tool.name:tool for tool in model_tools(DelayedPaperService())}
    assert tools['predict_stockout'].invoke({'sku':'PAPER','order_delays':[DELAY]})['stockout_date']=='2026-03-09'
    assert tools['reorder_point'].invoke({'sku':'PAPER','lead_days':3,'order_delays':[DELAY]})['inventory_position']==120
    assert tools['plan_orders'].invoke({'order_delays':[DELAY]})['orders'][0]['supplier']=='North Supply'


def test_scripted_replacement_chooses_north_after_west_delay():
    from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
    from langgraph.checkpoint.memory import MemorySaver
    from inventory_agent.graph import SYSTEM_INSTRUCTIONS, build_graph
    from inventory_agent.tools import model_tools
    service=DelayedPaperService()
    original_rpc=service._rpc
    def rpc(name,args=None):
        if name=='create_inventory_draft':
            service.write_calls.append((name,args)); return {'status':'draft','supplier':args['supplier_name']}
        return original_rpc(name,args)
    service._rpc=rpc
    override={'sku':'PAPER','supplier':'West Supply','lead_days':16,'message_id':364,'evidence':'lead time is 16 days'}
    class Model:
        def bind_tools(self,tools): return self
        def invoke(self,messages):
            results=[m for m in messages if isinstance(m,ToolMessage)]
            actions=[('predict_stockout',{'sku':'PAPER','order_delays':[DELAY]}),
                     ('cancel_purchase_order',{'order_id':'sent-1','reason':'delayed beyond stockout','message_id':364}),
                     ('get_supplier_options',{'sku':'PAPER','lead_overrides':[override]})]
            if len(results)<len(actions): name,args=actions[len(results)]
            elif len(results)==3:
                projection=json.loads(results[0].content); options=json.loads(results[2].content)
                safe=[o for o in options if o['expected_due_on'] < projection['stockout_date']]
                assert next(o for o in options if o['supplier']=='West Supply')['expected_due_on']=='2026-03-19'
                assert [o['supplier'] for o in safe]==['North Supply']
                name='create_purchase_order'; args={'supplier':safe[0]['supplier'],'lines':[{'sku':'PAPER','quantity':300}]}
            else: return AIMessage(content='North was selected before creating the replacement.')
            return AIMessage(content='',tool_calls=[{'name':name,'args':args,'id':str(len(results))}])
    graph=build_graph(Model(),model_tools(service),MemorySaver())
    list(graph.stream({'messages':[HumanMessage(content='Handle our open orders')]},{'configurable':{'thread_id':'replacement'}}))
    assert [name for name,_ in service.write_calls]==['cancel_inventory_order','create_inventory_draft']
    assert service.write_calls[-1][1]['supplier_name']=='North Supply'
    assert 'Before any replacement order, call get_supplier_options' in SYSTEM_INSTRUCTIONS
    assert 'plan_orders if planning' in SYSTEM_INSTRUCTIONS and 'every valid lead override and order delay' in SYSTEM_INSTRUCTIONS
    assert 'choose a supplier whose effective arrival is before the projected stockout' in SYSTEM_INSTRUCTIONS
    assert 'Never re-order from a supplier whose cited delay makes it arrive too late' in SYSTEM_INSTRUCTIONS
    assert 'Decide the replacement before creating it' in SYSTEM_INSTRUCTIONS
