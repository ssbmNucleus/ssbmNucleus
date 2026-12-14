"""Issue 110: a retexture that blanked the window, and a chat that kept the AI tab blank afterwards.

The mechanism (reproduced on the vanilla blue-bow Jigglypuff, PlPrBu): the model sent the same effectful call twice
in one turn (an identical `skin_lab apply`, or `generate_material`). The tool journal does not run an effect twice,
and handed back its own identity summary as the tool's result: `files: "1 item(s)"`, `checkpoint_file`,
`viewer_update` and `skin_target` as content hashes. That summary was saved in the chat and streamed to the window,
where the workbench read `files` as a list; the throw unmounted the whole React tree (the blue page), and every later
open of the chat threw again. A repeated call now answers with the earlier call's own result, and a stored chat is
mended when it is opened (store.repair).
"""
import json
import sqlite3
import uuid

import pytest
from flask import Flask

from randall.assistant import engine, live_runs, store, tools
from randall.assistant.tasks import coordinator, store as task_store


@pytest.fixture(autouse=True)
def fresh(vault, monkeypatch):
    from shared.aiengine import decisions
    monkeypatch.setattr(decisions, 'enabled', lambda: False)
    task_store.close()
    coordinator.CURRENT.set(None)
    yield vault
    task_store.close()


def emit(text='', calls=None):
    yield {'type': 'completion', 'finish_reason': 'tool_calls' if calls else 'stop',
           'message': {'role': 'assistant', 'content': text or None, **({'tool_calls': calls} if calls else {})}}


def summarised_values(value):
    """Every journal stand-in ("1 item(s)", "present", a content hash) among a tool result's own values, or among
    every tool result of a transcript."""
    if isinstance(value, list):
        return [found for message in value for tool in message.get('tools') or []
                for found in summarised_values(tool.get('result') or {})]
    return [item for item in value.values() if store.summarised(item)]


def _files_are_lists(messages):
    for message in messages:
        for tool in message.get('tools') or []:
            result = tool.get('result') or {}
            assert isinstance(result, dict)
            for key in ('files', 'items', 'imported_items', 'downloads', 'materials'):
                assert key not in result or isinstance(result[key], list), (tool['name'], key, result[key])


def test_a_repeated_effect_answers_with_the_earlier_calls_own_result(monkeypatch):
    """The first call's files, checkpoint and viewer update come back on the repeat, said to be a repeat."""
    runs = []
    produced = {'files': [{'file_id': 'a' * 32, 'name': 'Edited skin.png', 'extension': '.png', 'size': 10}],
                'checkpoint_file': {'file_id': 'b' * 32, 'name': 'PlPrBu.dat', 'extension': '.dat'},
                'viewer_update': {'from': 'c' * 32, 'textures': [{'index': 7, 'file_id': 'd' * 32}]},
                'skin_target': {'character': 'Jigglypuff', 'costume_code': 'PlPrBu'}, 'changed_textures': [7]}
    monkeypatch.setitem(tools.REGISTRY, 'generate_material', tools.ToolSpec(
        'automatic', lambda **kw: runs.append(kw) or json.loads(json.dumps(produced))))
    arguments = json.dumps({'prompts': ['rainbow flag stripes']})
    rounds = []

    def provider(messages, schemas, key, cancelled, *args, **kwargs):
        rounds.append(1)
        if len(rounds) <= 2:
            yield from emit(calls=[{'id': f'c{len(rounds)}', 'type': 'function',
                                    'function': {'name': 'generate_material', 'arguments': arguments}}])
            return
        yield from emit('Done.')

    monkeypatch.setattr(engine, '_provider', provider)
    run = engine.start(None, 'make the bow a flag', {}, request_key='k')
    events = [json.loads(chunk[6:]) for chunk in live_runs.stream(run) if chunk.startswith('data: ')]
    first, again = run.answer['tools']
    assert len(runs) == 1, 'the effect ran once'
    assert again['reused_operation'] is True
    assert {k: v for k, v in again['result'].items() if k != 'replayed'} == first['result']
    assert 'already ran' in again['result']['replayed']
    streamed = [e['tool'] for e in events if e['type'] == 'tool_result' and e['tool']['id'] == again['id']]
    assert streamed and not summarised_values(streamed[-1]['result'])
    saved = store.get(run.chat_id)
    assert not summarised_values(saved['messages']) and 'repaired' not in saved
    _files_are_lists(saved['messages'])


def _stored(chat_id, raw_messages):
    """Write a chat row as a crashed or older app could have left it (bypassing store.save)."""
    store.save(chat_id, [{'role': 'user', 'content': 'placeholder'}])
    conn = sqlite3.connect(store.config.STORAGE_PATH / 'assistant' / 'chats.db')
    with conn:
        conn.execute('UPDATE chats SET messages=? WHERE id=?',
                     (raw_messages if isinstance(raw_messages, str) else json.dumps(raw_messages), chat_id))
    conn.close()


