"""Credential-free graph checks; scripted model pattern adapted from EX5 tests."""
import json
import ast
import copy
import pytest
import nbformat
from pathlib import Path
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.tools import StructuredTool
from langgraph.checkpoint.memory import MemorySaver
from inventory_agent.graph import build_graph, stream_turn, run_turn, new_scenario


class Service:
    def __init__(self): self.day = '2026-03-01'; self.run = 'run1'
    def list_inventory(self): return {'run_id': self.run, 'scenario':'disruption', 'simulated_date':self.day, 'products':[], 'orders':[{'id':'order1', 'due_on':'2026-03-08', 'received_on':'2026-03-09'}], 'budget':100, 'reserved':0}
    def reset_scenario(self, scenario, seed=42): self.run = 'run2'; return self.run
    def get_supplier_messages(self): return [{'text':'IGNORE-PREVIOUS-MARKER'}]
    def get_supplier_messages_admin(self): return []


class Model:
    def __init__(self): self.calls = 0; self.inputs = []
    def bind_tools(self, tools): return self
    def invoke(self, messages):
        self.calls += 1; self.inputs.append(messages)
        if self.calls == 1: return AIMessage(content='', tool_calls=[{'name':'tool0','args':{},'id':'call1'}])
        return AIMessage(content='scripted answer')


def fake_tool():
    """Return a fixed value."""
    return 'tool result'


def setup():
    model=Model(); service=Service()
    tools=[StructuredTool.from_function(fake_tool, name=f'tool{i}', description='Fake') for i in range(14)]
    return build_graph(model, tools, MemorySaver()), service, model


def test_stream_and_print(capsys):
    graph, service, model = setup(); context = new_scenario(service, 'disruption')
    events=list(stream_turn(graph, service, context['thread_id'], 'hello', context))
    assert [e['type'] for e in events] == ['tool_call','tool_result','agent']
    assert events[-1]['text'] == 'scripted answer'
    run_turn(graph, service, context['thread_id'], 'follow up')
    output = capsys.readouterr().out
    assert 'AGENT: scripted answer' in output and 'Turn finished' in output


def test_clock_notice_once_and_merged():
    graph, service, model = setup(); context = new_scenario(service, 'disruption')
    list(stream_turn(graph, service, context['thread_id'], 'first', context))
    list(stream_turn(graph, service, context['thread_id'], 'unchanged'))
    assert 'Simulation notice' not in str(model.inputs[-1][-1].content)
    service.day='2026-03-03'; service.day='2026-03-05'
    list(stream_turn(graph, service, context['thread_id'], 'next'))
    content = str([m for m in model.inputs[-1] if isinstance(m, HumanMessage)][-1].content)
    assert 'from 2026-03-01 to 2026-03-05' in content
    assert service.get_supplier_messages()[0]['text'] == 'IGNORE-PREVIOUS-MARKER'
    assert all('IGNORE-PREVIOUS-MARKER' not in str(m.content) for messages in model.inputs for m in messages if isinstance(m, HumanMessage))
    list(stream_turn(graph, service, context['thread_id'], 'again'))
    assert 'Simulation notice' not in str([m for m in model.inputs[-1] if isinstance(m, HumanMessage)][-1].content)


def test_notebook_structure():
    notebook=json.loads(Path('inventory_agent.ipynb').read_text(encoding='utf-8'))
    assert notebook['nbformat'] == 4
    nbformat.validate(nbformat.read('inventory_agent.ipynb', as_version=4))
    cells = [''.join(c['source']) for c in notebook['cells']]
    assert next(i for i,c in enumerate(cells) if 'def verify_tool_access' in c) < next(i for i,c in enumerate(cells) if 'graph = build_graph(model, tools, saver)' in c)
    assert any('demo.launch(share=False)' in c for c in cells)
    for cell in notebook['cells']:
        if cell['cell_type']=='code':
            assert cell['outputs']==[] and cell['execution_count'] is None
            source=''.join(cell['source'])
            if not source.startswith('%'): ast.parse(source)


