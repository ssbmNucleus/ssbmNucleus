"""Local chat history, kept separately from Tracker and credentials."""
import copy
import json
import re
import sqlite3
import time
import uuid
from urllib.parse import quote
from core import config
from .recipes import chat_task, task_id

# What the tool journal keeps of a finished effect in place of its payload (tool_stage._effect_receipt): a list
# becomes "3 item(s)" (or "present"), a nested object its content hash. Never a tool result's own value.
_SUMMARISED = re.compile(r'\d+ item\(s\)|present|sha256:[0-9a-f]{64}')
UNREADABLE_STEP = "This step's saved result could not be read."
# Said in place of a stored transcript that is not a list of messages at all.
UNREADABLE_CHAT = ("This conversation's saved history could not be read, so there is nothing to show. "
                   'You can delete it from the list of chats.')


def summarised(value):
    """Whether a value is the journal's stand-in for a list or an object, not real content."""
    return isinstance(value, str) and _SUMMARISED.fullmatch(value) is not None


def earlier_result(messages, name, arguments):
    """A copy of the newest successful result of this exact call (same tool, same arguments) in a transcript, or
    None. What a repeated effectful call answers (tool_stage), and what a stored replay is restored from (repair)."""
    for message in reversed(messages or []):
        for receipt in reversed((message.get('tools') or []) if isinstance(message, dict) else []):
            result = receipt.get('result') if isinstance(receipt, dict) else None
            if (receipt.get('name') == name if isinstance(receipt, dict) else False) \
                    and receipt.get('status') == 'done' and not receipt.get('reused_operation') \
                    and receipt.get('arguments') == arguments and isinstance(result, dict) \
                    and not result.get('error') and not any(summarised(v) for v in result.values()):
                return copy.deepcopy(result)
    return None


def _attachment_gone(file):
    try:
        return not (_files_root() / file['file_id'] / 'content').is_file()
    except (OSError, TypeError, ValueError):
        return True


def _files_root():
    from shared import mod_files
    return mod_files.root()


def repair(raw):
    """A stored transcript as the app can show and continue it -> (messages, fixes).

    A chat is saved after every step of a turn, so the app closing mid-turn leaves it as that step left it; a
    turn's open statuses are settled separately (live_runs.settle_dead_run). This mends what would stop the chat
    from opening at all, or from rendering (issue 110: one bad receipt blanked the whole window): a transcript that
    is not a list, entries that are not messages, text that is not text, tools/context/files that are not lists
    or objects, a tool result that is not an object, and a repeated call's result stored as the journal's summary
    (`files: "1 item(s)"`, restored from the earlier call it repeated, else without those values). An attached file
    that is gone is marked `missing` (not counted). `fixes` counts what was mended; 0 means the chat was sound.
    """
    fixes = 0
    if not isinstance(raw, list):
        return [{'id': uuid.uuid4().hex, 'role': 'assistant', 'content': UNREADABLE_CHAT, 'tools': [],
                 'status': 'error'}], 1
    messages = []
    for message in raw:
        if not isinstance(message, dict) or message.get('role') not in ('user', 'assistant'):
            fixes += 1
            continue
        if not isinstance(message.get('content'), str):
            message['content'] = '' if message.get('content') is None else json.dumps(message['content'], default=str)
            fixes += 1
        if 'context' in message and not isinstance(message['context'], dict):
            message.pop('context')
            fixes += 1
        files = (message.get('context') or {}).get('files')
        if files is not None:
            kept = [f for f in files if isinstance(f, dict) and isinstance(f.get('file_id'), str)] \
                if isinstance(files, list) else []
            fixes += (len(files) if isinstance(files, list) else 1) - len(kept)
            message['context']['files'] = kept
            for file in kept:
                # A file removed since (storage cleaned) is the file's state, not damage: marked, not counted.
                if not file.get('missing') and _attachment_gone(file):
                    file['missing'] = True
        if 'tools' in message and not isinstance(message['tools'], list):
            message['tools'] = []
            fixes += 1
        tools = []
        for tool in message.get('tools') or []:
            if not isinstance(tool, dict):
                fixes += 1
                continue
            if not isinstance(tool.get('id'), str) or not tool['id']:
                tool['id'] = uuid.uuid4().hex
                fixes += 1
            if not isinstance(tool.get('name'), str):
                tool['name'] = ''
                fixes += 1
            if not isinstance(tool.get('status'), str):
                tool['status'] = 'error'
                fixes += 1
            for field in ('approval', 'arguments', 'task'):
                if field in tool and tool[field] is not None and not isinstance(tool[field], dict):
                    tool.pop(field)
                    fixes += 1
            result = tool.get('result')
            if result is not None and not isinstance(result, dict):
                tool['result'] = {'error': UNREADABLE_STEP}
                tool['status'] = 'error'
                fixes += 1
            elif tool.get('reused_operation') and isinstance(result, dict) and any(summarised(v) for v in result.values()):
                earlier = earlier_result(raw, tool['name'], tool.get('arguments'))
                tool['result'] = earlier if earlier is not None else {
                    k: v for k, v in result.items() if not summarised(v)}
                fixes += 1
            tools.append(tool)
        if 'tools' in message:
            message['tools'] = tools
        messages.append(message)
    return messages, fixes


