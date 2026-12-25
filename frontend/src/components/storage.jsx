import { useEffect, useState } from 'react';
import { api, enc } from '../api';
import { NameModal } from './modals';
import { DeviceLink, Field, Modal } from './ui';

// Cupboards > shelves > boxes, and the items kept in them (Inventory > Cupboards tab)
const kidsOf = (db, pid, kind) => (db.storage || []).filter(x => x.parent === pid && x.kind === kind);
const itemsIn = (db, pid) => (db.storeItems || []).filter(i => i.place === pid);
const label = (db, pid) => {
  const out = []; let x = (db.storage || []).find(y => y.id === pid);
  while (x) { out.unshift(x.name); const p = x.parent; x = (db.storage || []).find(y => y.id === p); }
  return out.join(' / ');
};

function CupboardModal({ ctx, cb }) {
  const [f, setF] = useState({ name: cb ? cb.name : 'Cupboard ' + ((ctx.state.db.storage || []).filter(x => x.kind === 'cupboard').length + 1), location: cb ? cb.location : '', notes: cb ? cb.notes : '' });
  const set = k => e => setF(o => ({ ...o, [k]: e.target.value }));
  const save = () => cb ? ctx.run('PUT', 'storage/' + enc(cb.id), f) : ctx.run('POST', 'storage/cupboard', f);
  return <Modal title={cb ? 'Edit cupboard' : 'Add cupboard'} onClose={ctx.close} onSave={save}>
    <div className="form-grid">
      <Field label="Cupboard name *"><input value={f.name} onChange={set('name')} autoFocus /></Field>
      <Field label="Where is it (room / location)"><input value={f.location} onChange={set('location')} placeholder="e.g. IT Room" list="cb-locs" />
        <datalist id="cb-locs">{[ctx.state.store, ...ctx.state.db.labs].map(l => <option key={l} value={l} />)}</datalist></Field>
      <Field label="Notes" full><input value={f.notes} onChange={set('notes')} /></Field>
    </div>
  </Modal>;
}

export function StoreItemModal({ ctx, item, place }) {
  const { db } = ctx.state;
  const it = item || {};
  const [f, setF] = useState({ place: it.place || place || '', name: it.name || '', quantity: it.quantity || '1', remarks: it.remarks || '',
    productId: it.productId || '', category: it.category || '', condition: it.condition || '' });
  const [linked, setLinked] = useState(!!it.productId);
  const set = k => e => setF(o => ({ ...o, [k]: e.target.value }));
  const places = (db.storage || []).filter(x => x.kind !== 'cupboard').map(x => ({ id: x.id, text: label(db, x.id) }));
  const used = new Set((db.storeItems || []).filter(x => x.id !== it.id && x.productId).map(x => x.productId));
  const prods = db.assets.filter(a => a.status !== 'Dead' && !used.has(a.id));
  const save = () => {
    const body = { ...f, productId: linked ? f.productId : '' };
    if (linked && !body.productId) return ctx.toast('Choose the product');
    return item ? ctx.run('PUT', 'storage/items/' + enc(item.id), body) : ctx.run('POST', 'storage/items', body);
  };
  return <Modal title={item ? 'Edit stored item' : 'Add item to storage'} onClose={ctx.close} onSave={save}>
    <div className="seg">{[[false, 'Any item (name + quantity)'], [true, 'A product from Inventory']].map(([k, t]) => <button key={t} type="button" className={'seg-btn' + (linked === k ? ' active' : '')} onClick={() => setLinked(k)}>{t}</button>)}</div>
    <div className="form-grid">
      <Field label="Shelf / box *" full><select value={f.place} onChange={set('place')}><option value="">Choose where it is kept…</option>{places.map(p => <option key={p.id} value={p.id}>{p.text}</option>)}</select></Field>
      {linked ? <Field label="Product *" full><select value={f.productId} onChange={e => { const a = db.assets.find(x => x.id === e.target.value); setF(o => ({ ...o, productId: e.target.value, name: a ? a.name : o.name })); }}>
        <option value="">Choose a product…</option>{prods.map(a => <option key={a.id} value={a.id}>{a.id} · {a.name}{a.serial ? ' · SN ' + a.serial : ''} ({a.location})</option>)}</select></Field>
        : <Field label="Item name *"><input value={f.name} onChange={set('name')} placeholder="e.g. ADSL Modem" autoFocus /></Field>}
      <Field label="Quantity"><input value={f.quantity} onChange={set('quantity')} placeholder="e.g. 5, 4 & 2, NA" /></Field>
      {!linked && <Field label="Type (optional)"><input value={f.category} onChange={set('category')} placeholder="e.g. Network, Cable, Tool" /></Field>}
      {!linked && <Field label="Condition (optional)"><select value={f.condition} onChange={set('condition')}><option value="">—</option><option>Working</option><option>Not Working</option><option>New</option><option>Empty</option></select></Field>}
      <Field label="Remarks" full><input value={f.remarks} onChange={set('remarks')} placeholder="e.g. working, n/w demo, empty" /></Field>
    </div>
  </Modal>;
}

