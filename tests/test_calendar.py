"""تقويم البرامج: فترة بتاريخين تغلب التوزيع الأسبوعي ثم يعود المعتاد؛ و«بلا جرس»؛ وحقل وقت نهاية الحصة."""
import os
import sys
from datetime import date, timedelta

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from app import create_app  # noqa: E402
from tests.test_central import _seed  # noqa: E402


@pytest.fixture
def env(tmp_path):
    app = create_app({'TESTING': True, 'SQLALCHEMY_DATABASE_URI': f'sqlite:///{tmp_path}/c.db'})
    admin = app.test_client()
    admin.post('/admin/login', data={'username': 'admin', 'password': 'admin'})
    _seed(admin, app)
    return app, admin


def _grade_and_wd(app):
    """A grade that follows a program on some weekday, with that weekday and its program."""
    from models import Grade
    for g in Grade.query.all():
        for a in g.day_programs:
            return g, a.weekday, a.program
    raise AssertionError('no assigned grade')


def _new_program(admin, app, name='Exam'):
    from models import BellProgram
    admin.post('/admin/programs/add', data={'name': name})
    with app.app_context():
        pid = BellProgram.query.filter_by(name=name).one().id
    admin.post(f'/admin/programs/{pid}/periods/add', data={'kind': 'class', 'duration': '120', 'day_start': '08:30'})
    return pid


def _add(admin, **kw):
    data = {'name': 'فترة', 'scope': 'all', 'from': date.today().isoformat(),
            'to': (date.today() + timedelta(days=10)).isoformat()}
    data.update(kw)
    return admin.post('/admin/calendar/save', data=data, follow_redirects=True)


def test_entry_beats_weekly_program_then_returns(env):
    app, admin = env
    pid = _new_program(admin, app)
    _add(admin, program=str(pid))
    import services
    with app.app_context():
        g, wd, normal = _grade_and_wd(app)
        day = services.resolve_grade_day(g, wd)
        assert [(p['start'], p['end']) for p in day] == [('08:30', '10:30')]
    # an entry that has already ended changes nothing
    from bell_calendar import entries, save
    with app.app_context():
        items = entries()
        items[0]['from'] = (date.today() - timedelta(days=30)).isoformat()
        items[0]['to'] = (date.today() - timedelta(days=20)).isoformat()
        save(items)
        g, wd, normal = _grade_and_wd(app)
        assert [p['start'] for p in services.resolve_grade_day(g, wd)] == [p.start_time for p in normal.periods]


def test_no_bell_and_chosen_grades_and_disable(env):
    app, admin = env
    import services
    from bell_calendar import entries
    with app.app_context():
        g, wd, normal = _grade_and_wd(app)
        gid = g.id
    _add(admin, program='none', scope='chosen', grades=str(gid))
    with app.app_context():
        g, wd, normal = _grade_and_wd(app)
        assert services.resolve_grade_day(g, wd) == []
        eid = entries()[0]['id']
    admin.post('/admin/calendar/bulk', data={'action': 'disable', 'ids': eid})
    with app.app_context():
        g, wd, normal = _grade_and_wd(app)
        assert services.resolve_grade_day(g, wd)             # disabled: the normal program is back
    admin.post('/admin/calendar/bulk', data={'action': 'delete', 'ids': eid})
    with app.app_context():
        assert entries() == []


def test_validation_and_version_moves_with_the_date(env):
    app, admin = env
    r = _add(admin, program='', **{'from': '2026-01-05', 'to': '2026-01-01'})
    assert 'أكمل' in r.get_data(as_text=True) or 'تاريخ النهاية' in r.get_data(as_text=True)
    import bell_calendar
    import services
    with app.app_context():
        before = services.schedule_version()
        assert bell_calendar.token() == 0
    _add(admin, program='none')
    with app.app_context():
        assert services.schedule_version() != before
        assert bell_calendar.token(date.today()) != bell_calendar.token(date.today() + timedelta(days=1))
    assert admin.get('/admin/calendar').status_code == 200


def test_program_row_end_time_sets_the_duration(env):
    app, admin = env
    from models import BellProgram
    pid = _new_program(admin, app, 'Ends')
    with app.app_context():
        p = db_first(pid)
        pp, start = p.id, p.start_time
    admin.post(f'/admin/programs/{pid}/save', data={'name': 'Ends', 'day_start': start, f'p{pp}_end': '10:00'})
    with app.app_context():
        assert db_first(pid).end_time == '10:00'


def db_first(pid):
    from models import BellProgram, db
    return db.session.get(BellProgram, pid).periods[0]


def test_switch_off_single_periods_keeps_the_usual_program(env):
    app, admin = env
    import services
    with app.app_context():
        g, wd, normal = _grade_and_wd(app)
        full = services.resolve_grade_day(g, wd)
        classes = [p for p in full if p['kind'] == 'class']
        assert len(classes) >= 2
    _add(admin, program='keep', off_periods='2')
    with app.app_context():
        g, wd, normal = _grade_and_wd(app)
        day = services.resolve_grade_day(g, wd)
        assert len([p for p in day if p['kind'] == 'class']) == len(classes) - 1
        assert classes[1]['start'] not in [p['start'] for p in day]
        assert classes[0]['start'] in [p['start'] for p in day]
        assert len(day) < len(full)
    r = _add(admin, program='keep')                       # nothing to switch off: refused
    assert 'اكتب أرقام' in r.get_data(as_text=True)
