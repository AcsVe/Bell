"""Central (office) bell: groups, tones, weekly rings, player API, test ring, admin page."""
import io
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from app import create_app  # noqa: E402
from models import Stage  # noqa: E402


@pytest.fixture
def app(tmp_path):
    return create_app({'TESTING': True, 'SQLALCHEMY_DATABASE_URI': f'sqlite:///{tmp_path}/t.db'})


@pytest.fixture
def admin(app):
    c = app.test_client()
    assert c.post('/admin/login', data={'username': 'admin', 'password': 'admin'}).status_code == 302
    return c


def _seed(admin, app):
    """The school's ten bell programs (1+2, 3+4, 5+6, 7-9, 10-12 — normal and Tuesday) over three stages."""
    for n in ('Primary1-3', 'Primary 4-6', 'Secondary'):
        admin.post('/admin/stages/add', data={'name_ar': n})
    with app.app_context():
        ids = {s.name_ar: s.id for s in Stage.query.all()}
    admin.post('/admin/programs/seed', data={'g13': ids['Primary1-3'], 'g46': ids['Primary 4-6'], 'g712': ids['Secondary']})
    return ids


def test_groups_tones_and_week(admin, app):
    _seed(admin, app)
    import central
    with app.app_context():
        groups = central.groups()
        keys = [g['key'] for g in groups]
        assert keys and all(k.startswith('program:') for k in keys)        # every grade follows a program
        tones = central.effective_tones()
        # defaults: a different period tone per timing (up to the library size) and a break tone each
        cls = [tones[k]['class'] for k in keys]
        n_cls = len(central.CLASS_DEFAULTS)
        assert len(set(cls[:n_cls])) == min(n_cls, len(cls))
        assert all(tones[k]['break'] in central.BREAK_DEFAULTS for k in keys)
        week = central.week_rings()
        sunday = week[6]
        assert sunday and sunday == sorted(sunday, key=lambda s: s['t'])
        kinds = {r['kind'] for s in sunday for r in s['rings']}
        assert kinds == {'class', 'break'}
        # a break ring uses that group's break tone
        for s in sunday:
            for r in s['rings']:
                assert r['tone'] in (central.BREAK_DEFAULTS if r['kind'] == 'break' else central.CLASS_DEFAULTS)
        assert week[4] == [] and week[5] == []                              # Friday / Saturday: no school
        # same minute + same tone rings once, listing every group
        flat = [(s['t'], r['tone']) for s in sunday for r in s['rings']]
        assert len(flat) == len(set(flat))


def test_admin_page_save_and_silent(admin, app):
    _seed(admin, app)
    import central
    html = admin.get('/admin/central').get_data(as_text=True)
    assert 'الجرس المركزي' in html and 'class__program:' in html
    with app.app_context():
        g = central.groups()[0]['key']
        assert central.config()['tones'][g]                                 # defaults frozen on first view
    r = admin.post('/admin/central/save', data={'enabled': '1', 'volume': '70', f'class__{g}': 'air-4',
                                                f'break__{g}': central.SILENT, 'skip_dates': '2099-01-01\nbad\n2000-01-01'},
                   follow_redirects=True)
    body = r.get_data(as_text=True)
    assert 'تاريخ غير صحيح' in body
    with app.app_context():
        cfg = central.config()
        assert cfg['volume'] == 70 and cfg['skip_dates'] == ['2099-01-01']   # past dates dropped
        assert cfg['tones'][g] == {'class': 'air-4', 'break': central.SILENT, 'end': central.SILENT}
        week = central.week_rings()
        rings = [r for d in week.values() for s in d for r in s['rings']]
        assert not any(r['tone'] == central.SILENT for r in rings)
    for lang in ('ar', 'en'):
        admin.get(f'/lang/{lang}')
        assert admin.get('/admin/central').status_code == 200


def test_player_api_key_version_and_test_ring(admin, app):
    _seed(admin, app)
    c = app.test_client()
    assert c.get('/api/central/schedule').status_code == 401
    admin.post('/admin/central/key')
    html = admin.get('/admin/central').get_data(as_text=True)
    import re
    key = re.search(r'user-select:all">([^<]+)<', html).group(1)
    assert 'user-select:all' not in admin.get('/admin/central').get_data(as_text=True)   # shown once
    h = {'X-Bell-Key': key}
    body = c.get('/api/central/schedule', headers=h).get_json()
    assert body['enabled'] and body['tz'] == 'Asia/Amman' and body['days']['6']
    for t in body['tones'].values():
        assert c.get(t['url']).status_code == 200                           # every tone downloadable
    v = body['version']
    assert c.get(f'/api/central/schedule?v={v}', headers=h).get_json() == {'unchanged': True, 'version': v}
    # status + test ring through poll
    p = c.post('/api/central/poll', headers=h, json={'host': 'OFFICE-PC', 'version': v, 'player': '1.0',
                                                      'clock_drift': 2, 'cached': True}).get_json()
    assert p['version'] == v and p['test'] is None
    admin.post('/admin/central/test', data={'tone': 'air-2'})
    p = c.post('/api/central/poll', headers=h, json={'host': 'OFFICE-PC'}).get_json()
    assert p['test']['tone'] == 'air-2' and p['test']['url'].endswith('air-2.wav')
    html = admin.get('/admin/central').get_data(as_text=True)
    assert 'متصل ويعمل' in html and 'dev-chip on' in html
    assert 'OFFICE-PC' not in html                                       # no technical details on the page
    # changing the bell changes the version the player sees
    admin.post('/admin/central/save', data={'volume': '50'})
    assert c.post('/api/central/poll', headers=h, json={}).get_json()['version'] != v
    # a new key stops the old one
    admin.post('/admin/central/key')
    assert c.get('/api/central/schedule', headers=h).status_code == 401


