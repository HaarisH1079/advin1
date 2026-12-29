import { useEffect, useMemo, useState } from 'react';
import { enc } from '../api';
import { Modal, PageHead } from '../components/ui';

// Daily Activity Entry: each activity of the day with its time slot (lab administration)
const PLACE_ICONS = { Center: '🏢', College: '📍', Corporate: '💼', 'Work from home': '🏠' };
const mins = t => { const m = /^(\d{1,2}):(\d{2})$/.exec(t || ''); return m ? +m[1] * 60 + +m[2] : null; };
export const hm = n => { if (!n || n < 0) return '0h'; const h = Math.floor(n / 60), m = n % 60; return (h ? h + 'h' : '') + (m ? (h ? ' ' : '') + m + 'm' : '') || '0h'; };
const fmtTime = v => { const d = v.replace(/[^0-9]/g, '').slice(0, 4); return d.length > 2 ? d.slice(0, 2) + ':' + d.slice(2) : d; };

const Seg = ({ value, options, onChange }) => <div className="de-seg">{options.map(o => <button type="button" key={o} className={value === o ? 'on' : ''} onClick={() => onChange(value === o ? '' : o)}>{o}</button>)}</div>;
const F = ({ label, req, children, wide, full, note }) => <div className={'de-f' + (wide ? ' wide' : '') + (full ? ' full' : '')}><label>{label}{req && <span className="de-req"> *</span>}{note && <small className="de-count">{note}</small>}</label>{children}</div>;

function DETAILS(e) {
  const f = e.fields || {};
  const pick = k => f[k] || '';
  const map = {
    Class: [pick('college'), pick('dept') + (f.section ? ' ' + f.section : ''), pick('course'), pick('topic'), f.students ? f.students + ' students' : ''],
    'Seminar / Work Shop': [pick('semType'), pick('role'), pick('college'), pick('dept'), f.students ? f.students + ' students' : ''],
    'Marketing Support': [pick('mktType'), pick('college'), f.totalCalls ? f.totalCalls + ' calls' : '', pick('fresh')],
    'Course Preparation': [pick('course'), pick('session'), pick('materialType'), pick('details')],
    'Self Learning / Knowledge Sharing': [pick('slType'), pick('course'), pick('session'), pick('details')],
    'Faculty Development': [pick('fdType'), pick('remarks')],
    'Travelling Time': [(f.fromPlace || '') + ' → ' + (f.toPlace || ''), pick('mode'), pick('purpose')],
    Others: [pick('heading'), pick('remarks')],
    'Raise Complaint': [pick('issueName'), pick('issueRemarks')],
  };
  return (map[e.activity] || []).filter(Boolean).join(' · ') + (e.issue === 'Yes' ? ' · ⚠ ' + e.issueText : '');
}