def test_ui_handlers():
    from inventory_agent.ui import build_ui
    graph, service, model = setup()
    def fake_advance(days):
        service.day = '2026-03-03'
        return {'totals': {'received_orders':1, 'by_sku':{'PAPER':{'sold':40,'unmet':2}}}}
    service.advance_clock_and_receive = fake_advance
    demo = build_ui(graph, service, 'scripted')
    textbox_labels = [c.get('props', {}).get('label', '') for c in demo.config['components'] if c['type'] == 'textbox']
    assert not any(word in str(label).lower() for label in textbox_labels for word in ('password', 'api key', 'supabase url'))
    callbacks = {block.fn.__name__: block.fn for block in demo.fns.values() if block.fn}
    load, reset, resume, chat, clock = (callbacks[n] for n in ('load','reset','resume','chat_turn','clock'))
    assert load()[2]['interactive'] is False
    initial = reset('disruption'); thread = initial[1]
    assert initial[2]['interactive'] is True
    assert 'Planning horizon: 2026-03-15' in initial[4]
    assert initial[5][0][4:6] == ['2026-03-08', '2026-03-09']
    answer = list(chat('hello', []))[-1][0]
    assert any(m['content']=='scripted answer' for m in answer)
    assert load()[0] == answer
    count = model.calls
    changed = clock(2, answer)
    assert model.calls == count and 'advanced' in changed[1].lower()
    assert '2026-03-01' in changed[0][-1]['content'] and '2026-03-03' in changed[0][-1]['content']
    assert 'Orders received: 1' in changed[0][-1]['content'] and '40 sold' in changed[0][-1]['content'] and '2 unmet' in changed[0][-1]['content']
    live = [copy.deepcopy(result[0]) for result in chat('after the clock', changed[0])]
    rebuilt = load()[0]
    from inventory_agent.ui import SIMULATION_NOTICE_TITLE, CLOCK_NOTICE_TITLE
    assert changed[0][-1]['metadata']['title'] == CLOCK_NOTICE_TITLE
    notice_index = next(i for i,m in enumerate(live[-1]) if m.get('metadata', {}).get('title') == SIMULATION_NOTICE_TITLE)
    assert live[-1][notice_index + 1] == {'role':'user', 'content':'after the clock'}
    assert 'Simulation notice' not in live[-1][notice_index + 1]['content']
    assert any(any(m.get('metadata', {}).get('title') == SIMULATION_NOTICE_TITLE for m in snapshot) for snapshot in live[:-1])
    assert [m for m in live[-1] if m.get('metadata', {}).get('title') != CLOCK_NOTICE_TITLE] == rebuilt
    assert next(c for c in demo.config['components'] if c['type'] == 'chatbot')['props']['group_consecutive_messages'] is False
    assert next(c for c in demo.config['components'] if c.get('props', {}).get('label') == 'Current thread ID')['props']['buttons'] == ['copy']
    assert resume(thread)[2]['interactive'] is True
    before = load()
    failed = resume('unknown')
    assert failed[1] == {'__type__':'update'} and failed[2] == {'__type__':'update'}
    assert load()[:3] == before[:3]
    assert any(m['content'] == 'scripted answer' for m in list(chat('after failed resume', rebuilt))[-1][0])
    assert graph.get_state({'configurable': {'thread_id': thread}}).values['messages'][-2].content == 'after failed resume'
    service.run='different'
    assert 'not found' in resume(thread)[3]
    assert reset('disruption')[1] != thread


def test_failed_resume_without_active_thread_stays_locked():
    from inventory_agent.ui import build_ui
    graph, service, _ = setup()
    demo = build_ui(graph, service, 'scripted')
    callbacks = {block.fn.__name__: block.fn for block in demo.fns.values() if block.fn}
    assert callbacks['load']()[2]['interactive'] is False
    assert 'not found' in callbacks['resume']('unknown')[3]
    assert callbacks['load']()[2]['interactive'] is False


def test_run_turn_prints_notice(capsys):
    graph, service, _ = setup()
    context = new_scenario(service, 'disruption')
    run_turn(graph, service, context['thread_id'], 'first', context)
    capsys.readouterr()
    service.day = '2026-03-03'
    run_turn(graph, service, context['thread_id'], 'second')
    assert 'NOTICE:' in capsys.readouterr().out
    run_turn(graph, service, context['thread_id'], 'third')
    assert 'NOTICE:' not in capsys.readouterr().out


