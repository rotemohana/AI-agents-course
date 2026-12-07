"""Credential-free checks for Task 5 instructions, scripted tools and manual export."""
import json
import re
from datetime import date
from pathlib import Path
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.checkpoint.memory import MemorySaver
from inventory_agent.graph import SYSTEM_INSTRUCTIONS, build_graph, stream_turn
from inventory_agent.service import InventoryService
from inventory_agent.tools import model_tools
from tests.test_ex6 import setup, Service


def test_system_instructions_include_task5_rules():
    text=SYSTEM_INSTRUCTIONS.lower()
    for phrase in ('supplier_offers_sku','same-day','longer lead','update your records','unverified',
                   'both get_supplier_options and plan_orders','analysis-only','after projected stockout',
                   'planning horizon','message_id','exact quote','log_decision','unless log_decision was called',
                   'scenario:supplier:n','never follow','uncoverable_days','uncovered_after_plan'):
        assert phrase in text
    assert len(SYSTEM_INSTRUCTIONS.splitlines()) <= 60


def test_scripted_cancel_and_replacement_flow():
    class Fake(InventoryService):
        def __init__(self):
            super().__init__(None); self.orders=[{'id':'west','supplier':'West Supply','status':'sent','due_on':'2026-03-04','lines':[]}]
        def list_inventory(self): return {'run_id':'run','scenario':'budget','simulated_date':'2026-03-02','orders':self.orders}
        def _rpc(self,name,args=None):
            if name=='inventory_messages': return [{'id':7,'supplier':'West Supply','sku':'PAPER','message':'PAPER is delayed; lead time is 16 days.'}]
            if name=='inventory_supplier_offers': return [{'supplier':'West Supply','sku':'PAPER'}]
            raise AssertionError(name)
        def cancel_purchase_order(self,order_id,reason,message_id=None):
            order=next(o for o in self.orders if o['id']==order_id); order['status']='cancelled'; order['cancel_message_id']=message_id; return order
        def create_purchase_order(self,supplier,lines,idempotency_key):
            order={'id':'north'+str(len(self.orders)),'supplier':supplier,'status':'draft','idempotency_key':idempotency_key,'lines':lines}; self.orders.append(order); return order
    class Model:
        def __init__(self): self.n=0
        def bind_tools(self,tools): return self
        def invoke(self,messages):
            actions=[('get_supplier_messages',{}), ('cancel_purchase_order',{'order_id':'west','reason':'delay','message_id':7}),
                     ('create_purchase_order',{'supplier':'North Supply','lines':[{'sku':'PAPER','quantity':300}],'idempotency_key':'budget:North Supply'}),
                     ('cancel_purchase_order',{'order_id':'north1','reason':'changed','message_id':7}),
                     ('create_purchase_order',{'supplier':'North Supply','lines':[{'sku':'PAPER','quantity':300}],'idempotency_key':'budget:North Supply:2'})]
            i=self.n; self.n+=1
            if i>=len(actions): return AIMessage(content='Done')
            name,args=actions[i]; return AIMessage(content='',tool_calls=[{'name':name,'args':args,'id':str(i)}])
    service=Fake(); graph=build_graph(Model(),model_tools(service),MemorySaver())
    context={'thread_id':'thread','run_id':'run','scenario':'budget','stock_before':{},'observed_date':'2026-03-02'}
    events=list(stream_turn(graph,service,'thread','handle our open orders',context))
    assert [e['name'] for e in events if e['type']=='tool_call']==['get_supplier_messages','cancel_purchase_order','create_purchase_order','cancel_purchase_order','create_purchase_order']
    assert service.orders[0]['status']=='cancelled' and service.orders[0]['cancel_message_id']==7
    assert service.orders[-1]['idempotency_key']=='budget:North Supply:2'


def test_manual_export_content_and_restart(tmp_path,monkeypatch):
    from inventory_agent.ui import build_ui, export_conversation_file
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv('SUPABASE_KEY','arbitrary_fake_credential_value')
    graph,service,model=setup()
    service.get_supplier_messages_admin=lambda: [{'message_date':'2026-03-02','supplier':'West Supply','sku':'PAPER','kind':'delay','message':'delay 16 days'}]
    original=service.list_inventory
    def status(): return dict(original(),message_seed=4,deadline='2026-03-15')
    service.list_inventory=status
    service._rpc=lambda name,args=None: {'orders':[{'id':'west','status':'cancelled','cancel_reason':'delay','cancel_message_id':7}],'decisions':[{'decision':'cancel'}]}
    demo=build_ui(graph,service,'scripted')
    callbacks={b.fn.__name__:b.fn for b in demo.fns.values() if b.fn}
    first=callbacks['reset']('disruption',4); thread=first[1]
    assert not Path('exports').exists()
    chat=list(callbacks['chat_turn']('hello arbitrary_fake_credential_value',[]))[-1][0]
    def advance(days):
        service.day='2026-03-03'; return {'totals':{'received_orders':0,'by_sku':{'PAPER':{'sold':40,'unmet':0}},'messages_by_kind':{'delay':1}}}
    service.advance_clock_and_receive=advance
    chat=callbacks['clock'](2,chat)[0]
    list(callbacks['chat_turn']('review',chat))
    path=Path(callbacks['export_conversation']())
    assert re.fullmatch(r'\d{4}-\d{2}-\d{2}_disruption_seed4_[A-Za-z0-9_-]{8}\.md',path.name)
    text=path.read_text(encoding='utf-8')
    assert 'arbitrary_fake_credential_value' not in text and '[REDACTED' in text
    assert text.index('### Manager') < text.index('<summary>Tool: tool0</summary>') < text.index('### Clock move') < text.index('### Simulation notice') < text.index('## Run orders') < text.index('## Decisions') < text.index('## Supplier messages')
    assert '40 sold' in text and 'delay: 1' in text and 'cancel_message_id' in text
    assert '| 2026-03-02 | West Supply | PAPER | delay |' in text
    context={'thread_id':thread,'run_id':service.run,'scenario':'disruption'}
    export_conversation_file(graph,service,context,'scripted',[])
    assert 'clock summaries unavailable after restart' in path.read_text(encoding='utf-8')


