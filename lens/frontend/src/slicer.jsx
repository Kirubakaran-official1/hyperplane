// The slicer — ONE engine for every filter panel in Lens (owner 2026-12-11: "keep this slicer as the common engine; if I want a slicer anywhere
// in Lens it uses the same container / slicer code"). Like the owner's sample: a card per field with a select-all / clear box, the title, a
// search, a clear-filter icon (red while it filters), a ⋮ menu (sort, select all, clear), and a scrolling list of values — multi-select, ✓ on
// the chosen ones, each with its count. Slicers filter each other (as Power BI): a value's count is the rows it would show with the OTHER
// slicers as they are; values with none stay listed, dimmed. Nothing chosen = no filter.
//
// Use anywhere:
//   const sl = useSlicers(rows, [{ key: "market", title: "Market", get: r => r.market }, …], "live");   // "live" = remembered per page
//   <SlicerBar sl={sl} id="lv-slicers"/>        … then show sl.rows (the filtered rows)
// A def may give `label: v => text` and `order: [values]` (a fixed order; else A → Z).
import React, { useEffect, useMemo, useRef, useState } from "react";

const KEY = k => `lens_slicers_${k}`;
const EMPTY = "(blank)";

export function useSlicers(rows, defs, storeKey) {
  const [sel, setSel] = useState(() => {
    try { return (storeKey && JSON.parse(localStorage.getItem(KEY(storeKey)) || "{}")) || {}; } catch (e) { return {}; }
  });
  useEffect(() => { if (storeKey) try { localStorage.setItem(KEY(storeKey), JSON.stringify(sel)); } catch (e) { /* (private mode) */ } }, [sel, storeKey]);
  const val = (d, r) => { const v = d.get(r); return v == null || v === "" ? EMPTY : String(v); };
  const pass = (r, skip) => defs.every(d => d.key === skip || !(sel[d.key] || []).length || sel[d.key].includes(val(d, r)));
  const out = useMemo(() => {
    const list = rows || [];
    const slicers = defs.map(d => {
      const all = new Map(), cnt = new Map();
      for (const r of list) { const v = val(d, r); all.set(v, true); if (pass(r, d.key)) cnt.set(v, (cnt.get(v) || 0) + 1); }
      for (const v of sel[d.key] || []) all.set(v, true);                     // a chosen value stays listed even when no row has it now
      const items = [...all.keys()].map(v => ({ v, label: v === EMPTY ? "(none)" : d.label ? d.label(v) : v, n: cnt.get(v) || 0 }));
      const ord = d.order || [];
      items.sort((a, b) => (ord.indexOf(a.v) === -1 ? 999 : ord.indexOf(a.v)) - (ord.indexOf(b.v) === -1 ? 999 : ord.indexOf(b.v)) || a.label.localeCompare(b.label, "en", { numeric: true }));
      return { def: d, items, value: sel[d.key] || [] };
    });
    return { slicers, rows: list.filter(r => pass(r, null)) };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [rows, sel, defs]);
  const set = (k, v) => setSel(s => ({ ...s, [k]: v }));
  return { ...out, total: (rows || []).length, set, clearAll: () => setSel({}), active: defs.some(d => (sel[d.key] || []).length) };
}

const Ic = ({ d, size = 16 }) => <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">{d}</svg>;
const SEARCH = <><circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/></>;
const FUNNEL_X = <><path d="M3 4h14l-5.5 7v6l-3 2v-8z"/><path d="m16 15 5 5m0-5-5 5"/></>;
const DOTS = <><circle cx="12" cy="5" r="1.4"/><circle cx="12" cy="12" r="1.4"/><circle cx="12" cy="19" r="1.4"/></>;

export function Slicer({ title, items, value, onChange, id }) {
  const [q, setQ] = useState(""), [find, setFind] = useState(false), [menu, setMenu] = useState(false), [sort, setSort] = useState("def");
  const box = useRef(null), inp = useRef(null);
  useEffect(() => { if (find && inp.current) inp.current.focus(); }, [find]);
  useEffect(() => {
    if (!menu) return;
    const off = e => { if (box.current && !box.current.contains(e.target)) setMenu(false); };
    const esc = e => e.key === "Escape" && setMenu(false);
    document.addEventListener("mousedown", off); document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("mousedown", off); document.removeEventListener("keydown", esc); };
  }, [menu]);
  const on = new Set(value), active = value.length > 0;
  let shown = items.filter(x => !q || x.label.toLowerCase().includes(q.toLowerCase()));
  if (sort === "az") shown = [...shown].sort((a, b) => a.label.localeCompare(b.label, "en", { numeric: true }));
  if (sort === "za") shown = [...shown].sort((a, b) => b.label.localeCompare(a.label, "en", { numeric: true }));
  if (sort === "n") shown = [...shown].sort((a, b) => b.n - a.n);
  const toggle = v => onChange(on.has(v) ? value.filter(x => x !== v) : [...value, v]);
  const selectShown = () => onChange([...new Set([...value, ...shown.map(x => x.v)])]);
  return (<div className={`slc ${active ? "is-on" : ""}`} id={id} ref={box}>
    <div className="slc-h">
      <button type="button" className={`slc-all ${active ? "some" : ""}`} aria-label={active ? `Clear ${title}` : `Select every ${title} shown`}
        title={active ? "Clear this filter" : "Select all shown"} onClick={() => active ? onChange([]) : selectShown()}>{active ? "−" : ""}</button>
      {find ? <input ref={inp} className="slc-q" value={q} onChange={e => setQ(e.target.value)} placeholder={`Search ${title.toLowerCase()}…`}
        onKeyDown={e => { if (e.key === "Escape") { setQ(""); setFind(false); } }} aria-label={`Search ${title}`}/>
        : <b className="slc-t" title={title}>{title}</b>}
      <button type="button" className={`slc-i ${find ? "on" : ""}`} aria-label={`Search ${title}`} title="Search" onClick={() => { setFind(!find); if (find) setQ(""); }}><Ic d={SEARCH}/></button>
      <button type="button" className={`slc-i ${active ? "clear" : ""}`} aria-label={`Clear ${title} filter`} title={active ? "Clear this filter" : "No filter"}
        disabled={!active} onClick={() => onChange([])}><Ic d={FUNNEL_X}/></button>
      <button type="button" className="slc-i" aria-label={`${title} options`} aria-expanded={menu} onClick={() => setMenu(!menu)}><Ic d={DOTS}/></button>
      {menu && <div className="slc-menu" role="menu">
        {[["def", "Default order"], ["az", "Sort A → Z"], ["za", "Sort Z → A"], ["n", "Most first"]].map(([k, l]) =>
          <button key={k} type="button" role="menuitemradio" aria-checked={sort === k} className={sort === k ? "on" : ""} onClick={() => { setSort(k); setMenu(false); }}>{l}</button>)}
        <hr/>
        <button type="button" role="menuitem" onClick={() => { selectShown(); setMenu(false); }}>Select all shown</button>
        <button type="button" role="menuitem" disabled={!active} onClick={() => { onChange([]); setMenu(false); }}>Clear</button>
      </div>}
    </div>
    <div className="slc-list" role="listbox" aria-multiselectable="true" aria-label={title}>
      {shown.map(x => <button key={x.v} type="button" role="option" aria-selected={on.has(x.v)} className={`slc-v ${on.has(x.v) ? "on" : ""} ${x.n ? "" : "none"}`}
        data-v={x.v} onClick={() => toggle(x.v)} title={x.label}><span className="slc-l">{x.label}</span><small>{x.n}</small>{on.has(x.v) && <i aria-hidden="true">✓</i>}</button>)}
      {!shown.length && <p className="slc-empty">{q ? "No match" : "Nothing yet"}</p>}
    </div>
  </div>);
}