def test_uploaded_tone(admin, app):
    _seed(admin, app)
    import central
    wav = open(os.path.join(os.path.dirname(os.path.dirname(__file__)), 'static', 'sounds', 'central', 'air-1.wav'), 'rb').read()
    r = admin.post('/admin/central/upload', data={'tone': (io.BytesIO(wav), 'school.wav', 'audio/wav')},
                   content_type='multipart/form-data', follow_redirects=True)
    assert 'رُفعت النغمة' in r.get_data(as_text=True)
    assert 'رُفعت' not in admin.post('/admin/central/upload', data={'tone': (io.BytesIO(b'x'), 'x.txt', 'text/plain')},
                                     content_type='multipart/form-data', follow_redirects=True).get_data(as_text=True)
    with app.app_context():
        m = central.uploaded_tones()[0]
        g = central.groups()[0]['key']
    admin.post('/admin/central/save', data={f'class__{g}': f'media:{m.id}'})
    with app.app_context():
        body = central.player_payload()
        assert f'media:{m.id}' in body['tones'] and body['tones'][f'media:{m.id}']['url'].startswith('/media/')
    admin.post(f'/admin/central/tone/{m.id}/delete')
    with app.app_context():
        assert not central.uploaded_tones()
        assert central.effective_tones()[g]['class'] in central.CLASS_DEFAULTS    # back to a default


def test_stage_without_program_and_inactive_stage(admin, app):
    import central
    admin.post('/admin/stages/add', data={'name_ar': 'الروضة'})
    with app.app_context():
        sid = Stage.query.one().id
    for kind, dur in [('class', 40), ('break', 15), ('class', 40)]:
        admin.post(f'/admin/stages/{sid}/periods/add', data={'kind': kind, 'duration': dur})
    with app.app_context():
        assert [g['key'] for g in central.groups()] == [f'stage:{sid}']
        assert [s['t'] for s in central.week_rings()[6]] == ['08:00', '08:40', '08:55']
        Stage.query.get(sid).active = False
        from models import db
        db.session.commit()
        assert central.groups() == [] and central.week_rings()[6] == []


def test_import_render_copies_everything(tmp_path):
    """ops/import_render.py from an old database file keeps ids and codes."""
    import subprocess
    root = os.path.dirname(os.path.dirname(__file__))
    old = tmp_path / 'old.db'
    a = create_app({'TESTING': True, 'SQLALCHEMY_DATABASE_URI': f'sqlite:///{old}'})
    c = a.test_client()
    c.post('/admin/login', data={'username': 'admin', 'password': 'admin'})
    _seed(c, a)
    c.post('/admin/teachers/add', data={'names': 'منى'})
    from models import Teacher
    with a.app_context():
        code = Teacher.query.one().code
    env = dict(os.environ, DATA_DIR=str(tmp_path / 'data'), DATABASE_URL='')
    env.pop('DATABASE_URL')
    r = subprocess.run([sys.executable, os.path.join(root, 'ops', 'import_render.py'), str(old), '--yes'],
                       capture_output=True, text=True, env=env, cwd=root)
    assert r.returncode == 0, r.stdout + r.stderr
    import sqlite3
    con = sqlite3.connect(tmp_path / 'data' / 'bell.db')
    assert con.execute('select code from teachers').fetchone()[0] == code
    assert con.execute('select count(*) from bell_programs').fetchone()[0] == 10


