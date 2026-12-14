/* صفحة «الجدول»: فتح النوافذ للإضافة والتعديل وتعبئتها من بيانات الصف. */
(() => {
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => [...r.querySelectorAll(s)];

  const reset = (dlg) => {
    const f = $('form', dlg);
    f.reset();
    if (f.dataset.add) f.action = f.dataset.add;
    const h = $('[data-title]', dlg); if (h) h.textContent = h.dataset.addT;
    const id = $('[name=id]', f); if (id) id.value = '';
    syncScope(dlg);
  };
  const edit = (dlg, id, data) => {
    const f = $('form', dlg);
    if (f.dataset.save) f.action = f.dataset.save.replace('__ID__', id);
    const h = $('[data-title]', dlg); if (h) h.textContent = h.dataset.editT;
    data(f);
  };
  const set = (f, name, v) => { const e = $(`[name="${name}"]`, f); if (e) e.value = v == null ? '' : v; };
  const checks = (f, name, vals) => $$(`[name="${name}"]`, f).forEach((c) => { c.checked = vals.map(String).includes(c.value); });
  const syncScope = (dlg) => {
    const box = $('[data-grades]', dlg); if (!box) return;
    const chosen = $('[name=scope]:checked', dlg);
    box.classList.toggle('hide', !chosen || chosen.value !== 'chosen');
  };

  $$('[data-open]').forEach((b) => b.addEventListener('click', () => {
    const d = document.getElementById(b.dataset.open); reset(d); d.showModal();
  }));
  $$('dialog.sch-dlg').forEach((d) => {
    $$('[data-close]', d).forEach((b) => b.addEventListener('click', () => d.close()));
    $$('[name=scope]', d).forEach((r) => r.addEventListener('change', () => syncScope(d)));
    d.addEventListener('click', (e) => { if (e.target === d) d.close(); });
  });

  $$('[data-edit-ring]').forEach((b) => b.addEventListener('click', () => {
    const c = JSON.parse(b.dataset.editRing), d = $('#ring-dlg'); reset(d);
    edit(d, c.id, (f) => {
      set(f, 'name', c.name); set(f, 't', c.t); set(f, 'tone', c.tone); set(f, 'repeat', c.repeat || 1);
      checks(f, 'days', c.days || []);
      const all = $('[name=all_devices]', f);
      if (all) { all.checked = c.devices == null; checks(f, 'devices', c.devices == null ? $$('[name=devices]', f).map((x) => x.value) : c.devices); }
      $('[name=enabled]', f).checked = c.enabled !== false;
    });
    d.showModal();
  }));

  $$('[data-edit-cal]').forEach((b) => b.addEventListener('click', () => {
    const e = JSON.parse(b.dataset.editCal), d = $('#cal-dlg'); reset(d);
    edit(d, e.id, (f) => {
      set(f, 'id', e.id); set(f, 'name', e.name); set(f, 'from', e.from); set(f, 'to', e.to); set(f, 'program', e.program);
      set(f, 'off_periods', (e.off_periods || []).join(', ')); $('[name=off_breaks]', f).checked = !!e.off_breaks;
      const chosen = e.grades != null;
      $$('[name=scope]', f).forEach((r) => { r.checked = r.value === (chosen ? 'chosen' : 'all'); });
      checks(f, 'grades', e.grades || []); syncScope(d);
    });
    d.showModal();
  }));

  $$('[data-edit-off]').forEach((b) => b.addEventListener('click', () => {
    const e = JSON.parse(b.dataset.editOff), d = $('#off-dlg'); reset(d);
    edit(d, e.id, (f) => { set(f, 'name', e.name); set(f, 'from', e.from); set(f, 'to', e.to); $('[name=enabled]', f).value = e.enabled === false ? '' : '1'; });
    d.showModal();
  }));
})();