function ItemRow({ ctx, it }) {
  const a = it.productId && ctx.state.db.assets.find(x => x.id === it.productId);
  const del = () => { if (confirm('Remove ' + it.name + ' from storage?')) ctx.run('DELETE', 'storage/items/' + enc(it.id)); };
  return <div className="st-item">
    <div className="st-name">{a ? <DeviceLink a={a} /> : it.name}{a && <small> {a.id}{a.serial ? ' · SN ' + a.serial : ''}</small>}{it.category && !a && <small> · {it.category}</small>}</div>
    <div className="st-qty">{it.quantity || '—'}</div>
    <div className="st-rem">{[it.condition, it.remarks].filter(Boolean).join(' · ') || ''}</div>
    <div className="row-actions"><button className="icon-btn" title="Edit / move" onClick={() => ctx.open(<StoreItemModal ctx={ctx} item={it} />)}>✎</button><button className="icon-btn" title="Remove" onClick={del}>×</button></div>
  </div>;
}

function Cupboard({ ctx, cb, q }) {
  const { db } = ctx.state;
  const adm = ctx.isAdmin;
  const addKid = (kind, parent) => ctx.open(<NameModal ctx={ctx} title={'Add ' + kind} label={kind === 'shelf' ? 'Shelf name' : 'Box name'}
    value={kind === 'shelf' ? 'Shelf ' + (kidsOf(db, parent, 'shelf').length + 1) : ''} placeholder={kind === 'box' ? 'e.g. Suitcase, Material box' : ''}
    onSave={name => ctx.run('POST', 'storage/' + kind, { name, parent })} />);
  const rename = x => ctx.open(<NameModal ctx={ctx} title={'Rename ' + x.kind} label="Name" value={x.name} onSave={name => ctx.run('PUT', 'storage/' + enc(x.id), { name })} />);
  const del = x => { if (confirm('Delete ' + x.kind + ' "' + x.name + '" and everything stored in it?')) ctx.run('DELETE', 'storage/' + enc(x.id)); };
  const match = it => !q || [it.name, it.remarks, it.productId, it.category].join(' ').toLowerCase().includes(q.toLowerCase());
  const shelves = kidsOf(db, cb.id, 'shelf');
  const count = shelves.reduce((n, sh) => n + itemsIn(db, sh.id).length + kidsOf(db, sh.id, 'box').reduce((m, bx) => m + itemsIn(db, bx.id).length, 0), 0);
  const tools = x => <span className="st-tools"><button className="icon-btn" title="Rename" onClick={() => rename(x)}>✎</button>{adm && <button className="icon-btn" title="Delete" onClick={() => del(x)}>×</button>}</span>;
  return <div className="panel st-cupboard">
    <div className="panel-head"><div><h3>🗄 {cb.name}</h3><small>{cb.location ? cb.location + ' · ' : ''}{shelves.length} shel{shelves.length === 1 ? 'f' : 'ves'} · {count} item{count === 1 ? '' : 's'}</small></div>
      <div className="row-actions">
        <a className="btn" href={'/api/reports/storage.xlsx?cupboard=' + enc(cb.id)}>⇩ Excel</a>
        <button className="btn" onClick={() => ctx.open(<StorageReport ctx={ctx} only={cb.id} />)}>🖨 Report</button>
        <button className="btn" onClick={() => ctx.open(<CupboardModal ctx={ctx} cb={cb} />)}>✎</button>{adm && <button className="btn" onClick={() => del(cb)}>×</button>}
        <button className="btn primary" onClick={() => addKid('shelf', cb.id)}>＋ Add shelf</button></div></div>
    {shelves.length ? shelves.map(sh => { const boxes = kidsOf(db, sh.id, 'box'), own = itemsIn(db, sh.id).filter(match);
      return <div className="st-shelf" key={sh.id}>
        <div className="st-shelf-head"><b>{sh.name}</b>{tools(sh)}<span className="st-gap" />
          <button className="btn" onClick={() => addKid('box', sh.id)}>＋ Box</button><button className="btn" onClick={() => ctx.open(<StoreItemModal ctx={ctx} place={sh.id} />)}>＋ Item</button></div>
        {own.map(it => <ItemRow key={it.id} ctx={ctx} it={it} />)}
        {boxes.map(bx => { const its = itemsIn(db, bx.id).filter(match); return <div className="st-box" key={bx.id}>
          <div className="st-box-head">📦 <b>{bx.name}</b>{tools(bx)}<span className="st-gap" /><button className="btn" onClick={() => ctx.open(<StoreItemModal ctx={ctx} place={bx.id} />)}>＋ Item</button></div>
          {its.length ? its.map(it => <ItemRow key={it.id} ctx={ctx} it={it} />) : <div className="st-empty">Empty box</div>}</div>; })}
        {!own.length && !boxes.length && <div className="st-empty">Nothing on this shelf yet.</div>}
      </div>; }) : <div className="empty">No shelves yet. Press “＋ Add shelf”.</div>}
  </div>;
}

