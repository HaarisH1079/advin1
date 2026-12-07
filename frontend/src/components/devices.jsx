import { AssignModal, ProductModal } from './modals';
<<<<<<< HEAD
import { TrashModal } from './trash';
import { AssetName, By, CondTag, DeviceLink, Empty, FileLink, Modal, Star, StatusTag, Warranty } from './ui';
import { iconFor, money, underWarranty } from '../utils';
=======
import { AssetName, By, CondTag, Empty, StatusTag, Warranty } from './ui';
>>>>>>> 1180ff448194bcdc11bd209637ba8178b629820d

export function AssignBtn({ a, ctx }) {
  const inInv = a && a.location === ctx.state.store && !a.employee && !['Repair', 'Dead'].includes(a.status);
  const go = () => { ctx.addToBasket([a.id]); try { localStorage.setItem('ad_assign_tab', 'inventory'); } catch (e) { /* ignore */ } ctx.go('assignments'); ctx.toast(a.name + ' is in the basket'); };
  return inInv ? <button className="btn primary" style={{ padding: '5px 12px', fontSize: 12 }} title="Put in the basket and open Assignments" onClick={go}>Assign</button> : null;
}

export function DeviceTable({ ctx, list, withSys, withEmp }) {
  const sysOf = id => ctx.state.db.systems.find(s => s.assetIds.includes(id));
  return <div className="table-wrap"><table><thead><tr><th>Device</th><th>Asset ID</th><th>Category</th><th>Serial number</th><th>Status</th><th>Condition</th><th>Warranty</th><th>Location</th>{withSys && <th>System</th>}{withEmp && <th>Assigned to</th>}<th>Actions</th></tr></thead>
    <tbody>{list.length ? list.map(x => <tr key={x.id}><td><AssetName a={x} /></td><td>{x.id}</td><td>{x.category}</td><td>{x.serial || '—'}</td><td><StatusTag s={x.status} /></td><td><CondTag c={x.condition} /></td><td><Warranty a={x} /></td><td>{x.location}</td>
      {withSys && <td>{sysOf(x.id)?.name || '—'}</td>}{withEmp && <td>{x.employee || '—'}</td>}
      <td><div className="row-actions"><button className="btn" onClick={() => ctx.open(<ProductModal ctx={ctx} id={x.id} />)}>✎ Edit</button><button className="icon-btn" title="Assign / shift" onClick={() => ctx.open(<AssignModal ctx={ctx} id={x.id} />)}>⇄</button></div></td></tr>)
      : <Empty cols={9 + (withSys ? 1 : 0) + (withEmp ? 1 : 0)} text="No devices registered." />}</tbody></table></div>;
}

export function History({ ctx, list }) {
  if (!list.length) return <div className="empty">No movement or assignment history yet.</div>;
<<<<<<< HEAD
  return <div className="history-list">{list.map((m, i) => { const a = ctx.state.db.assets.find(x => x.id === m.assetId); return <div className="history-item" key={i}><div className="history-dot" /><div><strong>{m.action} · {m.assetId}{a ? <> — <DeviceLink a={a} /></> : ''}</strong><p>{m.from || '—'} → {m.to || '—'}{m.notes ? ' · ' + m.notes : ''}</p><p>{m.date} <By name={m.by} /></p></div></div>; })}</div>;
}