APPLY = {'session_id': 'e' * 32, 'action': 'apply', 'edits': [{'kind': 'material', 'texture_indices': [7],
                                                              'material_file_id': 'f' * 32}]}
FIRST = {'files': [{'file_id': 'a' * 32, 'name': 'Edited skin.png', 'extension': '.png'}],
         'checkpoint_file': {'file_id': 'b' * 32, 'name': 'PlPrBu.dat', 'extension': '.dat'},
         'skin_target': {'character': 'Jigglypuff', 'costume_code': 'PlPrBu'}, 'session_id': 'e' * 32,
         'action': 'apply'}
# What issue 110's chat held: the journal's summary as the repeat's result.
SUMMARY = {'files': '1 item(s)', 'checkpoint_file': 'sha256:' + '1' * 64, 'skin_target': 'sha256:' + '2' * 64,
           'session_id': 'e' * 32, 'action': 'apply', 'applied': 1}

BROKEN = {
    'the issue 110 chat: a repeat stored as the journal summary': [
        {'role': 'user', 'content': 'make the bow a flag', 'context': {'task': 'recolor_part'}},
        {'id': 'm2', 'role': 'assistant', 'content': 'Done.', 'status': 'done', 'tools': [
            {'id': 't1', 'name': 'skin_lab', 'status': 'done', 'arguments': APPLY, 'result': FIRST},
            {'id': 't2', 'name': 'skin_lab', 'status': 'done', 'arguments': APPLY, 'result': SUMMARY,
             'reused_operation': True}]}],
    'a half-written reply with a tool that never got its result': [
        {'role': 'user', 'content': 'make the bow a flag'},
        {'id': 'm2', 'role': 'assistant', 'content': 'Alright, I', 'status': 'running', 'tools': [
            {'id': 't1', 'name': 'skin_lab', 'status': 'running', 'arguments': APPLY},
            {'name': 'generate_material', 'status': 'awaiting_approval',
             'approval': {'id': 'p1', 'status': 'pending'}, 'task': {'state': 'running', 'outcome': None}}]}],
    'an attachment that no longer exists': [
        {'role': 'user', 'content': 'use this', 'context': {'files': [
            {'file_id': '9' * 32, 'name': 'bow.png', 'extension': '.png', 'size': 99}, 'not a file']}},
        {'id': 'm2', 'role': 'assistant', 'content': 'Ok.', 'status': 'done', 'tools': []}],
    'entries that are not what a chat holds': [
        None, 'text', {'role': 'system', 'content': 'x'}, {'role': 'user', 'content': None, 'context': 'x'},
        {'id': 'm2', 'role': 'assistant', 'content': {'text': 'odd'}, 'tools': 'none', 'status': 'done'},
        {'id': 'm3', 'role': 'assistant', 'content': '', 'status': 'done', 'tools': [
            7, {'id': 't9', 'name': 'skin_lab', 'status': 'done', 'result': 'a string',
                'approval': 'yes', 'arguments': ['x']}]}],
    'a transcript that is not a list': {'messages': []},
    'text that is not JSON': '[{"role": "user", "content": "cut off mid-wri',
}


@pytest.mark.parametrize('case', list(BROKEN))
def test_every_broken_chat_opens_mended(case):
    chat_id = uuid.uuid4().hex
    _stored(chat_id, BROKEN[case])
    chat = store.get(chat_id)
    assert chat['repaired'] > 0
    messages = chat['messages']
    assert messages and all(isinstance(m, dict) and m['role'] in ('user', 'assistant')
                            and isinstance(m['content'], str) for m in messages)
    live_runs.settle_dead_run(messages)
    for message in messages:
        assert message.get('status') != 'running'
        for tool in message.get('tools', []):
            assert isinstance(tool['id'], str) and isinstance(tool['name'], str) and isinstance(tool['status'], str)
            assert tool['status'] not in ('running', 'awaiting_approval')
            assert tool.get('result') is None or isinstance(tool['result'], dict)
            for field in ('approval', 'arguments', 'task'):
                assert tool.get(field) is None or isinstance(tool[field], dict)
        for file in (message.get('context') or {}).get('files', []):
            assert isinstance(file, dict)
    assert not summarised_values(messages)
    _files_are_lists(messages)
    # And the next save of it (the next turn's) keeps it mended.
    store.save(chat_id, messages)
    assert 'repaired' not in store.get(chat_id)


def test_a_stored_repeat_gets_the_earlier_calls_result_back():
    chat_id = uuid.uuid4().hex
    _stored(chat_id, BROKEN['the issue 110 chat: a repeat stored as the journal summary'])
    first, again = store.get(chat_id)['messages'][1]['tools']
    assert again['result'] == first['result'] == FIRST