export function Storage({ ctx }) {
  const { db } = ctx.state;
  const [q, setQ] = useState('');
  const cbs = (db.storage || []).filter(x => x.kind === 'cupboard');
  return <>
    <div className="panel st-bar"><div className="toolbar"><div className="filters"><div className="search"><input placeholder="Search stored items..." value={q} onChange={e => setQ(e.target.value)} /></div></div>
      <div className="row-actions">
        <a className="btn" href="/api/reports/storage.xlsx">⇩ Excel (all cupboards)</a>
        <button className="btn" disabled={!cbs.length} onClick={() => ctx.open(<StorageReport ctx={ctx} />)}>🖨 Storage report</button>
        <button className="btn" disabled={!(db.storage || []).some(x => x.kind !== 'cupboard')} onClick={() => ctx.open(<StoreItemModal ctx={ctx} />)}>＋ Add item</button>
        <button className="btn primary" onClick={() => ctx.open(<CupboardModal ctx={ctx} />)}>＋ Add cupboard</button></div></div></div>
    {cbs.length ? cbs.map(cb => <Cupboard key={cb.id} ctx={ctx} cb={cb} q={q} />)
      : <div className="panel"><div className="empty">No cupboards yet. Add a cupboard, then shelves inside it and boxes on the shelves.</div></div>}
  </>;
}

// The register as on paper: one table per cupboard, shelf written once with its items under it, every detail printed.
export function StorageReport({ ctx, only }) {
  const [rep, setRep] = useState(null);
  const [err, setErr] = useState('');
  useEffect(() => { api('GET', 'reports/storage' + (only ? '?cupboard=' + enc(only) : '')).then(setRep).catch(e => setErr(e.message)); }, [only]);
  const { db } = ctx.state;
  const cbs = (db.storage || []).filter(x => x.kind === 'cupboard' && (!only || x.id === only));
  return <Modal wide title="Storage report" onClose={ctx.close} foot={<>
    <button className="btn" onClick={ctx.close}>Close</button>
    <a className="btn" href={'/api/reports/storage.xlsx' + (only ? '?cupboard=' + enc(only) : '')}>⇩ Excel</a>
    <button className="btn primary" onClick={() => window.print()}>🖨 Print</button></>}>
    <div className="st-report print-area">
      <div className="st-rep-title"><h2>Storage register</h2><small>{ctx.state.today} · printed by {ctx.me && ctx.me.name}</small></div>
      {err ? <div className="notice bad">{err}</div> : !rep ? <div className="empty">Loading…</div> : cbs.map(cb => {
        const rows = rep.rows.filter(r => r[0] === cb.name);
        const groups = []; rows.forEach(r => { const g = groups[groups.length - 1]; if (g && g.shelf === r[2]) g.rows.push(r); else groups.push({ shelf: r[2], rows: [r] }); });
        return <div className="st-rep-cb" key={cb.id}>
          <h3>{cb.name}{cb.location ? <small> · {cb.location}</small> : null}</h3>
          <table><thead><tr><th>Location</th><th>Box</th><th>Name</th><th>Quantity</th><th>Remarks</th><th>Product ID</th><th>Type</th><th>Brand / model</th><th>Serial</th><th>Condition</th><th>Added by</th></tr></thead>
            <tbody>{groups.length ? groups.map(g => g.rows.map((r, i) => <tr key={g.shelf + i} className={i === 0 ? 'st-first' : ''}>
              {i === 0 && <td rowSpan={g.rows.length} className="st-shelf-cell">{g.shelf}</td>}
              <td>{r[3]}</td><td><b>{r[4]}</b></td><td>{r[5]}</td><td>{r[6]}</td><td>{r[7]}</td><td>{r[8]}</td><td>{r[9]}</td><td>{r[10]}</td><td>{r[11]}</td><td>{r[13]}{r[14] ? ' · ' + r[14] : ''}</td></tr>))
              : <tr><td colSpan={11} className="empty">Nothing stored in this cupboard.</td></tr>}</tbody></table></div>;
      })}
    </div>
  </Modal>;
}
