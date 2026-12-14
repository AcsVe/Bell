"""صفحة «الجدول»: مكان واحد لسؤال واحد، متى يرنّ الجرس؟

لا تخزّن شيئاً بنفسها: تعرض أجراس الوقت المحدد (central_custom) وفترات التقويم
(bell_calendar) وأيام العطل (central_off_events)، وتحفظ عبر مسارات تلك الأقسام نفسها
مع عودة إلى هذه الصفحة، فتبقى الأجهزة تقرأ البيانات القائمة دون أي تحديث.
"""
from flask import Blueprint, render_template, session

import bell_calendar
import central
from blueprints.central import _translator
from blueprints.admin import _calendar_view_rows, login_required
from models import BellProgram, Stage
from services import WEEK_ORDER, weekday_names

schedule_bp = Blueprint('schedule', __name__)


def program_rows(week):
    """أجراس البرامج مجمّعة: (الوقت، الاسم، لمن، النغمة) ← الأيام. للعرض فقط، وتعديلها من برنامجها."""
    agg = {}
    for wd, slots in week.items():
        for slot in slots:
            for r in slot['rings']:
                key = (slot['t'], r['label'], tuple(sorted(r['groups'])), r['tone'])
                agg.setdefault(key, set()).add(wd)
    return [{'t': t, 'label': label, 'groups': list(groups), 'tone': tone, 'days': sorted(days)}
            for (t, label, groups, tone), days in sorted(agg.items())]


@schedule_bp.route('/admin/schedule')
@login_required
def page():
    lang = session.get('lang', 'ar')
    cfg = central.config()
    devs = central.devices()
    items = bell_calendar.entries()
    events = central.off_events()
    now = central.today_amman()
    lib = [(k, central.tone_name(k, lang), central.tone_url(k)) for k in central.library_keys(cfg)]
    custom = central.custom_rings()
    return render_template(
        'admin/schedule.html',
        custom=custom, lib=lib, devices=devs, tone_name=lambda k: central.tone_name(k, lang),
        derived=program_rows(central.week_rings(cfg, include_custom=False)),
        cal_rows=_calendar_view_rows(items), cal_active=[e for e in items if bell_calendar.status(e) == 'active'],
        stages=Stage.query.order_by(Stage.sort_order, Stage.id).all(),
        progs=BellProgram.query.order_by(BellProgram.sort_order, BellProgram.id).all(), off=bell_calendar.OFF,
        off_events=events, off_info={e['id']: central.off_dates('*', start=now, events=[e]) for e in events},
        tr=_translator(), week_order=WEEK_ORDER, wd_names=weekday_names(lang), silent=central.SILENT)
