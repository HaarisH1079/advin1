import { useEffect, useMemo, useState } from 'react';
import { api } from '../api';
import { Empty, PageHead } from '../components/ui';
import { money } from '../utils';

// one cell, formatted by its column type (the Excel file gets the same values with Excel number formats)
function show(v, type) {
  if (v === '' || v === null || v === undefined) return '';
  if (type === 'money') return money(v);
  if (type === 'pct') return v + '%';
  if (type === 'number') return Number(v).toLocaleString('en-IN');
  return String(v);
}

// the four main reports are big option cards; the rest sit in a smaller row underneath
const MAIN = ['assets', 'assignments', 'maintenance', 'transactions'];

export function Reports({ ctx }) {
  const [list, setList] = useState([]);
  const [name, setName] = useState('assets');
  const [rep, setRep] = useState(null);
  const [q, setQ] = useState('');
  const version = ctx.state.stats ? JSON.stringify(ctx.state.stats) : ''; // reload the report when the data changes

  useEffect(() => { api('GET', 'reports').then(d => setList(d.reports)).catch(e => ctx.toast(e.message)); }, [version]);
  useEffect(() => { api('GET', 'reports/' + name).then(setRep).catch(e => ctx.toast(e.message)); }, [name, version]);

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
          <a className="btn primary" href={'/api/reports/' + rep.name + '.xlsx'}>⇩ Export to Excel</a>
        </div>
      </div>}
      <div className="table-wrap report-table"><table>
        {rep && <thead><tr>{rep.columns.map(c => <th key={c.key} className={isNum(c) ? 'num' : ''}>{c.label}</th>)}</tr></thead>}
        <tbody>{!rep ? <Empty cols={1} text="Loading report..." />
          : rows.length ? rows.map((r, i) => <tr key={i}>{r.map((v, j) => <td key={j} className={isNum(rep.columns[j]) ? 'num' : ''}>{show(v, rep.columns[j].type)}</td>)}</tr>)
            : <Empty cols={rep.columns.length} text={q ? 'Nothing matches your search.' : 'This report has no rows yet.'} />}</tbody>
        {showTotals && <tfoot><tr>{totals.map((t, j) => <td key={j} className={t !== null ? 'num' : ''}>
          {j === 0 && t === null ? 'Total' : t === null ? '' : show(t, rep.columns[j].type)}</td>)}</tr></tfoot>}
      </table></div>
      {rep && <div className="report-foot">Showing {rows.length} of {rep.rows.length} rows{q ? '. The search only filters the screen; the Excel file has every row.' : ''}</div>}
    </div>
  </>;
}
