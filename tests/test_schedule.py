"""صفحة «الجدول»: تُعرض الأقسام الثلاثة، وتحفظ عبر المسارات القائمة وتعود إليها، وترفض الروابط الخارجية."""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from app import create_app  # noqa: E402
from tests.test_central import _seed  # noqa: E402


@pytest.fixture
def env(tmp_path):
    app = create_app({'TESTING': True, 'SQLALCHEMY_DATABASE_URI': f'sqlite:///{tmp_path}/s.db'})
    admin = app.test_client()
    admin.post('/admin/login', data={'username': 'admin', 'password': 'admin'})
    _seed(admin, app)
    return app, admin


def test_page_renders_and_requires_login(env):
    app, admin = env
    r = admin.get('/admin/schedule')
    assert r.status_code == 200
    html = r.get_data(as_text=True)
    assert 'data-pane="usual"' in html and 'data-pane="special"' in html and 'data-pane="offs"' in html
    assert app.test_client().get('/admin/schedule').status_code in (301, 302)


def test_ring_add_edit_bulk_return_to_schedule(env):
    app, admin = env
    from central import all_tone_keys, custom_rings
    with app.app_context():
        tone = all_tone_keys()[0]
    r = admin.post('/admin/central/custom/add', data={'name': 'طابور', 't': '07:30', 'days': ['0', '1'], 'tone': tone,
                                                      'enabled': '1', 'all_devices': '1', 'next': '/admin/schedule#usual'})
    assert r.status_code == 302 and r.headers['Location'].startswith('/admin/schedule')
    with app.app_context():
        cid = custom_rings()[0]['id']
    assert 'طابور' in admin.get('/admin/schedule').get_data(as_text=True)
    r = admin.post('/admin/central/custom/bulk', data={'action': 'disable', 'ids': [cid], 'next': '/admin/schedule#usual'})
    assert r.headers['Location'].startswith('/admin/schedule')
    with app.app_context():
        assert custom_rings()[0]['enabled'] is False
    admin.post('/admin/central/custom/bulk', data={'action': 'delete', 'ids': [cid]})
    with app.app_context():
        assert custom_rings() == []


def test_next_rejects_external_links(env):
    _app, admin = env
    for bad in ('https://evil.example/x', '//evil.example', '/admin/schedule//evil', 'javascript:1'):
        r = admin.post('/admin/central/custom/bulk', data={'action': 'delete', 'ids': ['x'], 'next': bad})
        assert r.headers['Location'].startswith('/admin/central')


def test_calendar_and_off_save_from_schedule(env):
    app, admin = env
    import bell_calendar
    import central
    r = admin.post('/admin/calendar/save', data={'name': 'رمضان', 'from': '2027-03-01', 'to': '2027-03-30',
                                                 'program': bell_calendar.OFF, 'scope': 'all', 'next': '/admin/schedule#special'})
    assert r.headers['Location'].startswith('/admin/schedule')
    r = admin.post('/admin/central/off/add', data={'name': 'رحلة', 'kind': 'range', 'from': '2027-02-01', 'to': '2027-02-02',
                                                   'repeat': 'none', 'enabled': '1', 'all_devices': '1', 'next': '/admin/schedule#offs'})
    assert r.headers['Location'].startswith('/admin/schedule')
    with app.app_context():
        assert len(bell_calendar.entries()) == 1 and len(central.off_events()) == 1
    html = admin.get('/admin/schedule').get_data(as_text=True)
    assert 'رمضان' in html and 'رحلة' in html


def test_derived_rows_leave_custom_out(env):
    app, admin = env
    import central
    from blueprints.schedule import program_rows
    from central import all_tone_keys
    with app.app_context():
        tone = all_tone_keys()[0]
    admin.post('/admin/central/custom/add', data={'name': 'خاص', 't': '06:01', 'days': ['0'], 'tone': tone,
                                                  'enabled': '1', 'all_devices': '1'})
    with app.app_context():
        rows = program_rows(central.week_rings(include_custom=False))
        assert all(r['t'] != '06:01' for r in rows) and rows
        assert any(s['t'] == '06:01' for s in central.week_rings()[0])