// Details popup for one device (opened by clicking its name anywhere). Not working / Working and Dead buttons.
export function DeviceModal({ ctx, id, onClose }) {
  const { db, life } = ctx.state;
  const a = db.assets.find(x => x.id === id);
  if (!a) return <Modal title="Device" onClose={onClose}><p>This device no longer exists.</p></Modal>;
  const sys = db.systems.find(s => s.assetIds.includes(a.id));
  const moves = db.movements.filter(m => m.assetId === a.id).slice(-8).reverse();
  const dead = a.status === 'Dead', repair = a.status === 'Repair', broken = a.condition === 'Not Working';
  const setCond = c => ctx.run('POST', 'products/' + encodeURIComponent(a.id) + '/condition', { condition: c });
  const row = (k, v) => <div className="dv-row"><span>{k}</span><b>{v || v === 0 ? v : '—'}</b></div>;
  const l = life && life[a.id];
  return <Modal wide title="Device details" onClose={onClose} foot={<>
    <button className="btn" onClick={onClose}>Close</button>
    {!dead && <button className="btn" onClick={() => ctx.open(<ProductModal ctx={ctx} id={a.id} />)}>✎ Edit</button>}
    {!dead && (broken
      ? <button className="btn" disabled={repair} title={repair ? 'Resolve the open maintenance case first' : ''} onClick={() => setCond('Working')}>✓ Mark working</button>
      : <button className="btn warn" onClick={() => setCond('Not Working')}>⚠ Not working</button>)}
    {underWarranty(a) && <button className="btn" title="The gold star marks products under warranty" onClick={() => ctx.run('POST', 'products/' + encodeURIComponent(a.id) + '/star', { on: !!a.starOff })}>{a.starOff ? '★ Show star' : '☆ Remove star'}</button>}
    {!dead && <button className="btn danger-solid" onClick={() => ctx.open(<TrashModal ctx={ctx} ids={[a.id]} />)}>🗑 Dead</button>}
  </>}>
    <div className="dv-head">{a.photo ? <FileLink f={a.photo} thumb className="dv-photo" /> : <div className="asset-icon dv-icon">{iconFor(a.category)}</div>}
      <div><h2>{a.name}<Star a={a} /></h2><p>{a.id} · {a.category} · {[a.brand, a.model].filter(Boolean).join(' ') || '—'}</p>
        <div className="dv-tags"><StatusTag s={a.status} /><CondTag c={a.condition} />{a.invoiceFile && <FileLink f={a.invoiceFile} />}</div></div></div>
    {dead && <div className="notice">In Dead stock since {a.deadDate}{a.deadReason ? ': ' + a.deadReason : ''}{a.deadBy ? ' (by ' + a.deadBy + ')' : ''}.</div>}
    <div className="dv-grid">
      {row('Serial number', a.serial)}{row('Location', a.location)}
      {row('System', sys ? sys.name : '')}{row('Assigned to', a.employee ? a.employee + (a.dept ? ' · ' + a.dept : '') : '')}
      {row('Purchase date', a.purchaseDate)}{row('Purchase cost', a.purchaseCost ? money(a.purchaseCost) : '')}
      {row('Vendor', a.vendor)}{row('Invoice number', a.invoice)}
      {row('Warranty', a.warrantyYears ? <Warranty a={a} /> : '')}{row('Added by', a.addedBy ? a.addedBy + (a.addedOn ? ' · ' + a.addedOn : '') : '')}
      {l && row('Alive for', l.alive)}{l && row('In use', l.usagePct + '%')}
    </div>
    {a.notes && <div className="dv-notes"><span>Notes</span><p>{a.notes}</p></div>}
    <h4 className="dv-sub">Recent history</h4>
    {moves.length ? <div className="history-list">{moves.map((m, i) => <div className="history-item" key={i}><div className="history-dot" /><div><strong>{m.action}</strong>
      <p>{m.from || '—'} → {m.to || '—'}{m.notes ? ' · ' + m.notes : ''}</p><p>{m.date} <By name={m.by} /></p></div></div>)}</div> : <div className="empty">No history yet.</div>}
  </Modal>;
=======
  return <div className="history-list">{list.map((m, i) => { const a = ctx.state.db.assets.find(x => x.id === m.assetId); return <div className="history-item" key={i}><div className="history-dot" /><div><strong>{m.action} · {m.assetId}{a ? ' — ' + a.name : ''}</strong><p>{m.from || '—'} → {m.to || '—'}{m.notes ? ' · ' + m.notes : ''}</p><p>{m.date} <By name={m.by} /></p></div></div>; })}</div>;
>>>>>>> 1180ff448194bcdc11bd209637ba8178b629820d
}
