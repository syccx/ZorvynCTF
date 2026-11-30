from __future__ import annotations

import base64
import struct
import threading
import time
import zlib
from pathlib import Path
from io import BytesIO

import pytest
from docx import Document
from fastapi.testclient import TestClient

from zorvyn.server import db, writeup
from zorvyn.server.app import app


@pytest.fixture
def scenario(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "_db_path", None)
    db.configure(tmp_path / "zorvyn.db")
    with TestClient(app) as client:
        competition = client.post('/competitions', json={'name': 'WP Test'}).json()
        challenge = client.post('/challenges', json={
            'competition_id': competition['id'], 'title': 'Evidence', 'category': 'web',
            'difficulty': 3, 'points': 100, 'description': 'test',
        }).json()
        yield client, challenge


def test_both_uses_independent_prompts_and_preserves_each_version(scenario, monkeypatch):
    client, challenge = scenario
    calls = []
    monkeypatch.setattr(writeup, '_llm_candidates', lambda: [('test', {
        'OPENAI_BASE_URL': 'http://test', 'OPENAI_MODEL': 'test',
    })])
    def post(url, headers, payload, timeout=None):
        calls.append(payload['messages'])
        return {'choices': [{'message': {'content': f'WP version {len(calls)}'}}]}
    monkeypatch.setattr(writeup, '_post_llm_json', post)
    writeup.generate_and_store(challenge['id'], mode='both')
    assert len(calls) == 2
    assert 'ctf-wp-writer' in calls[0][0]['content']
    assert 'ctf-wp-internal-rookie' not in calls[0][0]['content']
    assert 'ctf-wp-internal-rookie' in calls[1][0]['content']
    assert 'ctf-wp-writer' not in calls[1][0]['content']
    submit = client.get(f"/challenges/{challenge['id']}/writeup?mode=submit").json()
    rookie = client.get(f"/challenges/{challenge['id']}/writeup?mode=rookie").json()
    assert submit['markdown'] == 'WP version 1'
    assert rookie['markdown'] == 'WP version 2'
    assert set(submit['variants']) == {'submit', 'rookie'}
    writeup.generate_and_store(challenge['id'], mode='submit')
    assert client.get(f"/challenges/{challenge['id']}/writeup?mode=rookie").json()['markdown'] == 'WP version 2'


def test_legacy_migration_is_idempotent_and_never_labels_new_submit_rookie(scenario, monkeypatch):
    client, challenge = scenario
    with db.get_conn() as conn:
        conn.execute('INSERT INTO challenge_writeups VALUES (?,?,?,?,?,?)',
                     (challenge['id'], 'historical', '', 'fallback', 'old', 'old'))
    path = db.current_db_path()
    monkeypatch.setattr(db, '_db_path', None)
    db.configure(path)
    assert writeup.get_stored_writeup(challenge['id'], mode='rookie')['markdown'] == 'historical'
    writeup.generate_and_store(challenge['id'], mode='submit')
    monkeypatch.setattr(db, '_db_path', None)
    db.configure(path)
    assert writeup.get_stored_writeup(challenge['id'], mode='rookie')['markdown'] == 'historical'


def test_structured_evidence_is_used_and_assets_are_challenge_scoped(scenario):
    client, challenge = scenario
    png = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=')
    evidence = {
        'task_id': 'explore-1', 'task_type': 'explore', 'worker': 'worker',
        'steps': [{'stage': 'trigger', 'summary': 'Confirmed secret route', 'command': 'curl /secret', 'output': '200 OK'}],
        'exploit_code': 'print("actual exploit")', 'flag_output': 'response: flag{evidence}',
        'screenshots': [{'filename': 'flag.png', 'caption': 'flag response', 'stage': 'flag',
                         'content_base64': base64.b64encode(png).decode()}],
    }
    result = client.post(f"/projects/{challenge['project_id']}/solve-evidence", json=evidence)
    assert result.status_code == 201, result.text
    with db.get_conn() as conn:
        row = conn.execute('SELECT * FROM challenges WHERE id=?', (challenge['id'],)).fetchone()
        context = writeup.gather_context(conn, row)
    prompt = writeup.build_prompt(context)
    assert 'Confirmed secret route' in prompt
    assert 'actual exploit' in prompt
    assert 'response: flag{evidence}' in prompt
    assert 'content_base64' not in prompt
    source = context['solve_context']['screenshots'][0]['path']
    assert client.get(source).content == png
    second = client.post('/challenges', json={'competition_id':challenge['competition_id'], 'title': 'Other', 'category': 'web'}).json()
    assert client.get(source.replace(challenge['id'], second['id'])).status_code == 404
    bad = {**evidence, 'task_id': 'bad', 'screenshots': [{**evidence['screenshots'][0], 'filename': '../other.png'}]}
    assert client.post(f"/projects/{challenge['project_id']}/solve-evidence", json=bad).status_code == 422
    writeup.generate_and_store(challenge['id'])
    assert 'actual exploit' in writeup.get_stored_writeup(challenge['id'])['markdown']
    docx = client.get(f"/challenges/{challenge['id']}/writeup.docx?mode=submit")
    assert docx.status_code == 200
    assert len(Document(BytesIO(docx.content)).inline_shapes) == 1