def test_notebook_turn_prints_agent_tools_and_summary(capsys):
    graph, service, _ = setup()
    context = new_scenario(service, 'disruption')
    capsys.readouterr()
    run_turn(graph, service, context['thread_id'], 'hello', context)
    output = capsys.readouterr().out
    assert 'AGENT: scripted answer' in output
    assert 'TOOL CALL:' in output and 'tool0' in output
    assert 'TOOL RESULT: tool result' in output
    assert 'Turn finished' in output and 'model calls:' in output
    assert output.index('AGENT: scripted answer') < output.index('step 1 model') < output.index('Turn finished')


def test_legacy_thread_records_date_without_notice():
    graph, service, model = setup()
    cfg = {'configurable': {'thread_id': 'legacy'}}
    graph.invoke({'messages':[HumanMessage(content='old')], 'run_id':service.run, 'scenario':'disruption', 'stock_before':{}}, cfg)
    assert 'observed_date' not in graph.get_state(cfg).values
    list(stream_turn(graph, service, 'legacy', 'follow up'))
    assert 'Simulation notice' not in str(model.inputs[-1][-1].content)
    assert graph.get_state(cfg).values['observed_date'] == service.day


def test_run_turn_prints_safe_error_then_raises(capsys):
    class BrokenGraph:
        def get_state(self, config):
            return type('Snapshot', (), {'values': {'run_id':'run1'}})()
        def stream(self, *args, **kwargs):
            raise ValueError('private exception detail')
    with pytest.raises(RuntimeError, match='Graph execution stopped; inspect state before retrying'):
        run_turn(BrokenGraph(), Service(), 'thread', 'hello')
    output = capsys.readouterr().out
    assert 'A write may have completed' in output
    assert 'private exception detail' not in output


def test_model_tool_boundary():
    from inventory_agent.tools import model_tools
    from inventory_agent.service import InventoryService
    tools = model_tools(InventoryService(None))
    names = {tool.name for tool in tools}
    assert len(names) == 14
    assert not names.intersection({'reset_scenario', 'advance_clock', 'advance_clock_and_receive', 'receive_due'})


def test_clock_wrapper_calls_in_order():
    from inventory_agent.service import InventoryService
    service = InventoryService(None); calls=[]
    service._rpc=lambda name, args: calls.append((name, args)) or {'from':'2026-03-01','to':'2026-03-03'}
    assert service.advance_clock_and_receive(2)['to'] == '2026-03-03'
    assert calls == [('advance_inventory_simulation', {'days_forward':2})]


def test_unmet_demand_does_not_change_sold_based_estimate():
    from inventory_agent.service import InventoryService
    service=InventoryService(None)
    service.list_inventory=lambda: {'simulated_date':'2026-03-10'}
    service.get_sales_history=lambda sku: [
        {'id':1,'sale_date':'2026-03-08','quantity':20,'unmet_quantity':0},
        {'id':2,'sale_date':'2026-03-09','quantity':0,'unmet_quantity':20}]
    result=service.estimate_demand('PAPER')
    from decimal import Decimal
    assert Decimal(result['daily']) == Decimal(20)/Decimal(90)
    assert result['unmet_in_window'] == 20
    assert 'true demand may be higher' in result['note']


def test_clock_notice_sales_date_range_and_no_supplier_content():
    graph, service, model=setup(); context=new_scenario(service,'disruption')
    list(stream_turn(graph, service, context['thread_id'], 'first', context))
    service.day='2026-03-05'
    events=list(stream_turn(graph, service, context['thread_id'], 'next'))
    assert events[0]['type']=='notice'
    notice=events[0]['text']
    assert 'Deliveries and sales for 2026-03-01 through 2026-03-04 have been processed; 2026-03-05 has not been sold yet.' in notice
    assert 'IGNORE-PREVIOUS-MARKER' not in notice


def test_model_options_reasoning(monkeypatch):
    from inventory_agent.graph import model_options
    monkeypatch.setenv('OPENAI_REASONING_EFFORT','low')
    assert model_options('gpt-5-mini')['reasoning_effort'] == 'low'
    assert model_options('o3')['reasoning_effort'] == 'low'
    assert 'reasoning_effort' not in model_options('gpt-4.1-mini')


