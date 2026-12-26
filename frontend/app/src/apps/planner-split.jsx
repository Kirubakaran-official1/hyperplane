// The Planner dashboard's movable dividers (owner 2026-12-25: "like code, chat and terminal … the cross drag option to extend and contract"):
// To-do | Planner on top, Notes under both. Drag the upright line (To-do ↔ Planner), the level line (top ↔ Notes) or the point where they meet
// (all three at once). Double-click = the usual sizes. Arrow keys work too. The sizes are shares of the board, kept in this browser.
import React, { useEffect, useRef, useState } from "react";

export const SPLIT0 = [0.364, 0.575];
const GAP = 8, MIN = { l: 260, r: 340, t: 130, b: 52 };              // the least each part keeps (Notes: its heading line)
const num = (v, d) => (typeof v === "number" && v > 0.02 && v < 0.98 ? v : d);
export const readSplit = v => (Array.isArray(v) ? [num(v[0], SPLIT0[0]), num(v[1], SPLIT0[1])] : SPLIT0);
const clamp = (v, a, b) => Math.min(Math.max(v, a), Math.max(a, b));

export function SplitBoard({ value, onChange, children, id }) {
  const box = useRef(null), live = useRef(value), end = useRef(null);
  const [drag, setDrag] = useState(null);                             // "x" | "y" | "xy" while a line is held
  const vars = ([x, y]) => ({ "--plx": x, "--ply": y });
  const put = v => { live.current = v; const e = box.current; if (e) Object.entries(vars(v)).forEach(([k, n]) => e.style.setProperty(k, n)); };
  const fit = (x, y) => {                                             // px from the board's corner → shares, each part keeping its least size
    const r = box.current.getBoundingClientRect(), w = r.width - GAP, h = r.height - GAP;
    return [clamp(x, MIN.l, w - MIN.r) / w, clamp(y, MIN.t, h - MIN.b) / h];
  };
  const at = () => { const r = box.current.getBoundingClientRect(); return [live.current[0] * (r.width - GAP), live.current[1] * (r.height - GAP)]; };
  const done = v => { put(v); onChange(v); };

  const down = (e, k) => {
    if (e.button) return;
    e.preventDefault(); const el = e.currentTarget, r0 = box.current.getBoundingClientRect(), [sx, sy] = fit(...at());
    const x0 = sx * (r0.width - GAP), y0 = sy * (r0.height - GAP), px = e.clientX, py = e.clientY, was = live.current;
    let moved = false;
    try { el.setPointerCapture(e.pointerId); } catch { /* the pointer is gone */ }
    if (document.activeElement && document.activeElement.blur) document.activeElement.blur();   // (no keyboard focus from a drag: the colour goes when the pointer leaves)
    const move = m => {
      if (!moved && Math.abs(m.clientX - px) + Math.abs(m.clientY - py) < 3) return;
      moved = true;
      const v = fit(x0 + m.clientX - px, y0 + m.clientY - py);
      put([k === "y" ? was[0] : v[0], k === "x" ? was[1] : v[1]]);
    };
    const stop = ev => {
      el.removeEventListener("pointermove", move); ["pointerup", "pointercancel", "lostpointercapture"].forEach(n => el.removeEventListener(n, stop));
      document.documentElement.classList.remove("pl-drag", "pl-drag-x", "pl-drag-y", "pl-drag-xy"); end.current = null; setDrag(null);
      if (ev && ev.type === "pointercancel") put(was); else if (moved) onChange(live.current);
    };
    end.current = stop;
    el.addEventListener("pointermove", move); ["pointerup", "pointercancel", "lostpointercapture"].forEach(n => el.addEventListener(n, stop));
    document.documentElement.classList.add("pl-drag", `pl-drag-${k}`); setDrag(k);
  };
  useEffect(() => () => { if (end.current) end.current(null); }, []);
  const key = (e, k) => {
    const s = e.shiftKey ? 60 : 16, dx = { ArrowLeft: -s, ArrowRight: s }[e.key] || 0, dy = { ArrowUp: -s, ArrowDown: s }[e.key] || 0;
    if (e.key === "Home") { e.preventDefault(); reset(k); return; }
    if (!dx && !dy) return;
    e.preventDefault();                                                // (an arrow this line does not use must not scroll the page)
    if ((k === "x" && !dx) || (k === "y" && !dy)) return;
    const [x, y] = at(), v = fit(x + dx, y + dy), was = live.current;
    done([k === "y" ? was[0] : v[0], k === "x" ? was[1] : v[1]]);
  };
  const reset = k => done([k === "y" ? live.current[0] : SPLIT0[0], k === "x" ? live.current[1] : SPLIT0[1]]);
  const line = (k, label) => <div className={`pl-sash ${k} ${drag === k || drag === "xy" ? "on" : ""}`} id={`pl-sash-${k}`} role="separator" tabIndex={0} aria-label={label}
    aria-orientation={k === "x" ? "vertical" : k === "y" ? "horizontal" : undefined} aria-valuenow={Math.round(100 * value[k === "y" ? 1 : 0])} aria-valuemin={0} aria-valuemax={100}
    title={k === "xy" ? "Drag to resize all three · double-click for the usual sizes" : "Drag to resize · double-click for the usual size"}
    onPointerDown={e => down(e, k)} onDoubleClick={() => reset(k)} onKeyDown={e => key(e, k)}/>;
  return <div className="pl-dash" id={id} ref={box} style={vars(value)}>
    {children}
    {line("xy", "Resize To-do, Planner and Notes together")}{line("x", "Resize To-do and Planner")}{line("y", "Resize the top part and Notes")}
  </div>;
}
