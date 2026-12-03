"""School calendar: date ranges that replace the normal bell program (exams, Ramadan, short days, trips, holidays).

An entry says: from a date to a date, for all grades (or chosen grades), use this bell program — or no bell at all.
It beats the weekly assignment of programs, and when it ends the normal program returns by itself.

Devices keep reading the same weekday-keyed schedule: the server resolves each weekday to the next date it falls
on (today … today + 6) and applies the matching entry, so no device needs an update. The schedule version changes
every day while an entry is near, so devices fetch the new week as soon as the dates move.

app_settings key ``bell_calendar`` = [{id, name, from, to, grades: null (= all) | [grade ids],
                                       program: <program id> | 'none' | 'keep', enabled,
                                       off_periods: [class numbers 1, 2…] , off_breaks: bool}]
"""
import json
import uuid
import zlib
from datetime import date, timedelta

from models import AppSetting

OFF = 'none'      # «no bell» in the program field
KEEP = 'keep'     # «keep the usual program» (the entry only switches off some periods)


def _d(v):
    try:
        return date.fromisoformat(str(v)[:10])
    except (TypeError, ValueError):
        return None


def entries():
    try:
        out = json.loads(AppSetting.get('bell_calendar') or '[]')
    except ValueError:
        out = []
    return [e for e in out if isinstance(e, dict) and e.get('id') and _d(e.get('from')) and _d(e.get('to'))]


def save(items):
    AppSetting.set('bell_calendar', json.dumps(items, ensure_ascii=False, sort_keys=True))


def new_id():
    return uuid.uuid4().hex[:8]


def date_of_weekday(weekday, today=None):
    """The next date (today included) that falls on this weekday (0 = Monday … 6 = Sunday)."""
    today = today or date.today()
    return today + timedelta(days=(int(weekday) - today.weekday()) % 7)


def applies(entry, grade_id, d):
    if not entry.get('enabled', True):
        return False
    if not (_d(entry['from']) <= d <= _d(entry['to'])):
        return False
    grades = entry.get('grades')
    return grades is None or grade_id in grades


def match(grade, weekday, today=None):
    """The entry that rules this grade on the next date of this weekday, or None.
    An entry for chosen grades beats one for all grades; then the one that starts later."""
    d = date_of_weekday(weekday, today)
    hits = [e for e in entries() if applies(e, grade.id, d)]
    if not hits:
        return None
    hits.sort(key=lambda e: (e.get('grades') is None, [-ord(c) for c in e['from']]))
    return hits[0]


def program_for(grade, weekday, today=None):
    """The program ruling a grade on a weekday: the calendar's, else the weekly assignment (None = no program)."""
    from models import BellProgram, db
    hit = match(grade, weekday, today)
    if hit and hit['program'] not in (OFF, KEEP):
        prog = db.session.get(BellProgram, int(hit['program']))
        if prog is not None:
            return prog
    return grade.program_for(weekday)


def token(today=None):
    """0 when no entry is near; otherwise a number that changes every day, folded into the schedule version."""
    today = today or date.today()
    near = [e for e in entries() if e.get('enabled', True) and _d(e['to']) >= today - timedelta(days=7)
            and _d(e['from']) <= today + timedelta(days=14)]
    if not near:
        return 0
    return zlib.crc32((today.isoformat() + '|' + ','.join(sorted(e['id'] for e in near))).encode()) % 99999 + 1


def status(entry, today=None):
    today = today or date.today()
    if not entry.get('enabled', True):
        return 'off'
    if _d(entry['to']) < today:
        return 'ended'
    if _d(entry['from']) > today:
        return 'upcoming'
    return 'active'


def skip_periods(day, hit):
    """The day's rows without the periods (and breaks) the entry switches off. Class numbers count classes only,
    the way the program page numbers them."""
    if not hit or not (hit.get('off_periods') or hit.get('off_breaks')):
        return day
    off = {int(n) for n in hit.get('off_periods') or []}
    out, cls = [], 0
    for p in day:
        if p['kind'] == 'break':
            if not hit.get('off_breaks'):
                out.append(p)
            continue
        cls += 1
        if cls not in off:
            out.append(p)
    return out