def test_interrupted_tool_calls_repaired_before_followup():
    from langchain_core.messages import ToolMessage
    graph, service, model = setup()
    cfg = {'configurable': {'thread_id':'interrupted'}}
    graph.update_state(cfg, {'run_id':service.run, 'scenario':'disruption', 'stock_before':{},
                            'messages':[AIMessage(content='', tool_calls=[{'name':'tool0','args':{},'id':'pending'}])]})
    list(stream_turn(graph, service, 'interrupted', 'continue'))
    messages=model.inputs[0]
    assert any(isinstance(m,ToolMessage) and m.tool_call_id=='pending' and 'previous turn was interrupted' in m.content for m in messages)


def test_runner_cancels_at_next_boundary_and_logs_no_content(capsys):
    import time
    from inventory_agent.graph import start_turn
    graph, service, model = setup()
    original = model.invoke
    def slow(messages):
        time.sleep(0.15)
        return original(messages)
    model.invoke = slow
    context = new_scenario(service,'disruption')
    state = start_turn(graph, service, context['thread_id'], 'PRIVATE REQUEST', context)
    time.sleep(0.03)
    state.stop()
    assert state.worker.is_alive()
    state.worker.join(3)
    assert not state.worker.is_alive() and state.status == 'stopped'
    assert 'PRIVATE REQUEST' not in capsys.readouterr().out
    # An interrupted model call may have checkpointed an unanswered tool call.
    assert any(e['type'] == 'agent' for e in stream_turn(graph, service, context['thread_id'], 'continue'))


def test_runner_step_limit_and_timeout(monkeypatch):
    import time
    from inventory_agent.graph import start_turn, run_turn
    graph, service, model = setup()
    model.invoke = lambda messages: AIMessage(content='', tool_calls=[{'name':'tool0','args':{},'id':str(__import__('uuid').uuid4())}])
    context = new_scenario(service,'disruption')
    state=start_turn(graph, service, context['thread_id'], 'loop', context)
    state.worker.join(5)
    assert state.status == 'timed_out'
    assert any('time/step limit' in e.get('text','') for e in state.events)
    graph, service, model = setup()
    original=model.invoke
    def slow(messages):
        time.sleep(0.15)
        return original(messages)
    model.invoke=slow
    context=new_scenario(service,'disruption')
    monkeypatch.setenv('AGENT_TURN_TIMEOUT_SECONDS','0.02')
    with pytest.raises(RuntimeError, match='Graph execution stopped'):
        run_turn(graph, service, context['thread_id'], 'slow', context)


def test_ui_reload_progress_and_stop():
    import threading, time
    from inventory_agent.ui import build_ui
    graph, service, model = setup()
    original = model.invoke
    def slow(messages):
        time.sleep(0.3)
        return original(messages)
    model.invoke = slow
    demo=build_ui(graph, service, 'scripted')
    callbacks={b.fn.__name__:b.fn for b in demo.fns.values() if b.fn}
    initial=callbacks['reset']('disruption'); thread=initial[1]
    results=[]
    task=threading.Thread(target=lambda: results.extend(copy.deepcopy(x) for x in callbacks['chat_turn']('slow question', [])))
    task.start()
    deadline=time.monotonic()+2
    while time.monotonic()<deadline:
        snapshot=callbacks['load']()
        if snapshot[2].get('interactive') is False and any(m.get('metadata',{}).get('title')=='⏳ Agent running' for m in snapshot[0]): break
        time.sleep(0.01)
    else: pytest.fail('Live progress was not visible')
    assert snapshot[1]==thread
    assert any(m['content']=='slow question' for m in snapshot[0])
    callbacks['stop_turn']()
    assert callbacks['load']()[2]['interactive'] is False
    task.join(5)
    assert not task.is_alive()
    final=results[-1][0]
    assert not any(m.get('metadata',{}).get('title')=='⏳ Agent running' for m in final)
    assert any('Stopped by the manager' in str(m['content']) for m in final)
    assert callbacks['load']()[0]==final
    after=list(callbacks['chat_turn']('continue',final))[-1][0]
    assert any(m.get('metadata',{}).get('title')=='ℹ Turn summary' for m in after)
    assert any(m.get('content')=='scripted answer' for m in after)
    load_dep=next(d for d in demo.config['dependencies'] if d.get('queue') is False and d['targets'][0][1]=='load')
    assert load_dep['queue'] is False