def test_export_all_then_import(tmp_path):
    """Settings → «تحميل كل البيانات» on the old server, then import_render.py with that file on the PC."""
    import subprocess
    import sqlite3
    root = os.path.dirname(os.path.dirname(__file__))
    a = create_app({'TESTING': True, 'SQLALCHEMY_DATABASE_URI': f'sqlite:///{tmp_path}/old.db'})
    c = a.test_client()
    assert c.get('/admin/export/all').status_code == 302                 # admins only
    c.post('/admin/login', data={'username': 'admin', 'password': 'admin'})
    _seed(c, a)
    c.post('/admin/teachers/add', data={'names': 'منى\nسارة'})
    assert 'تحميل قاعدة البيانات' in c.get('/admin/settings').get_data(as_text=True)
    r = c.get('/admin/export/all')
    assert r.status_code == 200 and 'bell-export-' in r.headers['Content-Disposition']
    f = tmp_path / 'export.db'
    f.write_bytes(r.data)
    from models import Teacher
    with a.app_context():
        codes = sorted(t.code for t in Teacher.query.all())
    env = {k: v for k, v in os.environ.items() if k != 'DATABASE_URL'}
    env['DATA_DIR'] = str(tmp_path / 'data')
    p = subprocess.run([sys.executable, os.path.join(root, 'ops', 'import_render.py'), str(f), '--yes'],
                       capture_output=True, text=True, env=env, cwd=root)
    assert p.returncode == 0, p.stdout + p.stderr
    con = sqlite3.connect(tmp_path / 'data' / 'bell.db')
    assert sorted(x for (x,) in con.execute('select code from teachers')) == codes
    assert con.execute('select count(*) from bell_programs').fetchone()[0] == 10


def test_page_shield(tmp_path):
    """Full HTML pages are sent encoded with the F12 / view-source guard; JSON and files are untouched."""
    a = create_app({'TESTING': True, 'PAGE_SHIELD': True, 'SQLALCHEMY_DATABASE_URI': f'sqlite:///{tmp_path}/s.db'})
    c = a.test_client()
    r = c.get('/admin/login')
    body = r.get_data(as_text=True)
    assert r.status_code == 200 and 'admin' not in body.split('<script>')[0] and 'debugger' in body
    assert 'كلمة' not in body and r.headers['Cache-Control'] == 'no-store'
    app_page = c.get('/login').get_data(as_text=True)
    assert 'TextDecoder' in app_page and 'debugger' not in app_page          # no devtools wipe on classroom screens
    assert c.get('/healthz').get_data(as_text=True) == 'ok'
    assert c.get('/api/central/schedule').is_json


def _key_from(html, pid):
    import re
    m = re.search(r'user-select:all">([^<]+)<', html)
    return m.group(1) if m else None


def test_multiple_bell_devices(admin, app):
    """Two buildings: each device has its own key, rings only for its timings, own volume and test ring."""
    _seed(admin, app)
    import central
    c = app.test_client()
    with app.app_context():
        keys = [g['key'] for g in central.groups()]
    admin.post('/admin/central/players/add', data={'name': 'المبنى الأول'})
    k1 = _key_from(admin.get('/admin/central').get_data(as_text=True), 'p1')
    admin.post('/admin/central/players/add', data={'name': 'المبنى الثاني'})
    k2 = _key_from(admin.get('/admin/central').get_data(as_text=True), 'p2')
    assert k1 and k2 and k1 != k2
    # building 2: only the first timing, volume 60
    admin.post('/admin/central/players/p2/save', data={'name': 'المبنى الثاني', 'groups': [keys[0]], 'volume': '60'})
    b1 = c.get('/api/central/schedule', headers={'X-Bell-Key': k1}).get_json()
    b2 = c.get('/api/central/schedule', headers={'X-Bell-Key': k2}).get_json()
    n1 = sum(len(d) for d in b1['days'].values())
    n2 = sum(len(d) for d in b2['days'].values())
    assert 0 < n2 < n1 and b2['volume'] == 60 and b1['volume'] == 100 and b1['version'] != b2['version']
    with app.app_context():
        only = central.week_rings(only={keys[0]})
        names = {r['groups'][0] for d in only.values() for s in d for r in s['rings']}
        assert names == {central.groups()[0]['ar']}
    # status per device
    c.post('/api/central/poll', headers={'X-Bell-Key': k1}, json={'host': 'PC-A'})
    c.post('/api/central/poll', headers={'X-Bell-Key': k2}, json={'host': 'PC-B'})
    html = admin.get('/admin/central').get_data(as_text=True)
    assert html.count('dev-chip on') == 2 and 'المبنى الأول' in html and 'المبنى الثاني' in html and 'PC-A' not in html
    # test ring for building 2 only
    admin.post('/admin/central/test', data={'tone': 'kids-3', 'player': 'p2'})
    assert c.post('/api/central/poll', headers={'X-Bell-Key': k1}, json={}).get_json()['test'] is None
    assert c.post('/api/central/poll', headers={'X-Bell-Key': k2}, json={}).get_json()['test']['tone'] == 'kids-3'
    admin.post('/admin/central/test', data={'tone': 'air-1', 'player': 'all'})
    assert c.post('/api/central/poll', headers={'X-Bell-Key': k1}, json={}).get_json()['test']['tone'] == 'air-1'
    # a new key for building 1 does not stop building 2
    admin.post('/admin/central/key', data={'player': 'p1'})
    assert c.get('/api/central/schedule', headers={'X-Bell-Key': k1}).status_code == 401
    assert c.get('/api/central/schedule', headers={'X-Bell-Key': k2}).status_code == 200
    # removing a device stops its key
    admin.post('/admin/central/players/p2/delete')
    assert c.get('/api/central/schedule', headers={'X-Bell-Key': k2}).status_code == 401


