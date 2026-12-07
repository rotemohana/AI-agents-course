"""Person-operated manager interface for the shared inventory graph."""
from __future__ import annotations

import json
import os
import time
import re
import html
from pathlib import Path
from decimal import Decimal
from datetime import date
from .service import planning_horizon
import gradio as gr
from psycopg import OperationalError
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from .graph import new_scenario, start_turn, turn_timeout, checkpoint_state, log_failure
from .scenarios import SCENARIOS

SIMULATION_NOTICE_TITLE = '⏱ Simulation notice (sent to the agent with your next message)'
CLOCK_NOTICE_TITLE = '⏱ Clock moved (manager control)'


def _export_redact(value):
    """Redact runtime credential values and common credential forms without logging them."""
    text = str(value)
    secrets = (os.environ.get(name) for name in ('OPENAI_API_KEY', 'SUPABASE_KEY', 'SUPABASE_URL', 'SUPABASE_DB_URI', 'TEST_DATABASE_URL'))
    for secret in sorted((v for v in secrets if v), key=len, reverse=True):
        text = text.replace(secret, '[REDACTED]')
    text = re.sub(r'(?i)\b(?:postgres(?:ql)?|https?)://[^\s<>"\']+', '[REDACTED URL]', text)
    text = re.sub(r'\b(?:sk|sb_secret|sb_publishable)-[A-Za-z0-9_-]{8,}\b', '[REDACTED KEY]', text)
    text = re.sub(r'\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\b', '[REDACTED TOKEN]', text)
    text = re.sub(r'(?i)(["\']?(?:api[_-]?key|password|secret|token|authorization|connection[_-]?(?:string|uri)|database[_-]?url|supabase[_-]?(?:key|url|db_uri))["\']?\s*[:=]\s*["\']?)[^\s,}"\']+', r'\1[REDACTED]', text)
    return text


def export_conversation_file(graph, service, context, model_name, clock_events):
    """Write only when called explicitly; use the current run and checkpoint."""
    status = service.list_inventory()
    if not context or str(status['run_id']) != str(context['run_id']):
        raise ValueError('No active conversation in the current run')
    thread = context['thread_id']
    snapshot = checkpoint_state(graph, thread).values or {}
    if snapshot and str(snapshot.get('run_id')) != str(context['run_id']):
        raise ValueError('Conversation is not in the current run')
    messages = snapshot.get('messages', [])
    audit = service._rpc('inventory_run_audit', {'requested_run_id':context['run_id']})
    supplier_messages = service.get_supplier_messages_admin()
    today = date.today().isoformat()
    scenario = re.sub(r'[^A-Za-z0-9_-]', '_', str(status['scenario']))
    seed = int(status['message_seed'])
    prefix = re.sub(r'[^A-Za-z0-9_-]', '_', str(thread)[:8])
    horizon = planning_horizon(date.fromisoformat(status['simulated_date']), date.fromisoformat(status['deadline']))
    out = [f'# Conversation export\n\nDate: {today}\nModel: {model_name}\nScenario: {scenario}\nSeed: {seed}\nRun ID: {context["run_id"]}\nThread ID: {thread}\nPlanning horizon: {horizon.isoformat()}\n', '## Conversation\n']
    by_anchor = {}
    for anchor, notice in clock_events:
        by_anchor.setdefault(anchor, []).append(notice)
    def clocks(anchor):
        for notice in by_anchor.get(anchor, []): out.append('### Clock move\n\n' + str(notice) + '\n')
    results = {m.tool_call_id:str(m.content) for m in messages if isinstance(m, ToolMessage)}
    available_pairs = {tuple(m.groups()) for _, notice in clock_events for m in [re.search(r'from (\d{4}-\d{2}-\d{2}) to (\d{4}-\d{2}-\d{2})', notice)] if m}
    clocks(0)
    for index, message in enumerate(messages, start=1):
        if isinstance(message, HumanMessage):
            content = str(message.content)
            if content.startswith('[Simulation notice from the manager') and '\n\n' in content:
                notice, content = content.split('\n\n',1)
                match = re.search(r'from (\d{4}-\d{2}-\d{2}) to (\d{4}-\d{2}-\d{2})', notice)
                if match and tuple(match.groups()) not in available_pairs:
                    out.append(f'### Clock move\n\nClock moved from {match[1]} to {match[2]}; clock summaries unavailable after restart.\n')
                out.append('### Simulation notice\n\n' + notice + '\n')
            out.append('### Manager\n\n' + content + '\n')
        elif isinstance(message, AIMessage):
            if message.content: out.append('### Agent\n\n' + str(message.content) + '\n')
            for call in message.tool_calls:
                name = html.escape(str(call['name']))
                args = html.escape(_export_redact(json.dumps(call['args'], ensure_ascii=False, indent=2, default=str)))
                result = html.escape(_export_redact(results.get(call['id'], 'Not observed')))
                out.append(f'<details>\n<summary>Tool: {name}</summary>\n\nArguments:\n\n<pre>{args}</pre>\n\nResult:\n\n<pre>{result}</pre>\n\n</details>\n')
        clocks(index)
    def dump(value): return json.dumps(value, ensure_ascii=False, indent=2, default=str)
    out += ['## Run orders\n\n```json\n' + dump(audit.get('orders', [])) + '\n```\n',
            '## Decisions\n\n```json\n' + dump(audit.get('decisions', [])) + '\n```\n',
            '## Supplier messages\n\n| Date | Supplier | SKU | Kind | Message |\n| --- | --- | --- | --- | --- |\n']
    for row in supplier_messages:
        fields = [str(row.get(k) or '').replace('|', r'\|').replace('\n',' ') for k in ('message_date','supplier','sku','kind','message')]
        out.append('| ' + ' | '.join(fields) + ' |')
    directory = Path('exports'); directory.mkdir(exist_ok=True)
    path = directory / f'{today}_{scenario}_seed{seed}_{prefix}.md'
    path.write_text(_export_redact('\n'.join(out)), encoding='utf-8')
    return str(path.resolve())