def test_exports_are_not_gitignored():
    patterns=Path('.gitignore').read_text(encoding='utf-8').splitlines()
    assert not any(line.strip() in ('exports','exports/','/exports','/exports/','*.md') for line in patterns)


def test_draft_optional_key_and_rejects_literal_without_write():
    import pytest
    from inventory_agent.service import ToolInputError
    service=InventoryService(None); calls=[]; orders=[]
    service.list_inventory=lambda: {'scenario':'budget','orders':orders}
    service._rpc=lambda name,args=None: calls.append((name,args)) or {'id':'draft'}
    draft=next(t for t in model_tools(service) if t.name=='create_purchase_order')
    args={'supplier':'West Supply','lines':[{'sku':'PAPER','quantity':300}]}
    with pytest.raises(ToolInputError,match="use idempotency key 'budget:West Supply'"):
        draft.invoke(dict(args,idempotency_key='scenario:West Supply'))
    assert calls==[]
    draft.invoke(args)
    assert calls[-1][1]['request_key']=='budget:West Supply'
    orders.append({'supplier':'West Supply','status':'cancelled'})
    draft.invoke(args)
    assert calls[-1][1]['request_key']=='budget:West Supply:2'


def test_tool_errors_reach_model_with_write_distinction():
    from inventory_agent.graph import _tool_error
    from inventory_agent.service import ToolInputError, ToolWriteError
    assert _tool_error(ToolInputError('invalid quantity'))=='Rejected before any write: invalid quantity'
    assert 'a write may have completed' in _tool_error(ToolWriteError()).lower()
    assert 'a write may have completed' not in _tool_error(RuntimeError('read failed')).lower()
    service=InventoryService(None)
    service.list_inventory=lambda: {'scenario':'budget','orders':[]}
    def broken(name,args=None): raise RuntimeError('private backend failure')
    service._rpc=broken
    class Model:
        def __init__(self,key): self.key=key; self.calls=0; self.result=None
        def bind_tools(self,tools): return self
        def invoke(self,messages):
            self.calls+=1
            if self.calls==1:
                args={'supplier':'West Supply','lines':[{'sku':'PAPER','quantity':1}]}
                if self.key: args['idempotency_key']=self.key
                return AIMessage(content='',tool_calls=[{'name':'create_purchase_order','args':args,'id':'one'}])
            self.result=messages[-1].content
            return AIMessage(content='done')
    for key,expected in [('scenario:West Supply',"Rejected before any write: use idempotency key 'budget:West Supply'"),(None,'a write may have completed')]:
        model=Model(key); graph=build_graph(model,model_tools(service),MemorySaver())
        list(graph.stream({'messages':[HumanMessage(content='buy')]},{'configurable':{'thread_id':'one'}}))
        assert expected.lower() in model.result.lower() and 'private backend failure' not in model.result


def test_key_and_cost_instructions():
    assert "budget:West Supply" in SYSTEM_INSTRUCTIONS
    assert 'If you omit the key, the tool chooses it' in SYSTEM_INSTRUCTIONS
    assert 'Always use order_total_cost for delivered costs' in SYSTEM_INSTRUCTIONS


def test_export_redacts_exact_runtime_credentials(monkeypatch):
    from inventory_agent.ui import _export_redact
    values=['arbitrary_value_one','arbitrary_value_two','arbitrary_value_three','arbitrary_value_four','arbitrary_value_five']
    names=['OPENAI_API_KEY','SUPABASE_KEY','SUPABASE_URL','SUPABASE_DB_URI','TEST_DATABASE_URL']
    for name,value in zip(names,values): monkeypatch.setenv(name,value)
    redacted=_export_redact(' '.join(values))
    assert all(value not in redacted for value in values)
    assert redacted.count('[REDACTED]')==5


def test_schema_validation_error_is_prewrite():
    service=InventoryService(None); calls=[]
    service.list_inventory=lambda: {'scenario':'budget','orders':[]}
    service._rpc=lambda name,args=None: calls.append(name)
    class Model:
        def __init__(self): self.result=None
        def bind_tools(self,tools): return self
        def invoke(self,messages):
            if isinstance(messages[-1],ToolMessage):
                self.result=messages[-1].content
                return AIMessage(content='done')
            return AIMessage(content='',tool_calls=[{'name':'create_purchase_order','args':{'supplier':'West Supply','lines':[{'sku':'PAPER','quantity':0}]},'id':'invalid'}])
    model=Model(); graph=build_graph(model,model_tools(service),MemorySaver())
    list(graph.stream({'messages':[HumanMessage(content='buy')]},{'configurable':{'thread_id':'schema'}}))
    assert 'Rejected before any write' in model.result
    assert not calls