def test_old_single_key_becomes_a_device(admin, app):
    """A school that set up the single office player before keeps working (same key, status moved)."""
    _seed(admin, app)
    import central
    from models import AppSetting, db
    with app.app_context():
        AppSetting.set('central_key_hash', central._h('OLDKEY'))
        AppSetting.set('central_player', '{"host": "OFFICE", "seen": "2000-01-01T00:00:00Z"}')
        db.session.commit()
    c = app.test_client()
    assert c.get('/api/central/schedule', headers={'X-Bell-Key': 'OLDKEY'}).status_code == 200
    with app.app_context():
        assert list(central.players()) == ['p1'] and central.players()['p1']['name'] == 'جهاز المكتب'
        assert central.status('p1')['host'] == 'OFFICE'


def test_kids_tones(admin, app):
    import central
    kids = [k for k in central.CENTRAL_TONES if k.startswith('kids-')]
    assert len(kids) == 8
    c = app.test_client()
    for k in kids:
        r = c.get(central.tone_url(k))
        assert r.status_code == 200 and r.data[:4] == b'RIFF'
    html = admin.get('/admin/central').get_data(as_text=True)
    assert 'صندوق الموسيقى' in html and 'كوكو' in html


def test_test_ring_on_chosen_devices(admin, app):
    _seed(admin, app)
    c = app.test_client()
    keys = {}
    for n in ('A', 'B', 'C'):
        admin.post('/admin/central/players/add', data={'name': n})
        keys[n] = _key_from(admin.get('/admin/central').get_data(as_text=True), None)
    html = admin.get('/admin/central').get_data(as_text=True)
    assert 'name="players" value="p1"' in html and 'data-all-devices' in html
    admin.post('/admin/central/test', data={'tone': 'kids-1', 'devsel': '1', 'players': ['p1', 'p3']})
    got = {n: c.post('/api/central/poll', headers={'X-Bell-Key': k}, json={}).get_json()['test'] for n, k in keys.items()}
    assert got['A']['tone'] == 'kids-1' and got['C']['tone'] == 'kids-1' and got['B'] is None
    r = admin.post('/admin/central/test', data={'tone': 'kids-2', 'devsel': '1'}, follow_redirects=True)
    assert 'اختر جهازاً واحداً على الأقل' in r.get_data(as_text=True)
    admin.post('/admin/central/test', data={'tone': 'kids-2', 'devsel': '1', 'players': ['p1', 'p2', 'p3']})
    assert all(c.post('/api/central/poll', headers={'X-Bell-Key': k}, json={}).get_json()['test']['tone'] == 'kids-2' for k in keys.values())


def test_device_page_and_bluetooth_endpoints(admin, app):
    _seed(admin, app)
    admin.post('/admin/central/players/add', data={'name': 'Box'})
    html = admin.get('/admin/central/device').get_data(as_text=True)
    assert 'Bluetooth' in html and 'option value="p1"' in html
    p = admin.get('/admin/central/players/p1/payload.json').get_json()
    assert p['days']['6'] and p['tz_offset_min'] == 180 and p['server_ms'] > 0 and p['version']
    k = admin.post('/admin/central/players/p1/newkey.json').get_json()['key']
    c = app.test_client()
    assert c.get('/api/central/schedule', headers={'X-Bell-Key': k}).status_code == 200
    assert admin.post('/admin/central/players/p1/ble_status', json={'host': 'BELL-ABC123', 'license': 'PERMANENT',
                                                                      'fingerprint': 'ABCDEF0123456789'}).get_json()['ok']
    html = admin.get('/admin/central').get_data(as_text=True)
    assert 'متصل ويعمل' in html and 'central/device' in html and 'BELL-ABC123' not in html
    assert admin.get('/admin/central/players/zz/payload.json').status_code == 404
    assert app.test_client().get('/admin/central/players/p1/payload.json').status_code == 302   # admins only