export function DailyEntry({ ctx }) {
  const st = ctx.state, db = st.db, dd = db.dropdowns || {};
  const acts = st.activities || [], places = st.places || ['Center'], dayStart = st.dayStart || '09:00';
  const me = ctx.me || {};
  const [user, setUser] = useState(me.username);
  const [date, setDate] = useState(st.today);
  const [act, setAct] = useState(acts[0] || 'Class');
  const [editId, setEditId] = useState(null);
  const [sel, setSel] = useState(null);
  const blank = () => ({ timeFrom: '', timeTo: '', place: 'Center', fields: {}, issue: 'No', issueText: '' });
  const [f, setF] = useState(blank);
  const dayEntries = useMemo(() => (db.dailyEntries || []).filter(e => e.user === user && e.date === date).sort((a, b) => a.timeFrom.localeCompare(b.timeFrom)), [db, user, date]);
  const declared = (db.dayStatus || []).find(x => x.user === user && x.date === date);
  const nextFrom = dayEntries.reduce((t, e) => (mins(e.timeTo) > mins(t) ? e.timeTo : t), dayStart);
  const from = f.timeFrom || (editId ? '' : nextFrom);
  const dur = mins(f.timeTo) !== null && mins(from) !== null ? mins(f.timeTo) - mins(from) : 0;
  const total = dayEntries.reduce((n, e) => n + (e.minutes || 0), 0);
  const fld = k => f.fields[k] || '';
  const setFld = (k, v) => setF(o => ({ ...o, fields: { ...o.fields, [k]: v } }));
  const inp = (k, ph, type) => <input value={fld(k)} placeholder={ph} type={type || 'text'} inputMode={type === 'number' ? 'numeric' : undefined} onChange={e => setFld(k, e.target.value)} />;
  const sel_ = (k, list, ph) => <select value={fld(k)} onChange={e => setFld(k, e.target.value)}><option value="">{ph || 'Select'}</option>{(dd[list] || []).map(v => <option key={v}>{v}</option>)}{fld(k) && !(dd[list] || []).includes(fld(k)) && <option>{fld(k)}</option>}</select>;
  const area = (k, ph) => <textarea maxLength={500} value={fld(k)} placeholder={ph} onChange={e => setFld(k, e.target.value)} />;
  const cnt = k => fld(k).length + '/500';

  const clear = () => { setF(blank()); setEditId(null); setSel(null); };
  useEffect(clear, [user, date]);
  const startEdit = e => { setAct(e.activity); setEditId(e.id); setSel(e.id); setF({ timeFrom: e.timeFrom, timeTo: e.timeTo, place: e.place, fields: { ...e.fields }, issue: e.issue || 'No', issueText: e.issueText || '' }); window.scrollTo(0, 0); };
  const save = async () => {
    if (declared) return ctx.toast(date + ' is declared as ' + declared.declare + '. Set Declare to None first.');
    if (act === 'Others' && dur > 60 && !confirm('This Others entry is ' + hm(dur) + ' long (more than 1 hour). Others time is not counted as activity performance. Save anyway?')) return;
    const body = { user, date, activity: act, timeFrom: from, timeTo: f.timeTo, place: f.place, fields: f.fields, issue: f.issue, issueText: f.issue === 'Yes' ? f.issueText : '' };
    const ok = await ctx.run(editId ? 'PUT' : 'POST', editId ? 'daily/' + enc(editId) : 'daily', body);
    if (ok) clear();
  };
  const del = async () => { if (editId && confirm('Delete this entry?')) { if (await ctx.run('DELETE', 'daily/' + enc(editId))) clear(); } };
  const declare = v => ctx.run('POST', 'daily/declare', { user, date, declare: v });
  useEffect(() => {
    const k = e => { if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') { e.preventDefault(); save(); } };
    window.addEventListener('keydown', k); return () => window.removeEventListener('keydown', k);
  });

  const forms = {
    Class: <div className="de-grid">
      <F label="College name" req wide>{sel_('college', 'colleges')}</F><F label="Dept" req>{sel_('dept', 'depts')}</F><F label="Sec">{sel_('section', 'sections')}</F><F label="YOP">{sel_('yop', 'yop')}</F>
      <F label="Course" req wide>{sel_('course', 'courses')}</F><F label="Chapter / Session No.">{inp('session', 'e.g. 4')}</F><F label="Total students">{inp('students', 'Numbers only', 'number')}</F>
      <F label="Topic covered" req full note={cnt('topic')}>{area('topic', 'What did you teach / handle in the lab?')}</F></div>,
    'Seminar / Work Shop': <div className="de-grid">
      <F label="Type" req wide><Seg value={fld('semType')} options={['Guest Lecture', 'IV / Work Shop', 'Internship']} onChange={v => setFld('semType', v)} /></F>
      <F label="Role" wide><Seg value={fld('role')} options={['Main Faculty', 'Assistance Faculty']} onChange={v => setFld('role', v)} /></F>
      <F label="College name" req wide>{sel_('college', 'colleges')}</F><F label="Dept" req>{sel_('dept', 'depts')}</F><F label="Sec">{sel_('section', 'sections')}</F><F label="Total students">{inp('students', '', 'number')}</F>
      <F label="YOP">{sel_('yop', 'yop')}</F><F label="Database collected" wide><Seg value={fld('database')} options={['Yes', 'No']} onChange={v => setFld('database', v)} /></F>
      <F label="Remarks" full note={cnt('remarks')}>{area('remarks', '')}</F></div>,
    'Marketing Support': <div className="de-grid">
      <F label="Marketing type" req full><Seg value={fld('mktType')} options={['Counseling', 'Database Creation/Download', 'Lab Creation - Check', 'Mailers', 'Registration', 'SMS', 'TC calls']} onChange={v => setFld('mktType', v)} /></F>
      <F label="College name / Database name" req wide>{sel_('college', 'colleges')}</F><F label="Dept / File name">{sel_('dept', 'depts')}</F><F label="Sec">{sel_('section', 'sections')}</F><F label="YOP">{sel_('yop', 'yop')}</F>
      <F label="Total calls" req>{inp('totalCalls', '', 'number')}</F><F label="Fresh / Repeat" wide><Seg value={fld('fresh')} options={['Fresh', 'Repeat']} onChange={v => setFld('fresh', v)} /></F>
      <fieldset className="de-box full"><legend>Call grades</legend><div className="de-grades">{[['gradeA', 'A'], ['gradeBplus', 'B+'], ['gradeBminus', 'B-'], ['gradeC', 'C'], ['gradeNR', 'NR']].map(([k, l]) => <F key={k} label={l}>{inp(k, '', 'number')}</F>)}</div></fieldset>
      <F label="Remarks" full note={cnt('remarks')}>{area('remarks', '')}</F></div>,
    'Course Preparation': <div className="de-grid">
      <F label="Course ID" req wide>{sel_('course', 'courses')}</F><F label="Chapter / Session No.">{inp('session', 'e.g. 3')}</F><F label="Material type">{sel_('materialType', 'materialTypes')}</F><F label="Activity quantity">{inp('quantity', 'Numbers only', 'number')}</F>
      <F label="Stored location" wide>{inp('stored', '\\\\server\\share\\folder')}<small className="de-hint">Add the folder after the server path, or type the full path</small></F>
      <F label="Session details (what you have done)" req wide note={cnt('details')}>{area('details', 'Type the chapter / session details')}</F></div>,
    'Self Learning / Knowledge Sharing': <div className="de-grid">
      <F label="Type" req full><Seg value={fld('slType')} options={['Self Learning', 'Knowledge Sharing', 'Class Attended', 'Lab Support']} onChange={v => setFld('slType', v)} /></F>
      <F label="Course ID" req wide>{sel_('course', 'courses')}</F><F label="Chapter / Session No.">{inp('session', '')}</F><F label="Chap / Session type">{sel_('sessionType', 'sessionTypes')}</F><F label="Material type">{sel_('materialType', 'materialTypes')}</F>
      <F label="Session details (what you have done)" req full note={cnt('details')}>{area('details', 'What you learned, shared or attended')}</F></div>,
    'Faculty Development': <div className="de-grid">
      <F label="Type" req wide>{sel_('fdType', 'fdTypes')}</F><F label="Remarks" req wide note={cnt('remarks')}>{area('remarks', 'What was discussed, or the break details')}</F></div>,
    'Travelling Time': <div className="de-grid">
      <F label="From place" req wide><Seg value={fld('fromPlace')} options={['Home', 'Office', 'College']} onChange={v => setFld('fromPlace', v)} /></F>
      <F label="To place" req wide><Seg value={fld('toPlace')} options={['Home', 'Office', 'College']} onChange={v => setFld('toPlace', v)} /></F>
      <F label="Mode of travel" req wide>{sel_('mode', 'travelModes')}</F><F label="Purpose" wide>{inp('purpose', 'e.g. College class')}</F>
      <F label="Remarks" full note={cnt('remarks')}>{area('remarks', '')}</F></div>,
    Others: <div className="de-grid">
      <F label="Heading" req wide>{sel_('heading', 'othersHeadings', 'Select a heading')}</F><F label="Remarks" wide note={cnt('remarks')}>{area('remarks', 'Describe the activity (optional)')}</F>
      <div className="de-info full">ⓘ <b>Please note:</b> time entered under Others is not part of activity performance. An Others entry longer than <b>1 hour</b> asks you to confirm before it is saved. Meetings should be entered in <b>Faculty Development</b>.</div></div>,
    'Raise Complaint': <div className="de-grid">
      <F label="Issue name" req wide>{sel_('issueName', 'issueNames', 'Select the issue')}</F><F label="Issue remarks" req wide note={cnt('issueRemarks')}>{area('issueRemarks', 'Describe the issue you want to raise')}</F>
      <div className="de-info full">ⓘ The time of a Raise Complaint entry is counted with <b>Others</b>, not as activity performance. {ctx.isAdmin ? 'You add the issue names in Settings › Dropdown values.' : 'The admin adds the issue names in Settings › Dropdown values.'}</div></div>,
  };
  const users = ctx.isAdmin && st.users && st.users.length ? st.users : [{ username: me.username, name: me.name }];
  const uname = (users.find(u => u.username === user) || me).name;

  return <div className="daily">
    <PageHead eyebrow="Lab administration › Daily activity" title="Daily Activity Entry" text="Record each activity with its time slot. Saved entries for the day appear in the grid below.">
      <button className="btn" onClick={() => ctx.open(<MyEntries ctx={ctx} user={user} name={uname} onPick={d => { setDate(d); ctx.close(); }} />)}>☰ My entries</button>
      <button className="btn" onClick={() => window.print()}>🖨 Print</button>
    </PageHead>
    <div className="panel de-head"><div className="de-grid">
      <F label="Name" req wide>{ctx.isAdmin ? <select value={user} onChange={e => setUser(e.target.value)}>{users.map(u => <option key={u.username} value={u.username}>{u.name} ({u.username})</option>)}</select>
        : <input value={me.name + ' (' + me.username + ')'} readOnly />}</F>
      <F label="Activity date" req><input type="date" value={date} max={st.today} onChange={e => e.target.value && setDate(e.target.value)} /></F>
      <F label="Declare"><select value={declared ? declared.declare : ''} onChange={e => declare(e.target.value)}><option value="">None (optional)</option><option>Leave</option><option>Week off</option></select>
        <small className="de-hint">Leave shows X, Week off shows W</small></F>
    </div></div>

    {declared ? <div className="panel de-declared"><b>{declared.declare === 'Leave' ? '✕ Leave' : 'W · Week off'}</b> declared for {date}{declared.by ? ' by ' + declared.by : ''}. Set Declare to None to enter activities.</div> : <div className="panel de-form">
      <div className="de-tabs">{acts.map(a => <button key={a} type="button" className={act === a ? 'on' : ''} onClick={() => setAct(a)}>{a}</button>)}</div>
      <div className="de-common"><div className="de-grid">
        <F label="Time from" req><input value={from} placeholder="HH:MM" onChange={e => setF(o => ({ ...o, timeFrom: fmtTime(e.target.value) }))} /><small className="de-hint">Day starts {dayStart}</small></F>
        <F label="Time to" req><input value={f.timeTo} placeholder="HH:MM" onChange={e => setF(o => ({ ...o, timeTo: fmtTime(e.target.value) }))} autoFocus /></F>
        <F label="Worked at" req wide><div className="de-seg de-place">{places.map(p => <button type="button" key={p} className={f.place === p ? 'on' : ''} onClick={() => setF(o => ({ ...o, place: p }))}>{PLACE_ICONS[p]} {p}</button>)}</div></F>
        <F label="Worked hours"><div className={'de-hours' + (dur < 0 ? ' bad' : '')}>⏱ {dur < 0 ? 'Time To is before Time From' : hm(dur)}</div></F>
      </div></div>
      <div className="de-body">
        <h3 className="de-title">{act}{editId && <small> · editing {editId}</small>}</h3>
        {forms[act]}
        <fieldset className="de-box"><legend>Issue faced</legend><label className="de-q">Did you face any issue?</label>
          <Seg value={f.issue} options={['Yes', 'No']} onChange={v => setF(o => ({ ...o, issue: v || 'No' }))} />
          {f.issue === 'Yes' && <textarea maxLength={500} value={f.issueText} placeholder="What was the issue?" onChange={e => setF(o => ({ ...o, issueText: e.target.value }))} />}</fieldset>
      </div>
      <div className="de-foot"><small><kbd>Ctrl</kbd> + <kbd>S</kbd> to save</small><span className="de-gap" />
        <button className="btn primary" onClick={save}>💾 {editId ? 'Update' : 'Save'}</button>
        <button className="btn" onClick={clear}>⌫ Clear</button>
        <button className="btn danger" disabled={!editId} onClick={del}>🗑 Delete</button>
        <button className="btn" onClick={() => ctx.go('dashboard')}>⇥ Exit</button></div>
    </div>}

    <div className="panel de-day print-area">
      <div className="panel-head"><div><h3>Entries for the day</h3><small>{uname} · {date} · {dayEntries.length} entr{dayEntries.length === 1 ? 'y' : 'ies'} · {hm(total)} worked</small></div>
        <div className="row-actions"><small className="de-hint">Select a row, then click Edit</small><button className="btn" disabled={!sel} onClick={() => startEdit(dayEntries.find(e => e.id === sel))}>✎ Edit</button></div></div>
      <div className="table-wrap"><table><thead><tr><th>Time from</th><th>Time to</th><th>Duration</th><th>Activity</th><th>Worked at</th><th>Details</th></tr></thead>
        <tbody>{dayEntries.length ? dayEntries.map(e => <tr key={e.id} className={'de-row' + (sel === e.id ? ' sel' : '')} onClick={() => setSel(e.id)} onDoubleClick={() => startEdit(e)}>
          <td>{e.timeFrom}</td><td>{e.timeTo}</td><td>{hm(e.minutes)}</td><td><b>{e.activity}</b></td><td>{PLACE_ICONS[e.place]} {e.place}</td><td className="de-det">{DETAILS(e)}</td></tr>)
          : <tr><td colSpan={6} className="empty">📭<br /><b>No entries for this date yet</b><br /><small>Save your first activity above; it will appear here.</small></td></tr>}</tbody></table></div>
    </div>
  </div>;
}

function MyEntries({ ctx, user, name, onPick }) {
  const { db } = ctx.state;
  const days = {};
  (db.dailyEntries || []).filter(e => e.user === user).forEach(e => { (days[e.date] = days[e.date] || { n: 0, m: 0 }); days[e.date].n++; days[e.date].m += e.minutes || 0; });
  (db.dayStatus || []).filter(x => x.user === user).forEach(x => { days[x.date] = { ...(days[x.date] || { n: 0, m: 0 }), declare: x.declare }; });
  const list = Object.keys(days).sort().reverse();
  return <Modal title={'Entries of ' + name} onClose={ctx.close}>
    {list.length ? <div className="table-wrap"><table><thead><tr><th>Date</th><th>Entries</th><th>Hours</th><th>Declared</th><th /></tr></thead>
      <tbody>{list.map(d => <tr key={d}><td>{d}</td><td>{days[d].n}</td><td>{hm(days[d].m)}</td><td>{days[d].declare === 'Leave' ? '✕ Leave' : days[d].declare === 'Week off' ? 'W' : ''}</td>
        <td><button className="btn" onClick={() => onPick(d)}>Open</button></td></tr>)}</tbody></table></div> : <div className="empty">No entries yet.</div>}
  </Modal>;
}

// Settings › Dropdown values (admin): the lists used by the Daily Entry page
const DD_LABELS = { colleges: 'Colleges / databases', depts: 'Departments', sections: 'Sections', yop: 'Year of passing (YOP)', courses: 'Courses (Course ID)',
  sessionTypes: 'Chapter / session types', materialTypes: 'Material types', fdTypes: 'Faculty Development types', travelModes: 'Modes of travel',
  othersHeadings: 'Others headings', issueNames: 'Issue names (Raise Complaint)' };

export function DropdownPanel({ ctx }) {
  const dd = ctx.state.db.dropdowns || {};
  const [key, setKey] = useState('issueNames');
  const [text, setText] = useState((dd[key] || []).join('\n'));
  useEffect(() => { setText((dd[key] || []).join('\n')); }, [key, ctx.state]);
  return <div className="panel" style={{ marginTop: 16 }}><div className="panel-head"><h3>Dropdown values (Daily Entry)</h3><small>One value per line</small></div><div className="panel-body">
    <div style={{ display: 'flex', gap: 8, marginBottom: 10 }}><select className="field" value={key} onChange={e => setKey(e.target.value)}>{Object.keys(DD_LABELS).map(k => <option key={k} value={k}>{DD_LABELS[k]} ({(dd[k] || []).length})</option>)}</select>
      <button className="btn primary" onClick={() => ctx.run('PUT', 'dropdowns/' + key, { values: text.split('\n') })}>Save list</button></div>
    <textarea className="field" rows={8} style={{ width: '100%' }} value={text} onChange={e => setText(e.target.value)} />
  </div></div>;
}