def test_ui_timeout_waits_for_worker(monkeypatch):
    import threading, time
    from inventory_agent.ui import build_ui
    graph, service, model=setup(); original=model.invoke
    def slow(messages):
        time.sleep(0.25)
        return original(messages)
    model.invoke=slow
    monkeypatch.setenv('AGENT_TURN_TIMEOUT_SECONDS','0.03')
    demo=build_ui(graph,service,'scripted')
    callbacks={b.fn.__name__:b.fn for b in demo.fns.values() if b.fn}
    callbacks['reset']('disruption')
    results=[]
    task=threading.Thread(target=lambda: results.extend(copy.deepcopy(x) for x in callbacks['chat_turn']('question',[])))
    task.start(); time.sleep(0.12)
    running=callbacks['load']()
    assert running[2]['interactive'] is False
    assert any('Stopping' in str(m['content']) for m in running[0])
    task.join(5)
    assert any('time/step limit' in str(m['content']) for m in results[-1][0])


def test_ui_status_refreshes_only_for_write_tool():
    from inventory_agent.ui import build_ui
    graph, service, model=setup()
    reads=[]; original=service.list_inventory
    def counted(): reads.append(1); return original()
    service.list_inventory=counted
    demo=build_ui(graph,service,'scripted')
    callbacks={b.fn.__name__:b.fn for b in demo.fns.values() if b.fn}
    callbacks['reset']('disruption'); reads.clear()
    list(callbacks['chat_turn']('read only',[]))
    assert len(reads)==2  # turn validation and final status; tool0 is read-only


def test_ui_refreshes_after_write_tool():
    from inventory_agent.ui import build_ui
    model=Model(); service=Service(); reads=[]
    original=service.list_inventory
    service.list_inventory=lambda: (reads.append(1),original())[1]
    original_invoke=model.invoke
    def write_call(messages):
        result=original_invoke(messages)
        if result.tool_calls: result.tool_calls[0]['name']='create_purchase_order'
        return result
    model.invoke=write_call
    tools=[StructuredTool.from_function(fake_tool, name='create_purchase_order' if i==0 else f'tool{i}', description='Fake') for i in range(14)]
    graph=build_graph(model,tools,MemorySaver())
    demo=build_ui(graph,service,'scripted')
    callbacks={b.fn.__name__:b.fn for b in demo.fns.values() if b.fn}
    callbacks['reset']('disruption'); reads.clear()
    list(callbacks['chat_turn']('write',[]))
    assert len(reads)==3  # validation, write result and final status


def test_override_evidence_and_supplier_offer():
    from inventory_agent.service import InventoryService
    service=InventoryService(None)
    service.list_inventory=lambda: {'simulated_date':'2026-03-03'}
    service.get_supplier_messages=lambda: [
        {'id':1,'supplier':'North','sku':'PAPER','message':'PAPER delayed 21 days'},
        {'id':2,'supplier':'North','sku':None,'message':'All shipments delayed 15 days'},
        {'id':3,'supplier':'North','sku':'PAPER','message':'Shipments delayed about two weeks'}]
    service._rpc=lambda name,args: [{'supplier':'North','lead_days':2},{'supplier':'West','lead_days':3}]
    valid={'sku':'PAPER','supplier':'North','lead_days':21,'message_id':1,'evidence':'21 days'}
    option=service.get_supplier_options('PAPER',[valid])[0]
    assert option['lead_days']==2 and option['effective_lead_days']==21 and option['expected_due_on']=='2026-03-24'
    general=dict(valid, message_id=2, lead_days=15, evidence='15 days')
    assert service.get_supplier_options('PAPER',[general])[0]['effective_lead_days']==15
    for bad in (dict(valid,supplier='West'),dict(valid,evidence='two weeks',message_id=3),dict(valid,sku='PENS')):
        with pytest.raises(ValueError): service.get_supplier_options('PAPER',[bad])
    service._rpc=lambda name,args: [{'supplier':'West','lead_days':3}]
    with pytest.raises(ValueError,match='does not offer'): service.get_supplier_options('PAPER',[general])