def test_insert_period_in_the_middle(admin, app):
    """Add a class/break anywhere (not only at the end) — stage periods, their day overrides, and bell programs."""
    from models import Stage, Period, StageDayPeriodTime, BellProgram, db
    admin.post('/admin/stages/add', data={'name_ar': 'S'})
    with app.app_context():
        sid = Stage.query.one().id
    for kind, dur in [('class', 40), ('class', 40), ('class', 40)]:
        admin.post(f'/admin/stages/{sid}/periods/add', data={'kind': kind, 'duration': dur})
    # a Thursday override (10 min shorter periods) before inserting
    with app.app_context():
        nums = [p.number for p in Stage.query.get(sid).periods]
    admin.post(f'/admin/stages/{sid}/day-times', data={'weekday': 3, 'day_start': '08:00', **{f'n{n}_dur': 30 for n in nums}})
    with app.app_context():
        second = Stage.query.get(sid).periods[1]
        sec_id = second.id
    assert 'name="before"' in admin.get(f'/admin/stages/{sid}').get_data(as_text=True)
    admin.post(f'/admin/stages/{sid}/periods/add', data={'kind': 'break', 'duration': 15, 'before': sec_id})
    with app.app_context():
        ps = Stage.query.get(sid).periods
        assert [(p.kind, p.start_time, p.end_time) for p in ps] == [
            ('class', '08:00', '08:40'), ('break', '08:40', '08:55'), ('class', '08:55', '09:35'), ('class', '09:35', '10:15')]
        ov = sorted(StageDayPeriodTime.query.filter_by(stage_id=sid, weekday=3).all(), key=lambda r: r.start_time)
        assert [(r.start_time, r.end_time) for r in ov] == [('08:00', '08:30'), ('08:30', '08:45'), ('08:45', '09:15'), ('09:15', '09:45')]
        assert [r.period_number for r in ov] == [p.number for p in ps]
    # bell program
    admin.post('/admin/programs/add', data={'name': 'P'})
    with app.app_context():
        pid = BellProgram.query.filter_by(name='P').one().id
    for kind, dur in [('class', 45), ('class', 45)]:
        admin.post(f'/admin/programs/{pid}/periods/add', data={'kind': kind, 'duration': dur, 'day_start': '07:30'})
    with app.app_context():
        first = BellProgram.query.get(pid).periods[0].id
    admin.post(f'/admin/programs/{pid}/periods/add', data={'kind': 'break', 'duration': 10, 'before': first})
    with app.app_context():
        ps = BellProgram.query.get(pid).periods
        assert [(p.number, p.kind, p.start_time, p.end_time) for p in ps] == [
            (1, 'break', '07:30', '07:40'), (2, 'class', '07:40', '08:25'), (3, 'class', '08:25', '09:10')]
    assert 'name="before"' in admin.get(f'/admin/programs/{pid}').get_data(as_text=True)


def test_custom_rings_name_and_time(admin, app):
    """Rings with your own name and time, any days, any tone, chosen devices — not tied to periods."""
    _seed(admin, app)
    import central
    c = app.test_client()
    admin.post('/admin/central/players/add', data={'name': 'A'})
    ka = _key_from(admin.get('/admin/central').get_data(as_text=True), None)
    admin.post('/admin/central/players/add', data={'name': 'B'})
    kb = _key_from(admin.get('/admin/central').get_data(as_text=True), None)
    r = admin.post('/admin/central/custom/add', data={'name': 'طابور الصباح', 't': '07:35', 'days': ['6', '0'], 'tone': 'kids-1',
                                                      'devices': ['p1'], 'enabled': '1'}, follow_redirects=True)
    assert 'أُضيف' in r.get_data(as_text=True)
    admin.post('/admin/central/custom/add', data={'name': 'نهاية الدوام', 't': '13:47', 'days': ['3'], 'tone': 'air-1',
                                                  'all_devices': '1', 'enabled': '1'})
    bad = admin.post('/admin/central/custom/add', data={'name': 'x', 't': '25:00', 'days': ['1'], 'tone': 'kids-1'}, follow_redirects=True)
    assert 'وقتاً صحيحاً' in bad.get_data(as_text=True)
    with app.app_context():
        wk = central.week_rings()
        sun = {s['t']: s for s in wk[6]}
        assert sun['07:35']['rings'][0] == {'tone': 'kids-1', 'kind': 'custom', 'groups': ['طابور الصباح'], 'label': 'طابور الصباح'}
        assert '07:35' not in {s['t'] for s in wk[1]}
        assert '13:47' in {s['t'] for s in wk[3]}
    a = c.get('/api/central/schedule', headers={'X-Bell-Key': ka}).get_json()
    b = c.get('/api/central/schedule', headers={'X-Bell-Key': kb}).get_json()
    assert '07:35' in {s['t'] for s in a['days']['6']} and '07:35' not in {s['t'] for s in b['days']['6']}
    assert '13:47' in {s['t'] for s in b['days']['3']} and 'kids-1' in a['tones']
    html = admin.get('/admin/central').get_data(as_text=True)
    assert 'طابور الصباح' in html and 'custom-tab' in html
    # edit (switch off) and delete
    with app.app_context():
        cid = [x for x in central.custom_rings() if x['t'] == '07:35'][0]['id']
    admin.post(f'/admin/central/custom/{cid}/save', data={'name': 'طابور الصباح', 't': '07:40', 'days': ['6'], 'tone': 'kids-1', 'all_devices': '1'})
    with app.app_context():
        x = [x for x in central.custom_rings() if x['id'] == cid][0]
        assert x['t'] == '07:40' and x['enabled'] is False
        assert '07:40' not in {s['t'] for s in central.week_rings()[6]}
    admin.post(f'/admin/central/custom/{cid}/delete')
    with app.app_context():
        assert len(central.custom_rings()) == 1


