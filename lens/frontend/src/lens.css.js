// Lens's own styles (the home page), on top of the copied Hyperplane tokens
export const LENS_CSS = `
.la{max-width:1240px;margin:0 auto;padding:16px 16px 40px;display:flex;flex-direction:column;gap:14px}
.la-me{font-size:12.5px}
a.ghost{text-decoration:none;display:inline-flex;align-items:center}
.la-body{padding:16px}
@media (max-width:640px){.la{padding:12px 16px 32px}}
.bt{display:flex;flex-direction:column;gap:14px}
.bt-head h1{margin:0;font:600 24px/32px var(--sans);letter-spacing:-.02em}.bt-head p{margin:2px 0 0;font-size:13px}
.bt-card{padding:16px;display:flex;flex-direction:column;gap:10px;min-width:0}.bt-card h3{margin:0;font:600 15px/22px var(--sans)}.bt-card p{margin:0}
.bt-row{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
.bt-ta{width:100%;min-height:300px;border:1px solid var(--b2);border-radius:8px;background:var(--bg);color:var(--t1);padding:10px 12px;font:12px/1.55 ui-monospace,Menlo,Consolas,monospace;resize:vertical}
.bt-err{font-size:13px;color:var(--short);background:var(--shortd);border-radius:8px;padding:8px 12px;white-space:pre-wrap}
.bt-note{font-size:12.5px;color:var(--t2);background:var(--s2);border-radius:8px;padding:8px 12px;margin:0}
.bt-tw{overflow-x:auto}
.bt-t{width:100%;border-collapse:collapse;font-size:12.5px}
.bt-t th{text-align:left;font:600 11px/16px var(--sans);color:var(--t2);text-transform:uppercase;letter-spacing:.4px;padding:8px 10px;border-bottom:1px solid var(--b1);white-space:nowrap;background:var(--s2)}
.bt-t td{padding:9px 10px;border-bottom:1px solid var(--b1);vertical-align:top;white-space:nowrap}.bt-t tr:last-child td{border-bottom:0}
.bt-t td small{display:block;font-size:11.5px}.bt-t .num{text-align:right}.bt-wrap{white-space:normal!important;max-width:420px}
.bt-k{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:10px}
.bt-k>div{background:var(--s1);border:1px solid var(--b1);border-radius:12px;padding:12px 14px;display:flex;flex-direction:column;gap:2px}
.bt-k span{font:600 10.5px/14px var(--sans);letter-spacing:.05em;text-transform:uppercase;color:var(--t2)}
.bt-k b{font:700 20px/28px var(--sans)}.bt-k b em{font-style:normal;font-size:15px}.bt-k small{font-size:11.5px;color:var(--t2)}
.bt-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:12px}
.bt-st{display:inline-flex;padding:2px 9px;border-radius:999px;font:600 11.5px/18px var(--sans)}
.bt-st.ok{color:var(--long);background:var(--longd)}.bt-st.bad{color:var(--short);background:var(--shortd)}
.bt-st.wait{color:var(--mixed);background:var(--mixedd)}.bt-st.run{color:var(--acc);background:var(--adim)}
.bt-bar{height:6px;border-radius:999px;background:var(--s2);overflow:hidden;min-width:90px;margin-top:4px}.bt-bar i{display:block;height:100%;background:var(--acc)}
.bt-act{display:flex;gap:6px;justify-content:flex-end}
.primary.sm{min-height:28px;padding:2px 12px;font-size:12px;line-height:20px}
.up{color:var(--long)}.down{color:var(--short)}
`;