def test_an_attachment_that_is_gone_is_marked_not_dropped():
    chat_id = uuid.uuid4().hex
    _stored(chat_id, BROKEN['an attachment that no longer exists'])
    files = store.get(chat_id)['messages'][0]['context']['files']
    assert [(f['name'], f.get('missing')) for f in files] == [('bow.png', True)]


def test_the_chat_route_opens_every_broken_chat():
    from randall.routes.assistant_bp import assistant_bp
    app = Flask(__name__)
    app.register_blueprint(assistant_bp)
    client = app.test_client()
    for case, raw in BROKEN.items():
        chat_id = uuid.uuid4().hex
        _stored(chat_id, raw)
        response = client.get(f'/api/assistant/chats/{chat_id}')
        assert response.status_code == 200, case
        assert response.get_json()['repaired'] > 0, case
        assert client.delete(f'/api/assistant/chats/{chat_id}').status_code == 200, case


@pytest.mark.slow
def test_the_blue_bow_retexture_repeated_keeps_real_results(checkout_vanilla_refs, monkeypatch, tmp_path):
    """The reported request on the vanilla fixture, through the real pipeline and renderer: the picked blue-bow
    Jigglypuff opened by code, its evidence prepared, then a scripted model (no AI request; the image request is a
    local striped flag) that applies the same material batch to the bow twice, as the reported turn did."""
    from PIL import Image
    from core import config
    from randall.recolor import vanilla
    from shared.aiengine import image_api
    from shared.vanilla_extract import vanilla_refs
    source = vanilla_refs.ensure_vanilla_ref('PlPrBu.dat')
    if not source or not config.HSDRAW_EXE.is_file():
        pytest.skip('needs the vanilla PlPrBu.dat and HSDRawViewer')
    assets = tmp_path / 'vanilla'
    (assets / 'Jigglypuff' / 'PlPrBu').mkdir(parents=True)
    (assets / 'Jigglypuff' / 'PlPrBu' / 'PlPrBu.dat').write_bytes(source.read_bytes())
    monkeypatch.setattr(vanilla.config, 'VANILLA_ASSETS_DIR', assets)

    def flag(prompt, key):
        image = Image.new('RGBA', (512, 512))
        for band, colour in enumerate([(228, 3, 3), (255, 140, 0), (255, 237, 0), (0, 128, 38), (36, 64, 142)]):
            image.paste(colour + (255,), (0, band * 103, 512, min(512, (band + 1) * 103)))
        return image, {'provider': 'test', 'model': 'test', 'cost_usd': 0.0}

    monkeypatch.setattr(image_api, '_request', flag)
    monkeypatch.setattr(tools, 'vanilla_assets_ready', lambda: True)
    monkeypatch.setattr(engine, '_autosave', lambda *args, **kwargs: None)   # saving to the vault is not tested here
    rounds, apply = [], {}

    def tool_replies(messages):
        for message in reversed(messages):
            if message['role'] == 'tool':
                try:
                    yield json.loads(message['content'])
                except ValueError:
                    continue

    def provider(messages, schemas, key, cancelled, *args, **kwargs):
        rounds.append(1)
        if len(rounds) == 1:
            call = ('generate_material', {'prompts': ['rainbow flag stripes']})
        elif len(rounds) in (2, 3):
            if not apply:     # the same arguments both times: the repeat the journal does not run again
                material = next(r['materials'][0]['file_id'] for r in tool_replies(messages)
                                if isinstance(r.get('materials'), list))
                session = next(r['session_id'] for r in tool_replies(messages) if r.get('session_id'))
                apply.update(session_id=session, action='apply', edits=[
                    {'kind': 'material', 'texture_indices': [7], 'material_file_id': material}])
            call = ('skin_lab', apply)
        else:
            yield from emit('The bow is a flag now.')
            return
        yield from emit(calls=[{'id': f'c{len(rounds)}', 'type': 'function',
                                'function': {'name': call[0], 'arguments': json.dumps(call[1])}}])

    monkeypatch.setattr(engine, '_provider', provider)
    run = engine.start(None, 'make the bow on blue bow puff into a flag', {
        'task': 'recolor_part', 'selection': [{'character': 'Jigglypuff', 'vanilla': True, 'color': 'Bu'}]},
        request_key='k')
    list(live_runs.stream(run))
    assert run.answer['status'] == 'done', run.answer.get('error')
    applies = [t for t in run.answer['tools'] if t['name'] == 'skin_lab' and t['arguments'].get('action') == 'apply']
    assert len(applies) == 2 and applies[1].get('reused_operation') is True
    first, again = applies[0]['result'], applies[1]['result']
    assert first['changed_textures'] == [7] and isinstance(first['files'], list)
    assert {k: v for k, v in again.items() if k != 'replayed'} == first
    saved = store.get(run.chat_id)['messages']
    assert not summarised_values(saved)
    _files_are_lists(saved)