def test_switch_timings_and_single_periods_off(admin, app):
    _seed(admin, app)
    import central
    with app.app_context():
        groups = central.groups()
        gs = [g['key'] for g in groups]
        g0 = gs[0]
        sunday_names = {n for s in central.week_rings()[6] for r in s['rings'] for n in r['groups']}
        g1 = next(g['key'] for g in groups[1:] if g['ar'] in sunday_names)
        g1_name = next(g['ar'] for g in groups if g['key'] == g1)
        ps = central.group_periods(g1)
        before = central.week_rings()
        n_before = sum(len(s['rings']) for d in before.values() for s in d)
    html = admin.get('/admin/central').get_data(as_text=True)
    assert f'name="on__{g0}"' in html and f'name="on__{ps[0]["key"]}"' in html
    # switch off the whole first timing and the first period of the second timing
    data = {'enabled': '1', 'switches': '1', 'grp_seen': gs, 'per_seen': [p['key'] for p in ps]}
    for g in gs[1:]:
        data['on__' + g] = '1'
    for p in ps[1:]:
        data['on__' + p['key']] = '1'
    admin.post('/admin/central/save', data=data)
    with app.app_context():
        cfg = central.config()
        assert cfg['off_groups'] == [g0] and cfg['off_periods'] == [ps[0]['key']]
        wk = central.week_rings()
        names0 = {central.groups()[0]['ar']}
        assert not any(set(r['groups']) & names0 and len(r['groups']) == 1 for d in wk.values() for s in d for r in s['rings'])
        sun_g1 = [s['t'] for s in wk[6] for r in s['rings'] if g1_name in r['groups']]
        assert ps[0]['t'] not in sun_g1 and ps[1]['t'] in sun_g1
        assert sum(len(s['rings']) for d in wk.values() for s in d) < n_before
    # saving tones without the switch block keeps the switches
    admin.post('/admin/central/save', data={'enabled': '1', 'volume': '80'})
    with app.app_context():
        assert central.config()['off_groups'] == [g0]
    # everything back on
    admin.post('/admin/central/save', data={'enabled': '1', 'switches': '1', 'grp_seen': gs, **{'on__' + g: '1' for g in gs}})
    with app.app_context():
        assert central.config()['off_groups'] == [] and central.config()['off_periods'] == []


def test_remove_tones_from_the_library(admin, app):
    _seed(admin, app)
    import central
    with app.app_context():
        used = central.effective_tones()[central.groups()[0]['key']]['class']
        unused = next(k for k in central.CENTRAL_TONES if not central.tone_uses(k))
    r = admin.post(f'/admin/central/tone/{used}/hide', follow_redirects=True).get_data(as_text=True)
    assert 'مستخدمة في' in r
    r = admin.post(f'/admin/central/tone/{unused}/hide', follow_redirects=True).get_data(as_text=True)
    assert 'حُذفت النغمة من المكتبة' in r and 'النغمات المحذوفة' in r
    with app.app_context():
        assert unused not in central.library_keys() and unused in central.config()['hidden_tones']
    html = admin.get('/admin/central').get_data(as_text=True)
    assert f'<option value="{unused}"' not in html and f'tone/{unused}/restore' in html
    admin.post(f'/admin/central/tone/{unused}/restore')
    with app.app_context():
        assert unused in central.library_keys()


