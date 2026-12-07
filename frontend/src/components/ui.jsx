<<<<<<< HEAD
import { createContext, useContext, useState, useRef } from 'react';

// App puts a function here that opens the device details popup; any device name can call it
export const DeviceCtx = createContext(null);

export const Star = ({ a }) => showStar(a) ? <span className="w-star" title="Under warranty">★</span> : null;

export function DeviceLink({ a, children }) {
  const show = useContext(DeviceCtx);
  if (!show || !a || !a.id) return <>{children || a.name}<Star a={a} /></>;
  return <><button type="button" className="asset-link" title="Show details" onClick={e => { e.stopPropagation(); show(a.id); }}>{children || a.name}</button><Star a={a} /></>;
}

import { daysTo, iconFor, showStar } from '../utils';
=======
import { useState, useRef } from 'react';

import { daysTo, iconFor } from '../utils';
>>>>>>> 1180ff448194bcdc11bd209637ba8178b629820d

export function Switch({ on, onChange, disabled, labels = ['Working', 'Not working'] }) {
  return <button type="button" className={'switch' + (on ? ' on' : '')} disabled={disabled} onClick={() => onChange(!on)} title={on ? 'Click to mark ' + labels[1].toLowerCase() : 'Click to mark ' + labels[0].toLowerCase()}>
    <span className="knob" /><span className="switch-txt">{on ? labels[0] : labels[1]}</span></button>;
}

export const By = ({ name }) => name ? <span className="by">by {name}</span> : null;