def build_ui(graph, service, model_name):
    # One active context per server; page reloads restore from the checkpoint.
    active = {'context': None, 'pending': False, 'turn': None, 'base': [], 'summaries': {}, 'failed': {}, 'clock_events': {}, 'status': ('', [], [], [])}

    def history(thread):
        if thread in active['failed']:
            return list(active['failed'][thread])
        values = checkpoint_state(graph, thread).values
        messages, calls = [], {}
        for anchor, extra in active['summaries'].get(thread, []):
            if anchor == 0: messages.extend(extra)
        for position, m in enumerate(values.get('messages', []), start=1):
            if isinstance(m, HumanMessage):
                content = str(m.content)
                if content.startswith('[Simulation notice from the manager') and '\n\n' in content:
                    notice, content = content.split('\n\n', 1)
                    messages.append({'role': 'assistant', 'content': notice, 'metadata': {'title': SIMULATION_NOTICE_TITLE}})
                messages.append({'role': 'user', 'content': content})
            elif isinstance(m, AIMessage):
                if m.content: messages.append({'role': 'assistant', 'content': str(m.content)})
                for call in m.tool_calls:
                    calls[call['id']] = call['name']
                    messages.append({'role': 'assistant', 'content': json.dumps(call['args'], default=str), 'metadata': {'title': call['name']}})
            elif isinstance(m, ToolMessage):
                messages.append({'role': 'assistant', 'content': str(m.content), 'metadata': {'title': calls.get(m.tool_call_id, m.name or 'Tool result')}})
            for anchor, extra in active['summaries'].get(thread, []):
                if anchor == position: messages.extend(extra)
        return messages

    def status():
        s = service.list_inventory()
        horizon = planning_horizon(date.fromisoformat(s['simulated_date']), date.fromisoformat(s.get('deadline', '2026-03-15')))
        summary = (f"Planning horizon: {horizon.isoformat()} | Scenario: {s.get('scenario')} | Seed: {s.get('message_seed')} | Run: {str(s.get('run_id', ''))[:8]} | "
                   f"Date: {s.get('simulated_date')} | Deadline: {s.get('deadline')} | "
                   f"Budget: {s.get('budget')} / reserved: {s.get('reserved')} / remaining: "
                   f"{Decimal(str(s.get('budget', 0))) - Decimal(str(s.get('reserved', 0)))}")
        orders = [[str(o.get('id', ''))[:8], o.get('supplier'), o.get('status'), o.get('total'), o.get('due_on'), o.get('received_on'), o.get('cancelled_on'), json.dumps(o.get('lines', []), default=str)] for o in s.get('orders', [])]
        stock = [[p.get('sku'), p.get('on_hand'), p.get('on_order'), p.get('reserved_units')] for p in s.get('products', [])]
        messages = [[m.get('message_date'),m.get('supplier'),m.get('sku'),m.get('kind'),m.get('message')] for m in service.get_supplier_messages_admin()]
        active['status'] = (summary, orders, stock, messages)
        return active['status']

    def live_view():
        state = active['turn']
        with state.lock:
            events = list(state.events)
            current_step, last_tool = state.step, state.last_tool
        messages = list(active['base'])
        user_index = len(messages) - 1
        for event in events:
            kind = event['type']
            if kind == 'notice':
                messages.insert(user_index, {'role':'assistant', 'content':event['text'], 'metadata':{'title':SIMULATION_NOTICE_TITLE}})
            elif kind == 'tool_call':
                messages.append({'role':'assistant', 'content':json.dumps(event['args'], default=str), 'metadata':{'title':event['name']}})
            elif kind == 'tool_result':
                messages.append({'role':'assistant', 'content':str(event['text']), 'metadata':{'title':event.get('name') or 'Tool result'}})
            else:
                messages.append({'role':'assistant', 'content':str(event['text'])})
        label = ('Finishing…' if not state.worker.is_alive() else 'Stopping…' if state.cancel.is_set()
                 else f'Step {current_step}; {state.elapsed():.1f}s; last tool: {last_tool or "none"}')
        messages.append({'role':'assistant', 'content':label, 'metadata':{'title':'⏳ Agent running'}})
        return messages

    def finish_turn(state, context):
        with state.lock:
            if getattr(state, 'ui_finalized', False): return
            try:
                snapshot = checkpoint_state(graph, context['thread_id']).values
                active['pending'] = not bool(snapshot)
            except Exception as error:
                log_failure(error)
                snapshot = {}
                state.status = 'error'
                is_connection = isinstance(error, OperationalError)
                state.events.append({'type':'error', 'connection_error':is_connection,
                    'text':'Database connection was lost; the app reconnected — please resend' if is_connection else 'Execution could not be confirmed. A write may have completed; inspect existing orders and reuse the same key before any retry.'})
            state.ui_finalized = True
            extras = []
            if state.status == 'stopped': extras.append({'role':'assistant', 'content':'Stopped by the manager; inspect orders before retrying'})
            elif state.status == 'timed_out': extras.append({'role':'assistant', 'content':'Execution could not be confirmed. A write may have completed; inspect existing orders and reuse the same key before any retry. Turn stopped at the time/step limit.'})
            elif state.status == 'error':
                error_event = next((e for e in reversed(state.events) if e['type']=='error'), None)
                extras.append({'role':'assistant', 'content':error_event['text'] if error_event else 'Execution could not be confirmed. A write may have completed; inspect existing orders and reuse the same key before any retry.'})
            extras.append({'role':'assistant', 'content':f'{state.elapsed():.1f} seconds; {state.model_calls} model calls; {state.tool_calls} tool calls.', 'metadata':{'title':'ℹ Turn summary'}})
            active['summaries'].setdefault(context['thread_id'], []).append((len(snapshot.get('messages', [])), extras))
            if state.status == 'error':
                transcript = live_view()[:-1]
                if transcript and state.events and state.events[-1]['type'] == 'error':
                    transcript = transcript[:-1]
                active['failed'][context['thread_id']] = transcript + extras
            else:
                active['failed'].pop(context['thread_id'], None)
            active['turn'] = None

    def load():
        c = active['context']
        try:
            state = active['turn']
            if state is not None and not state.worker.is_alive():
                finish_turn(state, c)
                state = None
            if state is not None:
                if state.worker.is_alive() and state.elapsed() > turn_timeout(): state.stop(timed_out=True)
                return live_view(), c['thread_id'], gr.update(interactive=False), 'A turn is running; wait until it finishes.', *active['status'], gr.update(active=True), gr.update(interactive=state.worker.is_alive() and not state.cancel.is_set()), *[gr.update(interactive=False)] * 4
            s = status()
            valid = bool(c and str(service.list_inventory()['run_id']) == str(c['run_id']))
            return (history(c['thread_id']) if valid and not active['pending'] else [], c['thread_id'] if valid else '', gr.update(interactive=valid), 'Ready.' if valid else 'Reset or resume a conversation to enable chat.', *s, gr.update(active=False), gr.update(interactive=False), *[gr.update(interactive=True)] * 4)
        except Exception:
            return [], '', gr.update(interactive=False), 'Status unavailable; check configuration privately.', '', [], [], [], gr.update(active=False), gr.update(interactive=False), *[gr.update(interactive=True)] * 4

    def reset(scenario, seed=42):
        try:
            if seed is None or int(seed) != seed: raise ValueError('Seed must be an integer')
            active['context'] = new_scenario(service, scenario, int(seed))
            active['pending'] = True
            return load()
        except Exception:
            return [], '', gr.update(interactive=False), 'Reset could not be confirmed; inspect current state before retrying.', '', [], [], [], gr.update(active=False), gr.update(interactive=False), *[gr.update(interactive=True)] * 4

    def resume(thread):
        try:
            state = checkpoint_state(graph, thread.strip()).values
            if not state or str(state.get('run_id')) != str(service.list_inventory()['run_id']):
                raise ValueError()
            active['context'] = {'thread_id': thread.strip(), 'run_id': state['run_id'], 'scenario': state['scenario']}
            active['pending'] = False
            return load()
        except Exception:
            return (gr.update(), gr.update(), gr.update(), 'Thread not found in the current run.',
                    *[gr.update()] * 10)

    def clock(days, chat):
        try:
            if days is None or int(days) != days or days < 1: raise ValueError()
            old_date = str(service.list_inventory()['simulated_date'])
            result = service.advance_clock_and_receive(int(days))
            new_date = str(service.list_inventory()['simulated_date'])
            totals = result['totals']
            sold = ', '.join(f"{sku}: {counts['sold']} sold" for sku, counts in sorted(totals['by_sku'].items())) or 'none'
            unmet = ', '.join(f"{sku}: {counts['unmet']} unmet" for sku, counts in sorted(totals['by_sku'].items()) if counts['unmet']) or 'none'
            message_counts = totals.get('messages_by_kind', {})
            message_kinds = ', '.join(f'{kind}: {count}' for kind,count in sorted(message_counts.items())) or 'none'
            notice = (f'Clock moved from {old_date} to {new_date}. Orders received: {totals["received_orders"]}. '
                      f'Sales: {sold}. Unmet demand: {unmet}. '
                      f'New supplier messages: {sum(message_counts.values())} (by kind: {message_kinds}). '
                      '(shown here only; the agent is told on your next message).')
            context = active['context']
            if context:
                try: anchor = len((checkpoint_state(graph, context['thread_id']).values or {}).get('messages', []))
                except Exception: anchor = 0
                active['clock_events'].setdefault(context['thread_id'], []).append((anchor, notice))
            return (chat or []) + [{'role':'assistant', 'content':notice, 'metadata':{'title':CLOCK_NOTICE_TITLE}}], 'Clock advanced.', *status()
        except Exception:
            return chat, 'Clock or receipt could not be confirmed; inspect current state before retrying.', *status()

    def chat_turn(text, chat):
        c = active['context']
        if not c or not text or not text.strip():
            yield chat, '', 'Reset or resume and enter a message.', *status(), gr.update(active=False), gr.update(interactive=False)
            return
        if active['turn'] is not None and active['turn'].worker.is_alive():
            yield live_view(), '', 'A turn is still stopping.', *active['status'], gr.update(active=True), gr.update(interactive=True)
            return
        active['base'] = (chat or []) + [{'role':'user', 'content':text}]
        state = start_turn(graph, service, c['thread_id'], text, c if active['pending'] else None)
        active['turn'] = state
        checked = 0
        try:
            while state.worker.is_alive():
                if state.elapsed() > turn_timeout(): state.stop(timed_out=True)
                with state.lock:
                    new_events = state.events[checked:]
                    checked = len(state.events)
                changes_state = any(e['type']=='tool_result' and e.get('name') in {'create_purchase_order', 'send_purchase_order', 'cancel_purchase_order'} for e in new_events)
                yield live_view(), '', 'A turn is running; wait until it finishes.', *(status() if changes_state else (gr.update(), gr.update(), gr.update(), gr.update())), gr.update(active=True), gr.update(interactive=True)
                state.worker.join(0.1)
        except Exception:
            state.stop()
            state.worker.join()
        with state.lock:
            remaining_events = state.events[checked:]
        if any(e['type']=='tool_result' and e.get('name') in {'create_purchase_order', 'send_purchase_order', 'cancel_purchase_order'} for e in remaining_events):
            status()
        finish_turn(state, c)
        yield history(c['thread_id']), '', 'Ready.', *status(), gr.update(active=False), gr.update(interactive=False)

    def export_conversation():
        try:
            if active['turn'] is not None: raise ValueError('Wait until the current turn finishes')
            context = active['context']
            return export_conversation_file(graph, service, context, model_name,
                                            active['clock_events'].get(context['thread_id'], []) if context else [])
        except Exception:
            raise gr.Error('Export unavailable; check the active conversation and try again.') from None

    def stop_turn():
        state = active['turn']
        if state and state.worker.is_alive(): state.stop()
        return gr.update(interactive=False)

    with gr.Blocks() as demo:
        gr.Markdown(f'# Inventory manager\nModel: {model_name}')
        with gr.Row():
            with gr.Column():
                gr.Markdown('Choose Reset to start a scenario from its fixed starting point (March 1, full budget, no orders). It starts a new run and conversation; earlier orders in the current run are no longer current.')
                scenario = gr.Dropdown(list(SCENARIOS), value=next(iter(SCENARIOS)), label='Scenario')
                seed = gr.Number(value=42, precision=0, label='Message seed', interactive=True)
                gr.Markdown('Same seed = same supplier messages, so runs can be compared.')
                reset_button = gr.Button('Reset scenario')
                gr.Markdown('Choose Resume to continue an existing conversation, for example after a Colab restart or using a notebook thread ID. It works only if the conversation belongs to the current run (no reset since).')
                resume_id = gr.Textbox(label='Thread ID to resume')
                resume_button = gr.Button('Resume conversation')
                days = gr.Number(value=1, precision=0, label='Days to advance')
                clock_button = gr.Button('Advance clock')
            with gr.Column():
                with gr.Row():
                    thread_id = gr.Textbox(label='Current thread ID', interactive=False, buttons=['copy'])
                    export_button = gr.Button('Export conversation')
                export_file = gr.File(label='Download conversation export', interactive=False)
                message = gr.Markdown('Reset or resume a conversation to enable chat.')
                chatbot = gr.Chatbot(label='Conversation', group_consecutive_messages=False)
                chat_input = gr.Textbox(label='Message', interactive=False)
                send = gr.Button('Send')
                stop_button = gr.Button('Stop', interactive=False)
                timer = gr.Timer(value=2, active=False)
        summary = gr.Markdown()
        orders = gr.Dataframe(headers=['ID', 'Supplier', 'Status', 'Total', 'Due date', 'Received date', 'Cancelled on', 'Lines'], interactive=False)
        stock = gr.Dataframe(headers=['SKU', 'On hand', 'On order', 'Reserved units'], interactive=False)
        supplier_messages = gr.Dataframe(headers=['Date', 'Supplier', 'SKU', 'Kind', 'Text'], label='Supplier messages', interactive=False)
        state_outputs = [chatbot, thread_id, chat_input, message, summary, orders, stock, supplier_messages, timer, stop_button, send, reset_button, resume_button, clock_button]
        demo.load(load, outputs=state_outputs, queue=False)
        timer.tick(load, outputs=state_outputs, queue=False)
        stop_button.click(stop_turn, outputs=stop_button, queue=False)
        export_button.click(export_conversation, outputs=export_file, concurrency_id='manager', concurrency_limit=1)
        controls = [chat_input, send, reset_button, resume_button, clock_button]
        def disable():
            return [gr.update(interactive=False) for _ in controls]
        def enable():
            return [gr.update(interactive=bool(active['context']))] + [gr.update(interactive=True) for _ in controls[1:]]
        for trigger, fn, inputs, outputs in (
            (reset_button.click, reset, [scenario, seed], state_outputs),
            (resume_button.click, resume, resume_id, state_outputs),
            (clock_button.click, clock, [days, chatbot], [chatbot, message, summary, orders, stock, supplier_messages]),
        ):
            trigger(disable, outputs=controls, concurrency_id='manager', concurrency_limit=1).then(fn, inputs=inputs, outputs=outputs, concurrency_id='manager', concurrency_limit=1).then(enable, outputs=controls)
        for trigger in (send.click, chat_input.submit):
            trigger(disable, outputs=controls, concurrency_id='manager', concurrency_limit=1).then(chat_turn, inputs=[chat_input, chatbot], outputs=[chatbot, chat_input, message, summary, orders, stock, supplier_messages, timer, stop_button], concurrency_id='manager', concurrency_limit=1).then(enable, outputs=controls)
    demo.queue(default_concurrency_limit=1)
    return demo