def test_invalid_mode_does_not_start_work(scenario):
    client, challenge = scenario
    assert client.post(f"/challenges/{challenge['id']}/writeup", json={'mode': 'invalid'}).status_code == 422
    assert client.get(f"/challenges/{challenge['id']}/writeup?mode=both").status_code == 422


def test_rookie_only_record_remains_discoverable_when_submit_is_missing(scenario):
    client, challenge = scenario
    writeup.generate_and_store(challenge['id'], mode='rookie')
    body = client.get(f"/challenges/{challenge['id']}/writeup?mode=submit").json()
    assert body['status'] == 'missing'
    assert body['markdown'] == ''
    assert body['variants']['rookie']['mode'] == 'rookie'


def test_submit_only_does_not_turn_into_rookie_on_restart(scenario, monkeypatch):
    _, challenge = scenario
    writeup.generate_and_store(challenge['id'])
    path = db.current_db_path()
    monkeypatch.setattr(db, '_db_path', None)
    db.configure(path)
    assert writeup.get_stored_writeup(challenge['id'], mode='rookie') is None


def test_restart_marks_abandoned_generation_interrupted(scenario, monkeypatch):
    client, challenge = scenario
    writeup.generate_and_store(challenge['id'], mode='rookie')
    old = writeup.get_stored_writeup(challenge['id'], mode='rookie')['markdown']
    with db.get_conn() as conn:
        conn.execute("UPDATE challenge_writeup_versions SET status='generating' WHERE challenge_id=?", (challenge['id'],))
    path = db.current_db_path()
    monkeypatch.setattr(db, '_db_path', None)
    db.configure(path)
    status = client.get(f"/challenges/{challenge['id']}/writeup/status").json()
    assert status['status'] == 'idle'
    assert status['variants']['rookie']['status'] == 'error'
    assert status['variants']['rookie']['error']
    assert status['variants']['rookie']['markdown'] == old


def test_supplied_skills_are_preserved_byte_for_byte():
    # The application resources must contain all author rules, not a summary.
    skills = Path(writeup.__file__).parent / 'writeup_skills'
    for mode, name in [('submit','ctf-wp-writer'), ('rookie','ctf-wp-internal-rookie')]:
        raw = (skills / name / 'SKILL.md').read_text(encoding='utf-8')
        assert writeup.mode_system_prompt(mode).startswith(raw)
        assert len(raw) > 2000


def test_late_evidence_refreshes_active_job_before_cleanup(scenario, monkeypatch):
    client, challenge = scenario
    entered, release = threading.Event(), threading.Event()
    calls = []
    def generate(context, mode='submit'):
        calls.append(context)
        if len(calls) == 1:
            entered.set()
            assert release.wait(5)
        return context['solve_context']['flag_output'] or 'before evidence', '', 'fallback'
    monkeypatch.setattr(writeup, 'generate_markdown', generate)
    with db.get_conn() as conn:
        conn.execute("INSERT INTO challenge_flags(challenge_id,flag,result,created_at) VALUES (?,?,'correct','now')",
                     (challenge['id'], 'flag{late}'))
    assert writeup.start_generation(challenge['id'])
    assert entered.wait(5)
    response = client.post(f"/projects/{challenge['project_id']}/solve-evidence", json={
        'task_id':'late-task', 'task_type':'explore', 'flag_output':'actual flag{late} response',
    })
    assert response.status_code == 201
    release.set()
    deadline = time.monotonic() + 5
    while writeup.is_generating(challenge['id']) and time.monotonic() < deadline:
        time.sleep(0.01)
    assert not writeup.is_generating(challenge['id'])
    assert len(calls) == 2
    assert writeup.get_stored_writeup(challenge['id'])['markdown'] == 'actual flag{late} response'
    events = client.get('/events', params={'challenge_id':challenge['id']}).json()
    assert len([e for e in events if e['kind'] == 'container.cleanup_requested']) == 1