def test_off_calendar_events_reach_the_devices(admin, app):
    """Calendar of days without the bell: periods, specific days, monthly/yearly repeat, per-device events,
    bulk enable/disable/delete — all delivered to the devices as plain skip_dates."""
    from datetime import date
    import central
    _seed(admin, app)
    admin.post('/admin/central/players/add', data={'name': 'المبنى أ'})
    admin.post('/admin/central/players/add', data={'name': 'المبنى ب'})
    # the old «one date per line» list becomes one event
    with app.app_context():
        cfg = central.config()
        cfg['skip_dates'] = ['2099-01-05']
        central.save_config(cfg)
        central.db.session.commit()
        evs = central.off_events()
        central.db.session.commit()
        assert [e['dates'] for e in evs] == [['2099-01-05']] and central.config()['skip_dates'] == []
        pids = sorted(central.players())
    r = admin.post('/admin/central/off/add', data={'name': 'عطلة الشتاء', 'kind': 'range', 'from': '2099-01-10',
                                                   'to': '2099-01-12', 'repeat': 'none', 'enabled': '1',
                                                   'all_devices': '1'}, follow_redirects=True)
    assert 'عطلة الشتاء' in r.get_data(as_text=True)
    admin.post('/admin/central/off/add', data={'name': 'اجتماع شهري', 'kind': 'dates', 'dates': '2099-01-31',
                                               'repeat': 'monthly', 'until': '2099-04-30', 'enabled': '1',
                                               'devices': [pids[-1]]})
    r = admin.post('/admin/central/off/add', data={'name': 'خطأ', 'kind': 'range', 'from': '2099-02-10',
                                                   'to': '2099-02-01', 'enabled': '1'}, follow_redirects=True)
    assert 'قبل البداية' in r.get_data(as_text=True)
    with app.app_context():
        start = date(2099, 1, 1)
        everyone = central.off_dates(pids[0], start=start)
        building_b = central.off_dates(pids[-1], start=start)
        assert set(everyone) == {'2099-01-05', '2099-01-10', '2099-01-11', '2099-01-12'}
        assert {'2099-01-31', '2099-02-28', '2099-03-31', '2099-04-30'} <= set(building_b)
        assert '2099-05-31' not in building_b                               # «until» respected
        monthly = next(e for e in central.off_events() if e['name'] == 'اجتماع شهري')
        assert central.event_dates({'kind': 'range', 'from': '2099-03-01', 'to': '2099-03-02', 'repeat': 'yearly'},
                                   date(2099, 1, 1), date(2101, 12, 31)) == {
            date(2099, 3, 1), date(2099, 3, 2), date(2100, 3, 1), date(2100, 3, 2), date(2101, 3, 1), date(2101, 3, 2)}
    # disabled events stop counting; delete removes them
    admin.post('/admin/central/off/bulk', data={'action': 'disable', 'ids': [monthly['id']]})
    with app.app_context():
        assert not set(central.off_dates(pids[-1], start=date(2099, 1, 1))) & {'2099-01-31'}
    admin.post('/admin/central/off/bulk', data={'action': 'delete', 'ids': [monthly['id']]})
    with app.app_context():
        assert all(e['name'] != 'اجتماع شهري' for e in central.off_events())
    html = admin.get('/admin/central').get_data(as_text=True)
    assert 'offcal' in html and 'عطلة الشتاء' in html and 'data-off-edit' in html


def test_traditional_tones_removed_for_good(admin, app):
    import central
    import os
    gone = ('class-1', 'class-2', 'class-3', 'class-4', 'class-5', 'class-6', 'class-8', 'break-3', 'break-5', 'break-6')
    for k in gone:
        with app.app_context():
            assert k not in central.CENTRAL_TONES and k not in central.all_tone_keys()
        assert not os.path.exists(os.path.join(app.root_path, 'static', 'sounds', 'central', f'{k}.wav'))
    assert set(central.RETIRED_TONES) == set(gone) and all(v in central.CENTRAL_TONES for v in central.RETIRED_TONES.values())
    with app.app_context():
        # a custom ring and a group that still point at a removed tone use its replacement
        central.save_custom_rings([{'id': 'a1', 'name': 'x', 't': '10:00', 'days': [0], 'tone': 'class-8', 'enabled': True, 'devices': None}])
        assert central.custom_rings()[0]['tone'] == 'air-3'
        cfg = central.config()
        cfg['tones'] = {'program:1': {'class': 'class-1', 'break': 'break-5'}}
        central.save_config(cfg)
        assert central.effective_tones(cfg, [{'key': 'program:1'}])['program:1'] == {'class': 'air-2', 'break': 'break-1', 'end': central.SILENT}


def test_announcement_chimes_are_in_the_library(admin, app):
    import central
    import os
    keys = [k for k in central.CENTRAL_TONES if k.startswith('air-')]
    assert len(keys) >= 6
    with app.app_context():
        for k in keys:
            assert os.path.isfile(os.path.join(app.root_path, 'static', 'sounds', 'central', f'{k}.wav'))
            assert k in central.library_keys() and central.CENTRAL_TONES[k][0] and central.CENTRAL_TONES[k][1]
    assert all(k in central.CENTRAL_TONES for k in central.CLASS_DEFAULTS + central.BREAK_DEFAULTS + [central.END_DEFAULT])


def test_repeat_plays_the_tone_several_times(admin, app):
    import io
    import wave
    import central
    assert central.rep_key('air-1', 1) == 'air-1' and central.rep_key('air-1', 3) == 'air-1@x3'
    assert central.split_key('air-1@x3') == ('air-1', 3) and central.split_key('air-1') == ('air-1', 1)
    assert central.rep_key('air-1', 99) == 'air-1@x5' and central.clamp_repeat('x') == 1
    single = admin.get('/static/sounds/central/air-1.wav').data
    r = admin.get('/media/tone/air-1/3.wav')
    assert r.status_code == 200 and r.mimetype == 'audio/wav'
    dur = lambda b: (lambda w: w.getnframes() / w.getframerate())(wave.open(io.BytesIO(b)))
    assert dur(r.data) > dur(single) * 3                      # three plays plus the pauses between them
    assert admin.get('/media/tone/air-1/1.wav').status_code == 404
    assert admin.get('/media/tone/air-1/9.wav').status_code == 404
    assert admin.get('/media/tone/nope/2.wav').status_code == 404
    with app.app_context():
        assert central.tone_url('air-1@x3') == '/media/tone/air-1/3.wav' and central.tone_name('air-1@x3', 'en').endswith('×3')