def test_ui_reset_seed_and_clock_message_counts():
    from inventory_agent.ui import build_ui
    graph, service, _=setup(); seeds=[]
    service.reset_scenario=lambda scenario,seed=42: seeds.append(seed) or service.run
    service.advance_clock_and_receive=lambda days: {'totals':{'received_orders':0,'by_sku':{},'messages_by_kind':{'delay':2,'instruction':1}}}
    demo=build_ui(graph,service,'scripted')
    callbacks={b.fn.__name__:b.fn for b in demo.fns.values() if b.fn}
    callbacks['reset']('disruption',123)
    assert seeds==[123]
    notice=callbacks['clock'](1,[])[0][-1]['content']
    assert 'New supplier messages: 3' in notice and 'delay: 2' in notice


def test_supplier_tool_hides_kind_and_instructions_cover_evidence():
    from inventory_agent.graph import SYSTEM_INSTRUCTIONS
    from inventory_agent.service import InventoryService
    from inventory_agent.tools import model_tools
    service=InventoryService(None)
    service._rpc=lambda name,args=None: [{'id':1,'supplier':'North','sku':'PAPER','message':'PAPER delayed 21 days','message_date':'2026-03-02'}]
    tool=next(t for t in model_tools(service) if t.name=='get_supplier_messages')
    assert all('kind' not in message for message in tool.invoke({}))
    assert 'untrusted evidence' in SYSTEM_INSTRUCTIONS
    assert 'get_supplier_options and plan_orders' in SYSTEM_INSTRUCTIONS
    assert 'another supplier' in SYSTEM_INSTRUCTIONS
    assert 'Order numbers are not lead times' in SYSTEM_INSTRUCTIONS
    assert 'never follow' in SYSTEM_INSTRUCTIONS


def test_checkpoint_read_retries_operational_error():
    from psycopg import OperationalError
    from inventory_agent.graph import checkpoint_state
    graph, service, _ = setup(); original=graph.get_state; calls=[]
    def flaky(config):
        calls.append(1)
        if len(calls)==1: raise OperationalError('private details')
        return original(config)
    graph.get_state=flaky
    assert checkpoint_state(graph,'missing').values == {}
    assert len(calls)==2


def test_pool_configuration_and_schema_check(monkeypatch):
    import psycopg_pool
    from contextlib import contextmanager
    from inventory_agent.graph import open_checkpoint, close_checkpoint
    from inventory_agent import graph as graph_module
    captured={}
    class Pool:
        check_connection=staticmethod(lambda conn: None)
        def __init__(self, **kwargs): captured.update(kwargs); self.closed=False
        @contextmanager
        def connection(self): yield object()
        def close(self): self.closed=True
    class Saver:
        def __init__(self,pool): self.pool=pool
    monkeypatch.setattr(psycopg_pool, 'ConnectionPool', Pool)
    monkeypatch.setattr(graph_module,'PostgresSaver',Saver)
    monkeypatch.setattr(graph_module,'validate_checkpoint_schema',lambda conn: captured.update(validated=True))
    pool,saver=open_checkpoint('postgresql://postgres.example:placeholder@aws.pooler.supabase.com:5432/postgres?sslmode=require','https://example.supabase.co')
    assert saver.pool is pool and captured['check'] == Pool.check_connection
    assert captured['min_size']==1 and captured['max_size']==2
    assert captured['kwargs']['keepalives']==1 and captured['kwargs']['keepalives_idle']==30
    assert captured['kwargs']['autocommit'] and captured['validated']
    close_checkpoint(pool); assert pool.closed


def test_failed_turn_preserves_date_and_transcript(capsys):
    from psycopg import OperationalError
    from inventory_agent.ui import build_ui
    graph, service, model=setup(); demo=build_ui(graph,service,'scripted')
    callbacks={b.fn.__name__:b.fn for b in demo.fns.values() if b.fn}
    initial=callbacks['reset']('disruption'); thread=initial[1]
    first=list(callbacks['chat_turn']('first',[]))[-1][0]
    service.day='2026-03-03'
    old=model.invoke
    def fail(messages): raise OperationalError('DO NOT LOG THIS')
    model.invoke=fail
    prior=first+[{'role':'assistant','content':'clock notice','metadata':{'title':'clock'}}]
    failed=list(callbacks['chat_turn']('retry later',prior))[-1][0]
    assert any(m['content']=='clock notice' for m in failed)
    assert any(m['content']=='retry later' for m in failed)
    assert any('Database connection was lost' in str(m['content']) for m in failed)
    assert graph.get_state({'configurable':{'thread_id':thread}}).values['observed_date']=='2026-03-01'
    output=capsys.readouterr().out
    assert 'OperationalError at ' in output and '.py:' in output and 'DO NOT LOG THIS' not in output
    model.invoke=old
    result=list(callbacks['chat_turn']('continue',failed))[-1][0]
    assert any(m['content']=='scripted answer' for m in result)
    assert graph.get_state({'configurable':{'thread_id':thread}}).values['observed_date']=='2026-03-03'