def test_late_evidence_refreshes_other_stored_variant_too(scenario, monkeypatch):
    client, challenge = scenario
    writeup.generate_and_store(challenge['id'], mode='both')
    entered, release = threading.Event(), threading.Event()
    calls = []
    def generate(context, mode='submit'):
        calls.append(mode)
        if len(calls) == 1:
            entered.set()
            assert release.wait(5)
        return context['solve_context']['flag_output'] or 'before evidence', '', 'fallback'
    monkeypatch.setattr(writeup, 'generate_markdown', generate)
    with db.get_conn() as conn:
        conn.execute("INSERT INTO challenge_flags(challenge_id,flag,result,created_at) VALUES (?,?,'correct','now')",
                     (challenge['id'], 'flag{late}'))
    writeup.start_generation(challenge['id'])
    assert entered.wait(5)
    assert client.post(f"/projects/{challenge['project_id']}/solve-evidence", json={
        'task_id':'late-task', 'task_type':'explore', 'flag_output':'new complete evidence',
    }).status_code == 201
    release.set()
    deadline = time.monotonic() + 5
    while writeup.is_generating(challenge['id']) and time.monotonic() < deadline:
        time.sleep(0.01)
    assert not writeup.is_generating(challenge['id'])
    assert 'rookie' in calls
    assert writeup.get_stored_writeup(challenge['id'], mode='rookie')['markdown'] == 'new complete evidence'


def test_one_variant_error_does_not_discard_other_variant(scenario, monkeypatch):
    client, challenge = scenario
    def generate(context, mode='submit'):
        if mode == 'submit':
            raise RuntimeError('submit unavailable')
        return 'rookie survives', '', 'fallback'
    monkeypatch.setattr(writeup, 'generate_markdown', generate)
    writeup.generate_and_store(challenge['id'], mode='both')
    body = client.get(f"/challenges/{challenge['id']}/writeup?mode=rookie").json()
    assert body['markdown'] == 'rookie survives'
    status = client.get(f"/challenges/{challenge['id']}/writeup/status").json()
    assert status['variants']['submit']['status'] == 'error'
    assert status['variants']['rookie']['status'] == 'ready'
    assert writeup.get_stored_writeup(challenge['id'])['markdown'] == 'rookie survives'


def test_fake_image_rejected_and_evidence_retries_are_idempotent(scenario):
    client, challenge = scenario
    endpoint = f"/projects/{challenge['project_id']}/solve-evidence"
    evidence = {'task_id':'retry', 'task_type':'explore', 'flag_output':'flag{retry}'}
    assert client.post(endpoint, json=evidence).json()['changed'] is True
    assert client.post(endpoint, json=evidence).json()['changed'] is False
    evidence['screenshots'] = [{'filename':'fake.png', 'stage':'flag', 'content_base64':base64.b64encode(b'<svg/>').decode()}]
    assert client.post(endpoint, json=evidence).status_code == 422
    malformed_png = b'\x89PNG\r\n\x1a\n' + struct.pack('>I', 0) + b'IEND' + struct.pack('>I', zlib.crc32(b'IEND'))
    evidence['screenshots'][0]['content_base64'] = base64.b64encode(malformed_png).decode()
    assert client.post(endpoint, json=evidence).status_code == 422


def test_context_prefers_confirmed_flag_evidence_over_later_unsuccessful_task(scenario):
    client, challenge = scenario
    endpoint = f"/projects/{challenge['project_id']}/solve-evidence"
    client.post(endpoint, json={'task_id':'winner', 'task_type':'explore',
        'exploit_code':'print("winning script")', 'flag_output':'response flag{confirmed}'})
    client.post(endpoint, json={'task_id':'later', 'task_type':'explore',
        'exploit_code':'print("unsuccessful script")', 'flag_output':'access denied'})
    with db.get_conn() as conn:
        conn.execute("INSERT INTO challenge_flags(challenge_id,flag,result,created_at) VALUES (?,?,'correct','now')",
                     (challenge['id'], 'flag{confirmed}'))
        row = conn.execute('SELECT * FROM challenges WHERE id=?', (challenge['id'],)).fetchone()
        context = writeup.gather_context(conn, row)['solve_context']
    assert context['final_exp_code'] == 'print("winning script")'
    assert context['flag_output'] == 'response flag{confirmed}'
