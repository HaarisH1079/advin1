import { useEffect, useMemo, useState } from 'react';
import { api } from '../api';
<<<<<<< HEAD
import { Empty, FileLink, PageHead } from '../components/ui';
import { money } from '../utils';

// one cell, formatted by its column type (the Excel file gets the same values with Excel number formats)
const txt = v => (v && typeof v === 'object' ? v.name || '' : String(v ?? ''));

function show(v, type) {
  if (v === '' || v === null || v === undefined) return '';
  if (type === 'file') return <FileLink f={v} label="👁 View" />;
  if (type === 'image') return <FileLink f={v} thumb className="rep-thumb" />;
=======
import { Empty, PageHead } from '../components/ui';
import { money } from '../utils';

// one cell, formatted by its column type (the Excel file gets the same values with Excel number formats)
function show(v, type) {
  if (v === '' || v === null || v === undefined) return '';
>>>>>>> 1180ff448194bcdc11bd209637ba8178b629820d
  if (type === 'money') return money(v);
  if (type === 'pct') return v + '%';
  if (type === 'number') return Number(v).toLocaleString('en-IN');
  return String(v);
}

<<<<<<< HEAD
// the main reports (incl. Dead stock) are big option cards; the rest sit in a smaller row underneath
// the most useful filters come first
const FILTER_ORDER = ['category', 'ptype', 'type', 'location', 'status', 'condition', 'employee', 'dept', 'kind', 'event', 'vendor', 'warrantyState', 'brand'];
const rank = k => { const i = FILTER_ORDER.indexOf(k); return i < 0 ? 99 : i; };

const MAIN = ['assets', 'assignments', 'maintenance', 'transactions', 'trash', 'summary'];
=======
// the four main reports are big option cards; the rest sit in a smaller row underneath
const MAIN = ['assets', 'assignments', 'maintenance', 'transactions'];
>>>>>>> 1180ff448194bcdc11bd209637ba8178b629820d

export function Reports({ ctx }) {
  const [list, setList] = useState([]);
  const [name, setName] = useState('assets');
  const [rep, setRep] = useState(null);
  const [q, setQ] = useState('');
  const version = ctx.state.stats ? JSON.stringify(ctx.state.stats) : ''; // reload the report when the data changes

  useEffect(() => { api('GET', 'reports').then(d => setList(d.reports)).catch(e => ctx.toast(e.message)); }, [version]);
  useEffect(() => { api('GET', 'reports/' + name).then(setRep).catch(e => ctx.toast(e.message)); }, [name, version]);

<<<<<<< HEAD
  const [flt, setFlt] = useState({}); // column key -> value
  const [range, setRange] = useState({ col: '', from: '', to: '' });
  // columns worth a dropdown: text columns with a small set of repeating values (type, location, status, employee ...)
  const filterCols = useMemo(() => {
    if (!rep) return [];
    return rep.columns.map((c, i) => ({ ...c, i })).filter(c => c.type === 'text').map(c => {
      const vals = [...new Set(rep.rows.map(r => txt(r[c.i])).filter(Boolean))].sort();
      return { ...c, vals };
    }).filter(c => c.vals.length > 1 && c.vals.length <= 40 && c.vals.length < rep.rows.length)
      .sort((x, y) => rank(x.key) - rank(y.key)).slice(0, 6);
  }, [rep]);
  const dateCols = rep ? rep.columns.filter(c => c.type === 'date') : [];
  const dcol = range.col || (dateCols[0] || {}).key || '';
  const rows = useMemo(() => {
    if (!rep) return [];
    const t = q.trim().toLowerCase(), di = rep.columns.findIndex(c => c.key === dcol);
    return rep.rows.filter(r => rep.columns.every((c, i) => !flt[c.key] || txt(r[i]) === flt[c.key])
      && (di < 0 || ((!range.from || (r[di] && String(r[di]).slice(0, 10) >= range.from)) && (!range.to || (r[di] && String(r[di]).slice(0, 10) <= range.to))))
      && (!t || r.some(v => txt(v).toLowerCase().includes(t))));
  }, [rep, q, flt, range, dcol]);
  const active = Object.values(flt).some(Boolean) || range.from || range.to || q;
  const clear = () => { setFlt({}); setRange({ col: '', from: '', to: '' }); setQ(''); };
  // the Excel export gets the same filters, so the file matches the screen
  const exportUrl = rep ? '/api/reports/' + rep.name + '.xlsx?' + new URLSearchParams({
    ...Object.fromEntries(Object.entries(flt).filter(([, v]) => v).map(([k, v]) => ['f_' + k, v])),
    ...(range.from || range.to ? { dcol, df: range.from, dt: range.to } : {}), ...(q ? { q } : {}) }).toString() : '#';
  const totals = useMemo(() => rep ? rep.columns.map((c, i) => c.type === 'money' || c.type === 'number'
    ? rows.reduce((s, r) => s + (Number(r[i]) || 0), 0) : null) : [], [rep, rows]);
  const showTotals = rep && rows.length > 1 && totals.some(t => t !== null);
  const pick = k => { setName(k); setQ(''); setFlt({}); setRange({ col: '', from: '', to: '' }); };
  const isNum = c => ['money', 'number', 'pct'].includes(c.type);
=======
  const rows = useMemo(() => {
    if (!rep) return [];
    const t = q.trim().toLowerCase();
    return t ? rep.rows.filter(r => r.some(v => String(v ?? '').toLowerCase().includes(t))) : rep.rows;
  }, [rep, q]);
  const totals = useMemo(() => rep ? rep.columns.map((c, i) => c.type === 'money' || c.type === 'number'
    ? rows.reduce((s, r) => s + (Number(r[i]) || 0), 0) : null) : [], [rep, rows]);
  const showTotals = rep && rows.length > 1 && totals.some(t => t !== null);
  const pick = k => { setName(k); setQ(''); };
  const isNum = c => c.type !== 'text' && c.type !== 'date';
>>>>>>> 1180ff448194bcdc11bd209637ba8178b629820d

  return <>
    <PageHead eyebrow="Insights" title="Reports" text="Open any report on screen, search it, and export it to Excel (.xlsx).">
      <a className="btn primary" href="/api/reports/all.xlsx">⇩ Export all to Excel</a>
    </PageHead>
    <div className="report-grid report-pick">{MAIN.map(k => list.find(r => r.name === k)).filter(Boolean).map(r => <button type="button" key={r.name}
      className={'report-card' + (r.name === name ? ' active' : '')} onClick={() => pick(r.name)}>
      <h3>{r.title}<span>{r.count}</span></h3><p>{r.description}</p>
      <em>{r.name === name ? '✓ Showing below' : 'View report ›'}</em></button>)}</div>
    <div className="report-more"><small>More reports:</small>{list.filter(r => !MAIN.includes(r.name)).map(r => <button type="button" key={r.name}
      className={'chip-btn' + (r.name === name ? ' active' : '')} onClick={() => pick(r.name)}>{r.title} <span>{r.count}</span></button>)}</div>
    <div className="panel" style={{ marginTop: 16 }}>
      {rep && <div className="report-bar">
        <div><h3>{rep.title}</h3><p>{rep.description}</p></div>
        <div className="report-actions">
          <div className="search"><input placeholder="Search this report..." value={q} onChange={e => setQ(e.target.value)} /></div>
<<<<<<< HEAD
          <a className="btn primary" href={exportUrl}>⇩ Export to Excel{active ? ' (filtered)' : ''}</a>
        </div>
      </div>}
      {rep && (filterCols.length > 0 || dateCols.length > 0) && <div className="report-filters">
        <small>Filter:</small>
        {filterCols.map(c => <select key={c.key} value={flt[c.key] || ''} className={flt[c.key] ? 'on' : ''} onChange={e => setFlt(o => ({ ...o, [c.key]: e.target.value }))}>
          <option value="">All {c.label.toLowerCase()}</option>{c.vals.map(v => <option key={v} value={v}>{v}</option>)}</select>)}
        {dateCols.length > 0 && <span className="date-range">
          {dateCols.length > 1 ? <select value={dcol} onChange={e => setRange(o => ({ ...o, col: e.target.value }))}>{dateCols.map(c => <option key={c.key} value={c.key}>{c.label}</option>)}</select> : <span>{dateCols[0].label}</span>}
          <input type="date" value={range.from} onChange={e => setRange(o => ({ ...o, from: e.target.value }))} title="From" /> to
          <input type="date" value={range.to} onChange={e => setRange(o => ({ ...o, to: e.target.value }))} title="To" /></span>}
        {active && <button type="button" className="btn" onClick={clear}>✕ Clear filters</button>}
      </div>}
=======
          <a className="btn primary" href={'/api/reports/' + rep.name + '.xlsx'}>⇩ Export to Excel</a>
        </div>
      </div>}
>>>>>>> 1180ff448194bcdc11bd209637ba8178b629820d
      <div className="table-wrap report-table"><table>
        {rep && <thead><tr>{rep.columns.map(c => <th key={c.key} className={isNum(c) ? 'num' : ''}>{c.label}</th>)}</tr></thead>}
        <tbody>{!rep ? <Empty cols={1} text="Loading report..." />
          : rows.length ? rows.map((r, i) => <tr key={i}>{r.map((v, j) => <td key={j} className={isNum(rep.columns[j]) ? 'num' : ''}>{show(v, rep.columns[j].type)}</td>)}</tr>)
            : <Empty cols={rep.columns.length} text={q ? 'Nothing matches your search.' : 'This report has no rows yet.'} />}</tbody>
        {showTotals && <tfoot><tr>{totals.map((t, j) => <td key={j} className={t !== null ? 'num' : ''}>
          {j === 0 && t === null ? 'Total' : t === null ? '' : show(t, rep.columns[j].type)}</td>)}</tr></tfoot>}
      </table></div>
<<<<<<< HEAD
      {rep && <div className="report-foot">Showing {rows.length} of {rep.rows.length} rows{active ? '. Export to Excel downloads the filtered rows.' : ''}</div>}
=======
      {rep && <div className="report-foot">Showing {rows.length} of {rep.rows.length} rows{q ? '. The search only filters the screen; the Excel file has every row.' : ''}</div>}
>>>>>>> 1180ff448194bcdc11bd209637ba8178b629820d
    </div>
  </>;
}