// invoice file: a "View invoice" button that shows the file (image or PDF) in a popup
<<<<<<< HEAD
export function FileLink({ f, label = '👁 View invoice', thumb, className = '' }) {
=======
export function FileLink({ f }) {
>>>>>>> 1180ff448194bcdc11bd209637ba8178b629820d
  const [open, setOpen] = useState(false);
  if (!f) return null;
  const url = '/api/uploads/' + f.id, isPdf = /\.pdf$/i.test(f.id);
  return <>
<<<<<<< HEAD
    {thumb ? <button type="button" className={'thumb ' + className} title={'View ' + f.name} onClick={e => { e.stopPropagation(); setOpen(true); }}><img src={url} alt={f.name} loading="lazy" /></button>
      : <button type="button" className="file-link" title={f.name} onClick={e => { e.stopPropagation(); setOpen(true); }}>{label}</button>}
=======
    <button type="button" className="file-link" title={f.name} onClick={e => { e.stopPropagation(); setOpen(true); }}>👁 View invoice</button>
>>>>>>> 1180ff448194bcdc11bd209637ba8178b629820d
    {open && <div className="invoice-view" onClick={e => { e.stopPropagation(); if (e.target === e.currentTarget) setOpen(false); }}>
      <div className="invoice-box">
        <div className="invoice-head"><b>📎 {f.name}</b><span><a className="btn" href={url} target="_blank" rel="noopener noreferrer">Open in new tab</a>
          <button type="button" className="btn" onClick={() => setOpen(false)}>× Close</button></span></div>
        {isPdf ? <iframe title={f.name} src={url} /> : <img src={url} alt={f.name} />}
      </div>
    </div>}
  </>;
}

export function StatusTag({ s }) { const cls = { Available: 'available', Live: 'live', Assigned: 'assigned', Repair: 'repair', Dead: 'retired' }[s] || 'retired'; return <span className={'tag ' + cls}>{s}</span>; }

export function CondTag({ c }) { return c === 'Not Working' ? <span className="tag low">Not working</span> : <span className="tag available">Working</span>; }

// warranty shown as years only (it starts on the purchase date)
export const yearsText = y => y ? y + (Number(y) === 1 ? ' yr' : ' yrs') : '—';

export function Warranty({ a }) {
  if (!a.warrantyYears) return '—';
  const n = a.warranty ? daysTo(a.warranty) : null;
  return <>{yearsText(a.warrantyYears)}{n === null ? null : n < 0 ? <><br /><span className="tag low">Expired</span></> : n <= 60 ? <><br /><span className="tag repair">{n === 0 ? 'Ends today' : 'Ends in ' + n + 'd'}</span></> : <><br /><span className="tag available">Active</span></>}</>;
}

export function AssetName({ a, sep = ' ' }) {
<<<<<<< HEAD
  return <div className="asset-name">{a.photo ? <FileLink f={a.photo} thumb className="asset-icon" /> : <div className="asset-icon">{iconFor(a.category)}</div>}<div><strong><DeviceLink a={a} /></strong><small>{[a.brand, a.model].filter(Boolean).join(sep) || '—'}</small></div></div>;
=======
  return <div className="asset-name"><div className="asset-icon">{iconFor(a.category)}</div><div><strong>{a.name}</strong><small>{[a.brand, a.model].filter(Boolean).join(sep) || '—'}</small></div></div>;
>>>>>>> 1180ff448194bcdc11bd209637ba8178b629820d
}

export function Empty({ cols, text }) { return <tr><td colSpan={cols} className="empty">{text}</td></tr>; }

export function PageHead({ eyebrow, title, text, children }) {
  return <div className="page-head"><div><div className="eyebrow">{eyebrow}</div><h1>{title}</h1><p>{text}</p></div>{children && <div className="actions">{children}</div>}</div>;
}

export function Stat({ color, title, icon, value, foot }) {
  return <div className={'stat ' + color}><div className="stat-top">{title} {icon && <span className="stat-icon">{icon}</span>}</div><div className="stat-num">{value}</div><div className="stat-foot">{foot}</div></div>;
}

export function CatOptions({ db }) {
  const ct = c => db.catTypes[c] || 'Asset';
  return ['Asset', 'Component'].map(t => <optgroup key={t} label={t === 'Asset' ? 'Assets (complete devices)' : 'Components (parts & accessories)'}>{db.categories.filter(c => ct(c) === t).map(c => <option key={c}>{c}</option>)}</optgroup>);
}

export function MultiSelect({ options, value, onToggle, placeholder }) {
  const [open, setOpen] = useState(false);
  const ref = useRef();
  const label = value.length ? options.filter(([k]) => value.includes(k)).map(([, t]) => t).join(', ') : placeholder;
  return <div className="msel" ref={ref}>
    <button type="button" className={'field msel-btn' + (value.length ? '' : ' ph')} onClick={() => setOpen(o => !o)}><span>{label}</span><span>▾</span></button>
    {open && <div className="msel-menu">{options.map(([k, t]) => <label key={k} className="msel-opt"><input type="checkbox" checked={value.includes(k)} onChange={() => onToggle(k)} /><span>{t}</span></label>)}</div>}
  </div>;
}

<<<<<<< HEAD
export function Modal({ title, onClose, onSave, saveText = 'Save', children, wide, foot }) {
=======
export function Modal({ title, onClose, onSave, saveText = 'Save', children, wide }) {
>>>>>>> 1180ff448194bcdc11bd209637ba8178b629820d
  return <div className="modal-backdrop show" onClick={e => { if (e.target === e.currentTarget) onClose(); }}>
    <div className={'modal' + (wide ? ' wide' : '')}>
      <div className="modal-head"><h3>{title}</h3><button className="close" onClick={onClose}>×</button></div>
      <div className="modal-content">{children}</div>
<<<<<<< HEAD
      <div className="modal-foot">{foot || <><button className="btn" onClick={onClose}>Cancel</button>{onSave && <button className="btn primary" onClick={onSave}>{saveText}</button>}</>}</div>
=======
      <div className="modal-foot"><button className="btn" onClick={onClose}>Cancel</button>{onSave && <button className="btn primary" onClick={onSave}>{saveText}</button>}</div>
>>>>>>> 1180ff448194bcdc11bd209637ba8178b629820d
    </div>
  </div>;
}

export function Field({ label, full, children, id }) { return <div className={'form-group' + (full ? ' full' : '')}><label id={id}>{label}</label>{children}</div>; }

export function useForm(init) {
  const [f, setF] = useState(init);
  const bind = k => ({ value: f[k] ?? '', onChange: e => setF(o => ({ ...o, [k]: e.target.value })) });
  return [f, setF, bind];
}