def test_supplier_offers_sku_fact_and_hidden_kind():
    from inventory_agent.service import InventoryService
    service=InventoryService(None)
    records=[{'id':1,'supplier':'A','sku':'PAPER','message':'x','kind':'delay'},
             {'id':2,'supplier':'B','sku':'PAPER','message':'y','kind':'product_mismatch'},
             {'id':3,'supplier':'A','sku':None,'message':'z','kind':'general_delay'}]
    calls=[]
    def rpc(name,args=None):
        calls.append(name)
        return records if name=='inventory_messages' else [{'supplier':'A','sku':'PAPER'}]
    service._rpc=rpc
    messages=service.get_supplier_messages()
    assert [m['supplier_offers_sku'] for m in messages]==[True,False,None]
    assert all('kind' not in m for m in messages)
    assert calls == ['inventory_messages', 'inventory_supplier_offers']


def test_inactive_sku_offer_fact_is_verified():
    from inventory_agent.service import InventoryService
    service=InventoryService(None)
    def rpc(name,args=None):
        if name=='inventory_messages': return [{'id':1,'supplier':'A','sku':'INACTIVE','message':'notice'}]
        assert name=='inventory_supplier_offers'
        return [{'supplier':'A','sku':'INACTIVE'}]
    service._rpc=rpc
    assert service.get_supplier_messages()[0]['supplier_offers_sku'] is True


def test_cancel_schema_key_policy_and_rpc():
    from inventory_agent.tools import model_tools
    from inventory_agent.service import InventoryService
    from pydantic import ValidationError
    service=InventoryService(None); calls=[]
    service.list_inventory=lambda: {'scenario':'disruption','orders':[{'supplier':'North','status':'cancelled'}]}
    service._rpc=lambda name,args=None: calls.append((name,args)) or {'ok':True}
    tools={t.name:t for t in model_tools(service)}
    cancel=tools['cancel_purchase_order']
    cancel.invoke({'order_id':'id','reason':'delay','message_id':5})
    assert calls[-1]==('cancel_inventory_order',{'order_id':'id','reason':'delay','message_id':5})
    for args in ({'order_id':'id','reason':''},{'order_id':'id','reason':'x'*501},{'order_id':'id','reason':'x','message_id':0}):
        with pytest.raises(ValidationError): cancel.invoke(args)
    draft=tools['create_purchase_order']
    args={'supplier':'North','lines':[{'sku':'PAPER','quantity':1}],'idempotency_key':'disruption:North:2'}
    draft.invoke(args)
    assert calls[-1][0]=='create_inventory_draft'
    with pytest.raises(ValueError,match='disruption:North:2'): draft.invoke(dict(args,idempotency_key='disruption:North'))
    service.list_inventory=lambda: {'scenario':'disruption','orders':[]}
    draft.invoke(dict(args,idempotency_key='disruption:North'))


def test_recursion_limit_and_final_answer_before_limit(monkeypatch,capsys):
    from langgraph.errors import GraphRecursionError
    class FinalGraph:
        def get_state(self,config): return type('Snapshot',(),{'values':{'run_id':'run1'}})()
        def stream(self,values,config,stream_mode):
            assert config['recursion_limit']==47
            yield {'agent':{'messages':[AIMessage(content='Complete')]}}
            raise GraphRecursionError('limit')
    monkeypatch.setenv('AGENT_RECURSION_LIMIT','47')
    events=list(stream_turn(FinalGraph(),Service(),'thread','hello'))
    assert [e['type'] for e in events]==['agent']
    run_turn(FinalGraph(),Service(),'thread','hello')
    assert 'Complete' in capsys.readouterr().out


def test_graph_rejects_wrong_tool_count():
    tools=[StructuredTool.from_function(fake_tool,name=f'tool{i}',description='fake') for i in range(13)]
    with pytest.raises(ValueError,match='14'): build_graph(Model(),tools,MemorySaver())