def _connect():
    directory = config.STORAGE_PATH / 'assistant'
    directory.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(directory / 'chats.db', timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute('CREATE TABLE IF NOT EXISTS chats (id TEXT PRIMARY KEY, title TEXT, messages TEXT, updated REAL)')
    # The task a chat was started as (recipes.LAUNCHABLE), so history rows can show
    # it without parsing every transcript. Added in place: chats.db predates it,
    # and a missing column must not cost anyone their history. Read back through
    # recipes.task_id: a task that is no longer a starting point (find_mod,
    # menu_background) reads as none, so its chat opens as an ordinary chat.
    if 'task' not in {row['name'] for row in conn.execute('PRAGMA table_info(chats)')}:
        try:
            conn.execute('ALTER TABLE chats ADD COLUMN task TEXT')
        except sqlite3.OperationalError as exc:
            # Only "another connection added it between the check and the
            # ALTER" is benign. A locked or read-only database must surface
            # here, not as a missing column on the next query.
            if 'duplicate column' not in str(exc).lower():
                conn.close()
                raise
    conn.execute('CREATE TABLE IF NOT EXISTS pending_inputs (position INTEGER PRIMARY KEY AUTOINCREMENT, '
                 'id TEXT UNIQUE NOT NULL, chat_id TEXT NOT NULL, content TEXT NOT NULL, context TEXT NOT NULL, mode TEXT NOT NULL)')
    return conn


def pending_inputs(chat_id):
    conn = _connect()
    try:
        return [{**dict(row), 'context': json.loads(row['context'])} for row in conn.execute(
            'SELECT id,content,context,mode FROM pending_inputs WHERE chat_id=? '
            "ORDER BY CASE mode WHEN 'steer' THEN 0 ELSE 1 END,position", (chat_id,))]
    finally:
        conn.close()


def add_input(chat_id, input_id, content, context, mode):
    conn = _connect()
    try:
        with conn:
            conn.execute('BEGIN IMMEDIATE')
            chat = conn.execute('SELECT messages FROM chats WHERE id=?', (chat_id,)).fetchone()
            if not chat:
                raise ValueError('Conversation not found.')
            existing = conn.execute('SELECT chat_id,content,context,mode FROM pending_inputs WHERE id=?', (input_id,)).fetchone()
            if existing:
                if (existing['chat_id'], existing['content'], json.loads(existing['context']), existing['mode']) != (chat_id, content, context, mode):
                    raise ValueError('That message ID is already in use.')
                return
            if any(m.get('id') == input_id and m['role'] == 'user' for m in _decoded(chat['messages'])[0]):
                return  # Retrying a lost response must not send a second copy.
            if conn.execute('SELECT COUNT(*) FROM pending_inputs WHERE chat_id=?', (chat_id,)).fetchone()[0] >= 20:
                raise ValueError('The queue holds up to 20 messages. Edit or remove one first.')
            conn.execute('INSERT INTO pending_inputs (id,chat_id,content,context,mode) VALUES (?,?,?,?,?)',
                         (input_id, chat_id, content, json.dumps(context), mode))
    finally:
        conn.close()


def change_input(chat_id, input_id, *, content=None, mode=None, remove=False):
    conn = _connect()
    try:
        with conn:
            conn.execute('BEGIN IMMEDIATE')
            row = conn.execute('SELECT * FROM pending_inputs WHERE chat_id=? AND id=?', (chat_id, input_id)).fetchone()
            if not row:
                raise RuntimeError('This message has already started or was removed. Refresh the conversation.')
            if remove:
                conn.execute('DELETE FROM pending_inputs WHERE id=?', (input_id,))
            else:
                conn.execute('UPDATE pending_inputs SET content=?,mode=? WHERE id=?',
                             (content if content is not None else row['content'], mode or row['mode'], input_id))
    finally:
        conn.close()


def deliver_inputs(chat_id, input_ids, messages, answer):
    """Move a pending input into the transcript in one durable transaction."""
    conn = _connect()
    try:
        with conn:
            conn.execute('BEGIN IMMEDIATE')
            users = []
            for input_id in input_ids:
                row = conn.execute('SELECT * FROM pending_inputs WHERE chat_id=? AND id=?', (chat_id, input_id)).fetchone()
                if not row:
                    raise RuntimeError('This message has already started or was removed.')
                users.append({'id': row['id'], 'role': 'user', 'content': row['content'],
                              'context': json.loads(row['context']), 'input_kind': row['mode'],
                              'at': time.time()})
            conn.execute('UPDATE chats SET messages=?,updated=? WHERE id=?',
                         (json.dumps([*messages, *users, answer]), time.time(), chat_id))
            conn.executemany('DELETE FROM pending_inputs WHERE id=?', [(input_id,) for input_id in input_ids])
            return users
    finally:
        conn.close()


def change_inputs(chat_id, input_ids, *, remove=False, mode='steer'):
    """Send/Clear the visible queue as one operation, ignoring already-delivered IDs."""
    conn = _connect()
    try:
        with conn:
            if remove:
                conn.executemany('DELETE FROM pending_inputs WHERE chat_id=? AND id=?', [(chat_id, ident) for ident in input_ids])
            else:
                conn.executemany('UPDATE pending_inputs SET mode=? WHERE chat_id=? AND id=?',
                                 [(mode, chat_id, ident) for ident in input_ids])
    finally:
        conn.close()


def save(chat_id, messages):
    chat_id = chat_id or uuid.uuid4().hex
    title = next((m['content'][:64] for m in messages if m['role'] == 'user'), 'New conversation')
    conn = _connect()
    try:
        with conn:
            # The task is filled once and never changed: COALESCE keeps a stored
            # task over whatever this save would derive, so one chat stays one task.
            conn.execute('INSERT INTO chats (id,title,messages,updated,task) VALUES (?,?,?,?,?) '
                         'ON CONFLICT(id) DO UPDATE SET title=excluded.title,messages=excluded.messages,'
                         'updated=excluded.updated,task=COALESCE(chats.task,excluded.task)',
                         (chat_id, title, json.dumps(messages), time.time(), chat_task(messages)))
    finally:
        conn.close()
    return chat_id


def _decoded(text):
    """A stored transcript, mended (repair) -> (messages, fixes). Text that is not JSON at all reads as unreadable."""
    try:
        raw = json.loads(text) if isinstance(text, (str, bytes)) else None
    except ValueError:
        raw = None
    return repair(raw)


def _listed(value):
    return [entry for entry in value if isinstance(entry, dict)] if isinstance(value, list) else []


def _refresh_vault_cards(messages):
    """Cards refer to live vault items: the undo state, renamed or removed skins and stages are read again on open."""
    from core.metadata import load_metadata
    metadata = load_metadata(default={}) or {}
    actions = metadata.get('_assistant_actions', {})
    from .vault_items import _item
    skins = {(character, skin.get('id')): skin
             for character, info in metadata.get('characters', {}).items()
             for skin in info.get('skins', []) if skin.get('type') != 'folder'}
    for message in messages:
        for tool in message.get('tools') or []:
            result = tool.get('result') or {}
            try:
                stage_results = [result, *(row.get('result') or {} for row in _listed(result.get('downloads')))]
                for stage_result in stage_results:
                    for item in _listed(stage_result.get('imported_stages')):
                        variant = next((v for v in metadata.get('stages', {}).get(item['folder'], {}).get('variants', [])
                                        if v.get('id') == item['id']), None)
                        item['unavailable'] = variant is None
                        if variant:
                            screenshot = variant.get('screenshot_filename')
                            item['image'] = (f"/storage/das/{quote(item['folder'], safe='')}/{quote(screenshot, safe='')}"
                                             if screenshot else item.get('fallback_image'))
                # Repairs/renames should be visible when reopening a receipt, without rewriting history.
                for item in [*_listed(result.get('items')), *_listed(result.get('imported_items'))]:
                    skin = skins.get((item.get('character'), item.get('id')))
                    if skin is None or skin.get('visible') is False:
                        item.update(unavailable=True, image=None, stock_image=None)
                        continue
                    current = _item(item['character'], skin)
                    for field in ('name', 'variant', 'image', 'stock_image', 'costume_code'):
                        item[field] = current.get(field)
                    item['unavailable'] = False
                action = actions.get(result.get('action_id'))
            except (KeyError, TypeError, AttributeError, ValueError):
                # One card naming no folder or id must not keep the whole chat from opening.
                continue
            if action and action.get('undone'):
                result['undone'] = True
                result['note'] = 'This organization was undone; original folder memberships were restored.'


def get(chat_id):
    conn = _connect()
    try:
        row = conn.execute('SELECT * FROM chats WHERE id=?', (chat_id,)).fetchone()
        if not row:
            return None
        messages, fixes = _decoded(row['messages'])
        # The undo receipt commits with the vault edit; refresh its state here
        # so reopening a chat and continuing it cannot report stale success.
        _refresh_vault_cards(messages)
        chat = {'id': row['id'], 'title': row['title'], 'task': task_id(row['task']), 'messages': messages}
        if fixes:
            chat['repaired'] = fixes
        return chat
    finally:
        conn.close()


def list_chats():
    conn = _connect()
    try:
        return [dict(row, task=task_id(row['task']))
                for row in conn.execute('SELECT id,title,updated,task FROM chats ORDER BY updated DESC LIMIT 100')]
    finally:
        conn.close()


def delete(chat_id):
    from randall.website.vault_presence import recover_history
    recover_history()
    conn = _connect()
    try:
        with conn:
            conn.execute('DELETE FROM chats WHERE id=?', (chat_id,))
            conn.execute('DELETE FROM pending_inputs WHERE chat_id=?', (chat_id,))
    finally:
        conn.close()