def test_repeat_setting_reaches_the_schedule(admin, app):
    import central
    _seed(admin, app)
    with app.app_context():
        gk = central.groups()[0]['key']
    admin.post('/admin/central/save', data={'rep_seen': '1', f'rep_class__{gk}': '3', f'rep_break__{gk}': '2',
                                            f'end__{gk}': 'air-3', f'rep_end__{gk}': '4'})
    admin.post('/admin/central/custom/add', data={'name': 'تنبيه', 't': '11:11', 'days': ['0'], 'tone': 'kids-1', 'repeat': '5',
                                                  'all_devices': '1', 'enabled': '1'})
    with app.app_context():
        assert central.config()['repeats'][gk] == {'class': 3, 'break': 2, 'end': 4}
        wk = central.week_rings()
        tones = {r['tone'] for day in wk.values() for slot in day for r in slot['rings']}
        assert any(t.endswith('@x3') for t in tones) and any(t.endswith('@x2') for t in tones)
        assert 'air-3@x4' in tones and 'kids-1@x5' in tones
        body = central.player_payload()
        assert body['tones']['kids-1@x5']['url'] == '/media/tone/kids-1/5.wav'
        # every ring's tone has a download address the device can fetch
        assert all(r['tone'] in body['tones'] for day in body['days'].values() for slot in day for r in slot['rings'])


def test_central_page_survives_an_unreadable_computer_name(admin, app, monkeypatch):
    """حاسوب باسم عربي أو غير مقروء يُسقط socket.gethostbyname_ex بـ UnicodeError: الصفحة لا تتعطل (كانت 500 في نسخة سطح المكتب)."""
    import socket
    import central

    def boom(*a, **k):
        raise UnicodeError('bad host name')
    monkeypatch.setattr(socket, 'gethostbyname_ex', boom)
    monkeypatch.setattr(socket, 'gethostname', lambda: 'حاسوب-المكتب')
    assert central.lan_urls() is not None
    r = admin.get('/admin/central')
    assert r.status_code == 200
    with app.app_context():                                              # حالة جهاز بقيمة وقت تالفة لا تُسقط الصفحة أيضاً
        from models import AppSetting
        AppSetting.set('central_st:p1', '{"seen": "not a date"}')
        assert central.status('p1').get('seen') is None
    assert admin.get('/admin/central').status_code == 200


def test_custom_ring_saved_before_the_repeat_option_still_renders(admin, app):
    """رنّة مخصصة قديمة بلا حقل repeat أسقطت صفحة الجرس المركزي (UndefinedError) في نسخة سطح المكتب."""
    import central
    from models import db
    _seed(admin, app)
    with app.app_context():
        central.save_custom_rings([{'id': 'old1', 'name': 'طابور الصباح', 't': '07:30', 'days': [0, 1], 'tone': 'kids-1',
                                   'enabled': True, 'devices': None}])               # كما كانت تُحفظ قبل التكرار
        db.session.commit()
        assert central.custom_rings()[0]['repeat'] == 1
    r = admin.get('/admin/central')
    assert r.status_code == 200 and 'طابور الصباح' in r.get_data(as_text=True)
    with app.app_context():
        wk = central.week_rings()
        assert any(rg['tone'] == 'kids-1' for day in wk.values() for slot in day for rg in slot['rings'])


def test_quick_on_off_card(admin, app):
    _seed(admin, app)
    import central
    with app.app_context():
        keys = [g['key'] for g in central.groups()]
    admin.post('/admin/central/quick', data={'enabled': '1', f'on__{keys[0]}': '1'})
    with app.app_context():
        cfg = central.config()
        assert cfg['enabled'] and cfg['off_groups'] == sorted(keys[1:])
    admin.post('/admin/central/quick', data={})
    with app.app_context():
        assert not central.config()['enabled']
    assert 'quick-card' in admin.get('/admin/central').get_data(as_text=True)


def test_ring_tied_to_a_deleted_device_still_plays(admin, app):
    import central
    from models import db
    with app.app_context():
        pid, key = central.add_player('This PC')
        db.session.commit()
        central.save_custom_rings([
            {'id': 'o1', 'name': 'orphan', 't': '08:30', 'days': [0], 'tone': 'air-1', 'enabled': True, 'devices': ['p99']},
            {'id': 'o2', 'name': 'mine', 't': '09:30', 'days': [0], 'tone': 'air-1', 'enabled': True, 'devices': [pid]}])
        db.session.commit()
        slots = [s['t'] for s in central.player_payload(pid)['days']['0']]
        assert slots == ['08:30', '09:30']