export function SlicerBar({ sl, id, title }) {
  return (<div className="card slc-bar" id={id}>
    <div className="slc-bar-h">{title && <b>{title}</b>}<span className="muted small" id={id ? `${id}-count` : undefined}>showing {sl.rows.length} of {sl.total}</span>
      {sl.active && <button type="button" className="ghost sm" id={id ? `${id}-clear` : undefined} onClick={sl.clearAll}>Clear all filters</button>}</div>
    <div className="slc-row">{sl.slicers.map(x => <Slicer key={x.def.key} id={id ? `${id}-${x.def.key}` : undefined} title={x.def.title} items={x.items} value={x.value}
      onChange={v => sl.set(x.def.key, v)}/>)}</div>
  </div>);
}

export const SLICER_CSS = `
.slc-bar{padding:10px 12px}.slc-bar-h{display:flex;align-items:center;gap:10px;margin:0 2px 8px}.slc-bar-h b{font:600 14px var(--sans)}
.slc-bar-h .ghost{margin-left:auto}
.slc-row{display:flex;gap:10px;overflow-x:auto;padding-bottom:4px}
.slc{flex:0 0 232px;display:flex;flex-direction:column;border:1px solid var(--b1);border-radius:10px;background:var(--s1);min-width:0;position:relative}
.slc-h{display:flex;align-items:center;gap:4px;padding:8px 8px 6px 10px;border-bottom:1px solid var(--b1);background:var(--s2);border-radius:10px 10px 0 0}
.slc-all{flex:none;width:16px;height:16px;border:1.5px solid var(--t2);border-radius:4px;background:none;padding:0;display:grid;place-items:center;font:700 13px/1 var(--sans);color:var(--acc);cursor:pointer}
.slc-all.some{border-color:var(--acc)}
.slc-t{flex:1;min-width:0;margin-left:6px;font:600 13.5px var(--sans);color:var(--t1);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.slc-q{flex:1;min-width:0;margin-left:6px;height:26px;padding:0 8px;border:1px solid var(--b2);border-radius:6px;background:var(--s1);color:var(--t1);font:13px var(--sans)}
.slc-i{flex:none;width:28px;height:28px;display:grid;place-items:center;border:0;border-radius:6px;background:none;color:var(--t2);cursor:pointer;padding:0}
.slc-i:hover:not(:disabled){background:var(--s1);color:var(--t1)}.slc-i:disabled{opacity:.45;cursor:default}
.slc-i.on{color:var(--acc)}.slc-i.clear{color:var(--acc)}
.slc-menu{position:absolute;top:40px;right:6px;z-index:30;min-width:170px;padding:4px;border:1px solid var(--b2);border-radius:8px;background:var(--s1);box-shadow:0 8px 24px rgba(0,0,0,.18)}
.slc-menu button{display:block;width:100%;text-align:left;border:0;background:none;padding:7px 10px;border-radius:6px;font:13px var(--sans);color:var(--t1);cursor:pointer}
.slc-menu button:hover:not(:disabled){background:var(--s2)}.slc-menu button.on{color:var(--acc);font-weight:600}.slc-menu button:disabled{opacity:.45}
.slc-menu hr{border:0;border-top:1px solid var(--b1);margin:4px 2px}
.slc-list{display:flex;flex-direction:column;gap:6px;padding:8px;max-height:196px;overflow-y:auto}
.slc-v{display:flex;align-items:center;gap:8px;width:100%;min-height:36px;padding:6px 10px;border:1px solid var(--b1);border-radius:6px;background:var(--s1);color:var(--t1);font:13.5px var(--sans);text-align:left;cursor:pointer}
.slc-v:hover{border-color:var(--b2)}.slc-v .slc-l{flex:1;min-width:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.slc-v small{color:var(--t3);font-size:11.5px;font-variant-numeric:tabular-nums}.slc-v i{font-style:normal;color:var(--acc);font-weight:700}
.slc-v.on{background:color-mix(in srgb,var(--acc) 8%,var(--s1));border-color:color-mix(in srgb,var(--acc) 35%,var(--b1))}
.slc-v.none{opacity:.5}.slc-empty{margin:6px 4px;color:var(--t3);font-size:12.5px}
#lv-slicers .slc{flex-basis:196px}#lv-slicers .slc-h{padding:6px 6px 5px 8px}#lv-slicers .slc-t{font-size:12.5px}
#lv-slicers .slc-list{gap:4px;padding:6px;max-height:150px}#lv-slicers .slc-v{min-height:28px;padding:4px 8px;font-size:12.5px}
@media (max-width:640px){.slc{flex-basis:200px}}
`;
