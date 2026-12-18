// The Lens app's layout and pages (owner 2026-11-21: "treat the app like Hyperplane — side nav, Dashboard and Quants, the builder, the
// result page; sleek and easy"). The side rail copies Hyperplane's customer app (shell.css.js .sn): dark in both themes, cyan marker.
export const APP_CSS = `
.shell{--nav-w:216px;min-height:100vh;background:var(--bg)}
.shell-main{padding-left:var(--nav-w);min-width:0;transition:padding-left .2s ease}
/* leg lines and other categories: the reference categorical order (dataviz palette, validated light + dark) */
:root{--c1:#2a78d6;--c2:#eb6834;--c3:#1baf7a;--c4:#eda100;--c5:#e87ba4;--c6:#008300;--c7:#6250d6;--c8:#e34948}
:root[data-theme="dark"]{--c1:#3987e5;--c2:#d95926;--c3:#199e70;--c4:#c98500;--c5:#d55181;--c6:#008300;--c7:#9085e9;--c8:#e66767}
.sn{--rail:#1e2532;--rail-b:rgba(255,255,255,.07);--rail-t:#a7b2c3;--rail-h:rgba(255,255,255,.06);--rail-on:rgba(255,255,255,.12);--rail-acc:#22d3ee;
  position:fixed;left:0;top:0;bottom:0;z-index:30;width:var(--nav-w);display:flex;flex-direction:column;gap:4px;padding:12px 10px;background:var(--rail);
  border-right:1px solid var(--rail-b);color:var(--rail-t);transition:transform .25s ease,width .2s ease}
:root[data-theme="dark"] .sn{--rail:#0a1322;--rail-b:#1b2d48}
.sn-head{display:flex;align-items:center;gap:10px;padding:4px 4px 14px;margin-bottom:6px;border-bottom:1px solid var(--rail-b)}
.sn-head .brand-name{font-size:16px;color:#fff}.sn-head .brand-by{color:var(--rail-t)}
.sn-it{position:relative;display:flex;align-items:center;gap:11px;width:100%;min-height:42px;padding:0 12px;border:0;border-radius:8px;background:none;color:var(--rail-t);
  font:600 13px var(--sans);text-align:left;cursor:pointer;transition:background .15s,color .15s}
.sn-it:hover{background:var(--rail-h);color:#fff}
.sn-it.on{background:var(--rail-on);color:#fff}
.sn-it.on::before{content:"";position:absolute;left:-10px;top:8px;bottom:8px;width:4px;border-radius:0 4px 4px 0;background:var(--rail-acc)}
.sn-it.on svg{color:var(--rail-acc)}
.sn-it:focus-visible{outline:2px solid var(--rail-acc);outline-offset:1px}
.sn-fold{margin-left:auto;flex:none;width:28px;height:28px;display:grid;place-items:center;border:0;border-radius:7px;background:none;color:var(--rail-t);cursor:pointer}
.sn-fold:hover{background:var(--rail-h);color:#fff}.sn-fold:focus-visible{outline:2px solid var(--rail-acc)}
@media (min-width:901px){
  .shell.mini{--nav-w:68px}
  .shell.mini .sn-head{flex-direction:column;gap:10px;padding:4px 0 12px}
  .shell.mini .sn-fold{margin-left:0}
  .shell.mini .sn-brand,.shell.mini .sn-it span,.shell.mini .sn-foot{display:none}
  .shell.mini .sn-it{justify-content:center;padding:0}
}
.sn-foot{margin-top:auto;padding:10px 6px 2px;border-top:1px solid var(--rail-b);font-size:11px;line-height:1.5;color:var(--rail-t)}
.sn-scrim,.sn-burger{display:none}
.top{position:sticky;top:0;z-index:20;display:flex;align-items:center;gap:12px;min-height:56px;padding:0 20px;background:color-mix(in srgb,var(--bg) 92%,transparent);
  backdrop-filter:blur(8px);border-bottom:1px solid var(--b1)}
.top h2{margin:0;font:600 16px/22px var(--sans);flex:1;min-width:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
/* the page uses the whole width like Hyperplane (owner 2026-11-24: "keep the width dynamic, not a fixed width") */
.page{padding:16px 20px;display:flex;flex-direction:column;gap:14px;min-width:0}
.acct{position:relative}
.feed{position:relative}.feed-btn{display:flex;align-items:center;gap:7px;height:32px;padding:0 12px 0 10px;border:1px solid var(--b1);border-radius:999px;background:var(--s1);color:var(--t2);cursor:pointer;font:600 12px var(--sans);white-space:nowrap}
.feed-dot{display:inline-block;flex:none;width:9px;height:9px;border-radius:50%;background:var(--t3)}
.feed-btn.fd-ok .feed-dot{background:var(--long);box-shadow:0 0 0 3px color-mix(in srgb,var(--long) 22%,transparent);animation:feedpulse 2s ease-in-out infinite}
.feed-btn.fd-warn .feed-dot{background:var(--mixed,#d97706)}.feed-btn.fd-bad .feed-dot,.feed-dot.fd-bad{background:var(--short)}.feed-btn.fd-ok{color:var(--t1)}.feed-dot.fd-ok{background:var(--long)}
@keyframes feedpulse{50%{box-shadow:0 0 0 6px color-mix(in srgb,var(--long) 0%,transparent)}}
.feed-menu{width:300px}.feed-row{display:flex;align-items:flex-start;gap:10px;padding:8px 10px}.feed-row .feed-dot{margin-top:5px;animation:none;box-shadow:none;width:9px;height:9px}
.feed-row span{display:flex;flex-direction:column;gap:2px;min-width:0}.feed-row b{font-size:13px}.feed-row small{font-size:12px;color:var(--t2);overflow-wrap:anywhere}
.feed-hint{display:block;margin:4px 10px 6px;padding:8px 10px;border-radius:8px;background:var(--s2);font-size:12px;color:var(--t2);line-height:1.45}
@media (prefers-reduced-motion:reduce){.feed-dot{animation:none!important}}
.acct-btn{display:flex;align-items:center;gap:8px;height:36px;padding:0 10px 0 4px;border:1px solid var(--b1);border-radius:999px;background:var(--s1);color:var(--t1);cursor:pointer;font:600 12.5px var(--sans)}
.acct-av{width:28px;height:28px;border-radius:50%;display:grid;place-items:center;background:var(--adim);color:var(--acc);font:700 12px var(--sans)}
.acct-menu{position:absolute;right:0;top:44px;width:250px;max-width:calc(100vw - 16px);background:var(--s1);border:1px solid var(--b1);border-radius:12px;
  box-shadow:0 18px 48px -18px rgba(15,27,45,.35);padding:6px;z-index:40}
.acct-who{padding:10px 10px 8px;border-bottom:1px solid var(--b1);margin-bottom:4px}.acct-who b{display:block;font-size:13.5px}.acct-who span{font-size:12px;color:var(--t2)}
.acct-it{display:flex;align-items:center;gap:10px;width:100%;padding:9px 10px;border:0;border-radius:8px;background:none;color:var(--t1);font:500 13px var(--sans);cursor:pointer;text-align:left}
.acct-it:hover{background:var(--s2)}
.modal-back{position:fixed;inset:0;z-index:60;background:rgba(6,11,20,.45);display:grid;place-items:center;padding:16px}
.modal{width:100%;max-width:560px;max-height:calc(100vh - 32px);overflow:auto;background:var(--s1);border-radius:14px;box-shadow:0 30px 70px -20px rgba(15,27,45,.45)}
.modal-h{display:flex;align-items:center;gap:10px;padding:14px 18px;border-bottom:1px solid var(--b1)}.modal-h h3{margin:0;flex:1;font:600 16px var(--sans)}
.modal-b{padding:16px 18px;display:flex;flex-direction:column;gap:12px}.modal-f{display:flex;gap:8px;justify-content:flex-end;padding:12px 18px;border-top:1px solid var(--b1)}
.x{width:32px;height:32px;border:0;border-radius:8px;background:none;color:var(--t2);font-size:18px;cursor:pointer}.x:hover{background:var(--s2)}
.modal.wide{max-width:1180px}
.opt-now{display:flex;flex-wrap:wrap;gap:4px 16px;align-items:center;background:var(--s2);border-radius:8px;padding:8px 12px;font-size:12.5px;color:var(--t2);margin-bottom:8px}.opt-now b{color:var(--t1)}
.tg{font:600 10.5px var(--sans);font-style:normal;border-radius:999px;padding:1px 7px;margin-left:4px}.tg.ok{background:var(--adim);color:var(--long)}.tg.bad{background:#fde8e8;color:var(--short)}
.opt-tags{display:inline-flex;gap:2px}table.sw-t td{padding:4px 9px}table.sw-t th{padding:7px 9px}table.sw-t td .sm{min-height:24px;padding:1px 8px;line-height:18px;font-size:12px}.now-vs td,.now-vs th{padding:6px 10px;font-size:12.5px}.now-vs tr.picked td{background:var(--adim)}
.chk-fld .chk{display:flex;align-items:center;gap:6px;font-weight:500}
.opt-prog{display:flex;flex-direction:column;gap:8px;margin:6px 0}.pg-row{display:grid;grid-template-columns:repeat(auto-fit,minmax(120px,1fr));gap:8px}
.pg-c{background:var(--s2);border-radius:8px;padding:7px 10px;display:flex;flex-direction:column}.pg-c span{font-size:11.5px;color:var(--t3)}.pg-c b{font:600 16px var(--sans);font-variant-numeric:tabular-nums}.qd .modal-b{background:var(--s2);gap:14px}
.qd-card{background:var(--s1);border:1px solid var(--b1);border-radius:10px;padding:14px 18px}.qd-card h4{margin:0 0 10px;font:600 17px var(--sans);padding-bottom:10px;border-bottom:1px solid var(--b1)}
.qd-row{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px}.qd-f{display:flex;flex-direction:column;gap:3px}.qd-f span{font-size:12.5px;color:var(--t3)}.qd-f b{font:500 16px var(--sans);color:var(--t1)}
.qd-ind{padding:8px 0;display:flex;flex-wrap:wrap;gap:4px 12px;align-items:baseline;font-size:13px;color:var(--t2)}.qd-ind+.qd-ind{border-top:1px dashed var(--b1)}
.qd-type{font:600 15px var(--sans);color:var(--t1)}.qd-kv b{color:var(--t1);font-weight:600}
.qd-badge{font:600 10.5px var(--sans);font-style:normal;padding:1px 6px;border-radius:4px;color:#fff;background:#4f5fbf}.qd-badge.equity{background:#a8892a}.qd-badge.option{background:#2f8f6b}
.qd-case h5,.qd-adj h5{margin:12px 0 6px;font:700 15px var(--sans);color:var(--t1)}
.qd-g{display:grid;grid-template-columns:150px 1fr;gap:12px;align-items:center;margin:8px 0}.qd-g>span{font-size:13px;color:var(--t3)}@media(max-width:700px){.qd-g{grid-template-columns:1fr;gap:4px}}
.qd-box{border:1px solid var(--b1);border-radius:6px;padding:10px 14px;font-size:13.5px;line-height:2;color:var(--t1)}
.qd-t{white-space:nowrap;margin-right:10px;display:inline-block}.qd-g>*{min-width:0}.qd-t u{font-weight:600;text-underline-offset:3px;margin:0 2px}.qd-j{margin-right:8px;font-weight:700}
.qd-tag{font:600 10.5px var(--sans);background:#6b7590;color:#fff;border-radius:4px;padding:1px 5px}
.qd-pills{display:flex;flex-wrap:wrap;gap:6px}.qd-pill{background:var(--s2);border:1px solid var(--b1);border-radius:999px;padding:3px 12px;font-size:13px;color:var(--t2)}.qd-pill b{color:var(--t1)}
.qd-sub{margin-left:6px;font-size:11px;border:1px solid var(--b1);border-radius:999px;padding:0 6px;background:var(--s1)}
.fld{display:flex;flex-direction:column;gap:4px;font:600 12px/16px var(--sans);color:var(--t2);min-width:0}
.fld input,.fld select{min-height:36px;font-size:13.5px;font-weight:500}
.fld .fe{font-weight:600;color:var(--short)}
.g2{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:12px}
.seg{display:inline-flex;border:1px solid var(--b2);border-radius:999px;overflow:hidden;flex:none}
.seg button{border:0;background:var(--s1);color:var(--t2);font:600 12px var(--sans);padding:7px 14px;cursor:pointer}
.seg button.on{background:var(--ds-action-bg,var(--acc));color:#fff}
.ghost.sm,.primary.sm{min-height:30px;padding:3px 12px;font-size:12px;line-height:20px}
.chip{display:inline-flex;align-items:center;gap:6px;padding:3px 10px;border-radius:999px;font:600 11.5px/18px var(--sans);background:var(--s2);color:var(--t2);white-space:nowrap}
.chip.ok{background:var(--longd);color:var(--long)}.chip.bad{background:var(--shortd);color:var(--short)}.chip.wait{background:var(--mixedd);color:var(--mixed)}.chip.run{background:var(--adim);color:var(--acc)}
.card{background:var(--s1);border:1px solid var(--b1);border-radius:12px}
.c-pad{padding:16px;display:flex;flex-direction:column;gap:12px;min-width:0}
.c-pad>h3,.c-h h3{margin:0;font:600 15px/22px var(--sans)}
.c-h{display:flex;align-items:center;gap:10px;flex-wrap:wrap}.c-h h3{flex:1}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px}
.tile{background:var(--s1);border:1px solid var(--b1);border-radius:12px;padding:14px 16px;display:flex;flex-direction:column;gap:3px;min-width:0}
.tile.pick{text-align:left;cursor:pointer;font:inherit;color:inherit}.tile.pick:hover{border-color:var(--b2)}.tile.pick.on{border-color:var(--acc);box-shadow:inset 3px 0 0 var(--acc)}
.tile span{font:600 11px/15px var(--sans);letter-spacing:.04em;text-transform:uppercase;color:var(--t2)}
.tile b{font:700 22px/30px var(--sans);color:var(--t1)}.tile small{font-size:12px;color:var(--t2)}.tile em{font-style:normal}
.up{color:var(--long)!important}.down{color:var(--short)!important}
.tw{overflow-x:auto}
.t{width:100%;border-collapse:collapse;font-size:13px}
.t th{text-align:left;font:600 11px/16px var(--sans);color:var(--t2);text-transform:uppercase;letter-spacing:.04em;padding:9px 12px;border-bottom:1px solid var(--b1);white-space:nowrap;background:var(--s2)}
.t td{padding:10px 12px;border-bottom:1px solid var(--b1);vertical-align:middle;white-space:nowrap}.t tr:last-child td{border-bottom:0}
.t td small{display:block;font-size:11.5px;color:var(--t2)}.t .num{text-align:right}
.t tr.click{cursor:pointer}.t tr.click:hover td{background:var(--s2)}
.empty{padding:28px;text-align:center;color:var(--t2);font-size:13px}
.err-box{font-size:13px;color:var(--short);background:var(--shortd);border-radius:8px;padding:9px 12px;white-space:pre-wrap}
.note{font-size:12.5px;color:var(--t2);background:var(--s2);border-radius:8px;padding:9px 12px;margin:0;line-height:1.5}
.bar{height:6px;border-radius:999px;background:var(--s2);overflow:hidden;min-width:90px;margin-top:4px}.bar i{display:block;height:100%;background:var(--acc)}
.star{border:0;background:none;cursor:pointer;font-size:17px;line-height:1;color:var(--t3);padding:2px}.star.on{color:#f5b301}
.row{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.q-t .acts{flex-wrap:nowrap}
.q-pick{width:16px;height:16px;margin:0;cursor:pointer}.q-pick:disabled{cursor:not-allowed;opacity:.4}.t tr.picked td{background:var(--adim)}
.pick-bar{position:sticky;bottom:14px;z-index:12;display:flex;align-items:center;flex-wrap:wrap;gap:8px 12px;padding:10px 14px;background:var(--s1);border:1px solid var(--accb);
  border-radius:12px;box-shadow:0 18px 40px -18px rgba(15,27,45,.45)}.pick-bar .muted{flex:1;min-width:180px}
.more{position:relative;display:inline-block}
.more-m{position:absolute;right:0;top:34px;z-index:15;min-width:160px;display:flex;flex-direction:column;padding:6px;background:var(--s1);border:1px solid var(--b1);border-radius:10px;
  box-shadow:0 14px 36px -16px rgba(15,27,45,.4)}
.more-m button{border:0;background:none;text-align:left;padding:8px 10px;border-radius:7px;font:500 13px var(--sans);color:var(--t1);cursor:pointer}.more-m button:hover{background:var(--s2)}
.acts{display:flex;gap:6px;justify-content:flex-end;flex-wrap:wrap}
.h1{margin:0;font:600 24px/32px var(--sans);letter-spacing:-.02em}
.qgrid{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:12px}
.qc{display:flex;flex-direction:column;gap:8px;padding:14px 16px;text-align:left;cursor:pointer;color:var(--t1);font:inherit;transition:border-color .15s,box-shadow .15s}
.qc:hover{border-color:var(--accb);box-shadow:0 10px 30px -18px rgba(15,27,45,.35)}
.qc-h{display:flex;align-items:center;gap:8px;justify-content:space-between}.qc-h b{font-size:14px}
.qc-m{display:grid;grid-template-columns:repeat(4,1fr);gap:6px}.qc-m span{display:block;font-size:10.5px;color:var(--t2);text-transform:uppercase;letter-spacing:.04em}.qc-m b{font-size:14px}
.fchip{border:1px solid var(--b2);background:var(--s1);color:var(--t2);font:600 12px var(--sans);padding:6px 12px;border-radius:999px;cursor:pointer}
.fchip.on{border-color:var(--acc);color:var(--acc);background:var(--adim)}
.q-search{max-width:260px;margin-left:auto;min-height:36px}
.ind-row{display:flex;align-items:center;gap:8px 10px;flex-wrap:wrap;padding:9px 12px;border:1px solid var(--b1);border-radius:10px;font-size:13px}
.ind-row.unused{border-style:dashed;opacity:.8}.tg-unused{font-size:11px;font-weight:600;padding:2px 8px;border-radius:999px;background:var(--s2);color:var(--t2);border:1px solid var(--b1)}
.unused-list{margin:8px 0 0;padding-left:18px;max-height:260px;overflow:auto;font-size:13px;line-height:1.7}
.kv{background:var(--s2);border-radius:6px;padding:3px 8px;font-size:12px;color:var(--t2)}.kv b{color:var(--t1)}
.cond{border-radius:10px;padding:12px;display:flex;flex-direction:column;gap:8px}
.cond.entry{background:color-mix(in srgb,var(--long) 7%,var(--s1));border:1px solid color-mix(in srgb,var(--long) 25%,transparent)}
.cond.exit{background:color-mix(in srgb,var(--short) 6%,var(--s1));border:1px solid color-mix(in srgb,var(--short) 22%,transparent)}
.cond-h{display:flex;align-items:baseline;gap:10px}.cond-h b{font-size:13.5px}
.cond.entry .cond-h b{color:var(--long)}.cond.exit .cond-h b{color:var(--short)}
.cond-row{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.cond>.ghost.sm{align-self:flex-start}
/* the metric cards: label + "i", the number (and its grade), one line under it */
.mgrid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px}
.mt{background:var(--s1);border:1px solid var(--b1);border-radius:12px;padding:12px 14px;display:flex;flex-direction:column;gap:4px;min-width:0}
.mt-h{display:flex;align-items:center;gap:6px}.mt-h>span:first-child{flex:1;font:600 11px/15px var(--sans);letter-spacing:.04em;text-transform:uppercase;color:var(--t2)}
.mt-v{display:flex;align-items:baseline;gap:4px 10px;flex-wrap:wrap}.mt-v b{font:700 20px/28px var(--sans);color:var(--t1)}
.mt-v b em{font-style:normal;font-size:13px;font-weight:600;color:var(--t2)}.mt-v b.sm2{font-size:15px}.dd-note{margin:2px 0 6px;font-size:12.5px;line-height:1.5;color:var(--t2)}.dd-note b{color:var(--mixed,#d97706)}.dd-sw{display:inline-block;width:12px;height:12px;border-radius:3px;vertical-align:-2px;margin-right:6px;background:color-mix(in srgb,var(--mixed,#d97706) 30%,transparent)}.dd-tip{display:block;margin-top:2px;color:var(--mixed,#d97706);font-weight:600}.mt-v b.dd-cyc{color:var(--mixed,#d97706)}.mt-v b.dd-cyc em{color:inherit;opacity:.85}.mt-v .chip{align-self:center}
.mt small{font-size:12px;color:var(--t2)}
@media (max-width:1100px){.mgrid{grid-template-columns:repeat(2,minmax(0,1fr))}}
.info{display:inline-flex;flex:none}
.info-b{width:18px;height:18px;padding:0;border-radius:50%;border:1px solid var(--b2);background:var(--s1);color:var(--t2);font:italic 700 11px/1 Georgia,serif;cursor:pointer;display:grid;place-items:center}
.info-t{width:100%;border-collapse:collapse;margin:6px 0;font-size:12px;line-height:1.35}.info-t th,.info-t td{text-align:left;vertical-align:top;padding:5px 6px;border-bottom:1px solid var(--b1)}.info-t th{font-size:10px;text-transform:uppercase;letter-spacing:.4px;color:var(--t2);font-weight:700}.info-t td:first-child{font-weight:600;white-space:nowrap}.info-t tr:last-child td{border-bottom:0}
.info-b:hover,.info-b[aria-expanded="true"]{border-color:var(--acc);color:var(--acc)}
.info-pop{position:fixed;z-index:70;display:block;background:var(--s1);border:1px solid var(--b1);border-radius:10px;padding:10px 12px;box-shadow:0 16px 40px -16px rgba(15,27,45,.45);
  font:400 12.5px/1.55 var(--sans);color:var(--t1);text-transform:none;letter-spacing:0;white-space:normal;text-align:left}
.chk{display:inline-flex;align-items:center;gap:6px;font:600 12.5px var(--sans);color:var(--t2);cursor:pointer}.chk input{width:15px;height:15px;margin:0}
.leg-pick{display:inline-flex;align-items:center;gap:6px;font:600 12.5px var(--sans);color:var(--t2)}.leg-pick select{width:auto;max-width:320px;min-height:32px}
.c-h.sub{margin-top:10px}.c-h.sub h4{margin:0;flex:1;font:600 13px var(--sans);color:var(--t2)}.c-h.sub .seg button{padding:5px 12px}
.kvg{display:grid;grid-template-columns:repeat(auto-fill,minmax(170px,1fr));gap:10px 16px}
.kvg>span{display:flex;flex-direction:column;gap:2px;font:600 11.5px var(--sans);color:var(--t2)}.kvg b{font-size:14px;color:var(--t1);font-weight:700}
/* profit and loss by month: the year × month heat grid across the card, a month's details under it */
.heat-g{display:grid;gap:4px}.heat-y,.heat-m{font-size:11.5px;color:var(--t2);align-self:center;text-align:center}
.heat-c{position:relative;height:40px;border:0;border-radius:6px;padding:0;cursor:pointer;outline-offset:2px}
.heat-c:disabled{cursor:default}.heat-c:not(:disabled):hover,.heat-c.on{outline:2px solid var(--t1)}
.heat-tip{position:absolute;z-index:5;bottom:calc(100% + 6px);left:50%;transform:translateX(-50%);pointer-events:none;display:flex;flex-direction:column;align-items:flex-start;
  white-space:nowrap;background:var(--s1);border:1px solid var(--b1);border-radius:8px;padding:6px 10px;box-shadow:0 8px 24px -12px rgba(15,27,45,.4);font:500 12px var(--sans);color:var(--t1)}
.heat-k{display:flex;align-items:center;flex-wrap:wrap;gap:8px;margin-top:10px;font-size:12px}.heat-k i{width:120px;height:8px;border-radius:4px}
.mp-detail{margin-top:12px;border:1px solid var(--b1);border-radius:10px;padding:10px 14px 14px;background:var(--s2);display:flex;flex-direction:column;gap:8px}
.mp-detail h4{margin:0;flex:1;font:600 14px var(--sans)}
@media (max-width:640px){.heat-c{height:30px}.heat-g{gap:3px}}
/* the trades: best · worst moment, the chart button, illiquid */
.pk{display:inline-flex;flex-direction:column;align-items:flex-end;font-size:11.5px;line-height:15px;vertical-align:middle;margin-right:8px}
.ic-btn{width:30px;height:30px;padding:0;border:1px solid var(--b1);border-radius:8px;background:var(--s1);color:var(--t2);cursor:pointer;display:inline-grid;place-items:center;vertical-align:middle}
.ic-btn:hover{color:var(--acc);border-color:var(--accb)}
.chip.tag{margin-left:6px;padding:1px 7px;font-size:10.5px;line-height:15px}
.t tr.illq td{background:color-mix(in srgb,var(--mixed) 6%,transparent)}
.leg-l em{font-style:normal;font-weight:600}
.modal.wide{max-width:980px}
.goal-list{display:flex;flex-wrap:wrap;gap:6px}
.goal{display:inline-flex;align-items:center;gap:6px;padding:4px 6px 4px 10px;border:1px solid var(--accb);background:var(--adim);border-radius:999px;font:600 12.5px var(--sans);color:var(--t1)}
.goal b{display:grid;place-items:center;width:18px;height:18px;border-radius:50%;background:var(--acc);color:#fff;font-size:11px}
.goal em{font-style:normal;font-weight:600;color:var(--t2);font-size:11.5px}
.goal button{border:0;background:none;color:var(--t2);cursor:pointer;width:22px;height:22px;border-radius:6px;font-size:13px}.goal button:hover:not(:disabled){background:var(--s2)}
.goal button:disabled{opacity:.3;cursor:default}
/* the optimiser */
.opt-k td{padding:8px 12px}.rng{display:inline-flex;align-items:center;gap:6px;font-size:12.5px;color:var(--t2);white-space:nowrap}
.rng input{width:78px;min-height:32px;font-size:13px}.tf-pick{display:inline-flex;gap:4px;flex-wrap:wrap}.tf-pick .fchip{padding:4px 9px}
.opt-foot{gap:10px}.opt-total{flex:1;min-width:220px;font-size:13px;color:var(--t2)}.opt-total b{color:var(--t1)}
.opt-chips{display:flex;flex-wrap:wrap;gap:6px}
.adj-fams{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:8px;margin:8px 0 10px}.adj-fam{display:flex;align-items:flex-start;gap:10px;padding:10px 12px;border:1px solid var(--b1);border-radius:10px;cursor:pointer;min-width:0}.adj-fam>span:nth-child(2){display:flex;flex-direction:column;gap:2px;min-width:0;flex:1}.adj-fam.on{border-color:var(--acc);background:color-mix(in srgb,var(--acc) 8%,transparent)}.adj-fam.off{opacity:.55;cursor:not-allowed}.adj-sh{display:flex;align-items:center;gap:4px;font-size:12px;color:var(--t2);white-space:nowrap}.adj-sh input{width:58px}.adj-words{margin:0 0 10px;padding-left:18px;display:flex;flex-direction:column;gap:4px;line-height:1.45}.adj-tiles{margin:12px 0}.adj-tiles .tile b{font-size:18px;line-height:26px}.adj-tiles .tile small{font-size:12px}#adj-table .adj-rng{white-space:nowrap;min-width:130px}#adj-stats-pick{flex-wrap:wrap}#adj-stats-t td:first-child{min-width:220px}#adj-alts-t td:nth-child(2){min-width:260px;max-width:420px}#adj-mode-list .down,#adj-mode-list .up{font-weight:600}.adj-own{margin:4px 0 10px;padding:10px 12px;border:1px solid var(--b1);border-radius:10px}.adj-own ul{margin:6px 0 0;padding-left:18px;display:flex;flex-direction:column;gap:6px}.adj-own li.on>b{color:var(--acc)}.adj-own li small{line-height:1.45}.adj-fam em.chip{align-self:flex-start;font-style:normal;white-space:normal;max-width:100%;margin:2px 0;line-height:1.35}.adj-mode-box{border:1px solid var(--b1);border-radius:10px;padding:10px 12px;margin:2px 0 10px;display:flex;flex-direction:column;gap:10px}#adj-sensed li small{line-height:1.45}
.opt-verdict{border-left:4px solid var(--t3)}.opt-verdict.v-ok{border-left-color:var(--long)}.opt-verdict.v-wait{border-left-color:var(--mixed,#d97706)}.opt-verdict.v-bad{border-left-color:var(--short)}.opt-verdict h3{font-size:17px}.opt-say{margin:4px 0 8px;font-size:13.5px;line-height:1.5;color:var(--t1)}.opt-checks{list-style:none;margin:0 0 8px;padding:0;display:grid;grid-template-columns:repeat(auto-fit,minmax(min(360px,100%),1fr));gap:6px 18px}.opt-checks li{display:flex;gap:8px;font-size:13px;line-height:1.45;align-items:flex-start}.opt-checks li i{font-style:normal;font-weight:700;flex:0 0 18px;height:18px;border-radius:50%;display:inline-flex;align-items:center;justify-content:center;font-size:11px;margin-top:1px}.opt-checks li.ok i{background:color-mix(in srgb,var(--long) 18%,transparent);color:var(--long)}.opt-checks li.no i{background:color-mix(in srgb,var(--short) 18%,transparent);color:var(--short)}.opt-checks.sm{grid-template-columns:1fr}.opt-checks.sm li{font-size:12.5px}.opt-sel-h{gap:8px;align-items:center;flex-wrap:wrap;margin:8px 0}.opt-sel-h>b{font-size:14px}.opt-vs{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px;align-items:start;margin-top:12px}.opt-tbox{border:1px solid var(--b1);border-radius:10px;padding:10px 12px;min-width:0}.opt-tbox-h{gap:8px;align-items:baseline;margin-bottom:6px}.opt-tbox .tw{max-height:300px;overflow:auto}.opt-tbox thead th{position:sticky;top:0;background:var(--s1);z-index:1}.opt-v1{display:flex;flex-wrap:wrap;align-items:center;gap:8px 12px}.opt-v1>b{font-size:15px}.opt-v1>.primary{margin-left:auto}.opt-dot{width:10px;height:10px;border-radius:50%;background:var(--t3);flex:0 0 10px}.v-ok .opt-dot{background:var(--long)}.v-wait .opt-dot{background:var(--mixed,#d97706)}.v-bad .opt-dot{background:var(--short)}.opt-pills{list-style:none;margin:0;padding:0;display:flex;flex-wrap:wrap;gap:6px}.opt-pills li{font-size:12px;font-weight:600;padding:3px 10px;border-radius:999px;cursor:default}.opt-pills li.ok{background:color-mix(in srgb,var(--long) 13%,transparent);color:var(--long)}.opt-pills li.no{background:color-mix(in srgb,var(--short) 13%,transparent);color:var(--short)}.opt-verdict.c-pad{padding-top:10px;padding-bottom:10px}.ins-row{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px;margin:10px 0 12px}.ins{background:var(--s2);border-radius:10px;padding:10px 12px;border-left:3px solid var(--t3);display:flex;flex-direction:column;gap:2px;min-width:0}.ins>span{font-size:12px;color:var(--t2)}.ins>b{font:700 16px/22px var(--sans);color:var(--t1)}.ins>small{font-size:12px;color:var(--t2);line-height:1.4}.ins.t-ok{border-left-color:var(--long)}.ins.t-wait{border-left-color:var(--mixed,#d97706)}.ins.t-bad{border-left-color:var(--short)}@media (max-width:1100px){.ins-row{grid-template-columns:repeat(2,minmax(0,1fr))}}@media (max-width:560px){.ins-row{grid-template-columns:minmax(0,1fr)}}.vs-t td:first-child{color:var(--t2)}.vs-t td.small{white-space:nowrap;font-size:12px}.opt-trust{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(340px,100%),1fr));gap:12px;align-items:start}.opt-says{margin:0 0 8px;padding-left:18px;font-size:13px;line-height:1.6}.opt-more>summary{cursor:pointer;font-size:13px;font-weight:600;color:var(--acc);margin:4px 0}.opt-more[open]>summary{margin-bottom:10px}details.card.opt-more>summary{color:var(--t1)}.sbar.busy .hit{animation:optpulse 1.4s ease-in-out infinite}@keyframes optpulse{50%{opacity:.45}}@media (prefers-reduced-motion:reduce){.sbar.busy .hit{animation:none}}.opt-vs>div,.opt-trust>.card{min-width:0}.opt-list-tw td.opt-knobs{white-space:normal;min-width:240px;max-width:560px;line-height:1.4}@media (max-width:900px){.opt-vs{grid-template-columns:minmax(0,1fr)}}@media (max-width:520px){.opt-checks{grid-template-columns:1fr}}.opt-kind{display:flex;align-items:center;gap:8px 14px;flex-wrap:wrap}.sw-allow{display:flex;flex-wrap:wrap;gap:8px 18px;margin:10px 0 6px}.opt-journey{margin:6px 0 10px}.opt-journey td:first-child{font-weight:600}.smart-steps{margin:0;padding-left:20px;display:flex;flex-direction:column;gap:6px;font-size:13px;line-height:1.5}.smart-steps details{display:inline-block;margin-left:8px}.smart-steps summary{cursor:pointer;color:var(--acc);font-size:12px}.smart-steps ul{margin:4px 0 2px;padding-left:18px;columns:2;column-gap:24px;font-size:12.5px;color:var(--t2)}@media (max-width:700px){.smart-steps ul{columns:1}}.qn{display:inline-flex;align-items:center;gap:4px;min-width:0;max-width:100%}.qn>b,.qn>a{overflow:hidden;text-overflow:ellipsis}.qn-pen{border:0;background:transparent;color:var(--t3);padding:2px 4px;border-radius:6px;cursor:pointer;display:inline-flex;opacity:.65}.qn-pen:hover,.qn-pen:focus-visible{color:var(--acc);background:var(--s2);opacity:1}.qn.big .qn-pen svg{width:15px;height:15px}.qn-on input{font:inherit;padding:2px 6px;border:1px solid var(--acc);border-radius:6px;min-width:180px;max-width:100%;background:var(--s1);color:var(--t1)}.qn-on{display:inline-flex;flex-direction:column;gap:2px}.opt-two{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:12px}.seg.seg-wrap{flex-wrap:wrap;height:auto;border-radius:12px;flex:0 1 auto}.corr-pick{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:6px;max-height:240px;overflow:auto;padding:2px}.corr-q{display:flex;align-items:center;gap:8px;padding:6px 10px;border:1px solid var(--b1);border-radius:8px;cursor:pointer;font-size:13px;min-width:0}.corr-q>span{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;flex:1;min-width:0}.corr-q.on{border-color:var(--acc);background:color-mix(in srgb,var(--acc) 8%,transparent)}.corr-q em{font-style:normal}.cf-steps{margin:0;padding-left:22px;display:flex;flex-direction:column;gap:6px;font-size:13px;line-height:1.5}.cf-steps li{display:flex;flex-wrap:wrap;align-items:center;gap:4px 8px}.cf-steps li.no>b{color:var(--t2)}.cf-steps .cf-n{flex-basis:100%}.cf-steps li>*{min-width:0;max-width:100%}.cf-steps .chip{white-space:normal;height:auto;line-height:1.35;padding-top:2px;padding-bottom:2px}#opt-stages .c-h .chip{white-space:normal;height:auto}#opt-corr-tiles{margin:8px 0 10px}
.gm-cols{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:12px;margin-top:6px}.gm-l ul{margin:4px 0 0;padding-left:18px;font-size:12.5px;line-height:1.5}.gm-l b{font-size:12.5px}#opt-gm-hall .gm-cond td{font-size:12px;color:var(--t2);padding-top:0;border-top:0}#opt-gm .fld{margin-top:10px}
.opt-side{border:1px solid var(--b1);border-radius:10px;padding:12px 14px;display:flex;flex-direction:column;gap:6px}.opt-side h4{margin:0;font:600 14px var(--sans)}
#opt-oos{border-color:var(--accb);background:color-mix(in srgb,var(--acc) 4%,var(--s1))}
.sub-h{margin:4px 0 0;font:600 13px var(--sans)}
.oh-g{display:grid;gap:3px;min-width:min(100%,520px)}.oh-c{height:30px;border-radius:5px}.oh-ax{font-size:11.5px;color:var(--t2);text-align:center;align-self:center}
.oh-c0{grid-column:1/-1;margin-bottom:2px}
.imp-row{display:grid;grid-template-columns:minmax(160px,280px) minmax(80px,1fr);gap:4px 14px;align-items:center;padding:6px 0;border-bottom:1px solid var(--b1)}
.imp-row:last-child{border-bottom:0}.imp-h{display:flex;justify-content:space-between;gap:8px;font-size:13px}.imp-h b{font-size:13px}
.imp-v{grid-column:1/-1;display:flex;flex-wrap:wrap;gap:3px}.imp-v span{min-width:34px;padding:2px 6px;border-radius:5px;font-size:11px;text-align:center;color:var(--t1)}
.mc-h{display:flex;align-items:flex-end;gap:2px;height:120px;padding-top:6px}.mc-h i{flex:1;border-radius:3px 3px 0 0;min-width:2px}
.mc-ax{justify-content:space-between}
.mc-b{flex:1;min-width:2px;border:0;padding:0;border-radius:3px 3px 0 0;cursor:pointer;opacity:.85}.mc-b:hover,.mc-b.on{opacity:1;outline:2px solid var(--t1);outline-offset:1px}
.star-b{border:0;background:none;cursor:pointer;font-size:16px;line-height:1;color:var(--t3);padding:2px 4px;border-radius:6px}.star-b:hover{color:var(--warn,#d99a1e)}
.star-b.on{color:#e0a321}#opt-star{font-size:13px;font-weight:600;border:1px solid var(--b1);padding:4px 10px}
.opt-list-tw{max-height:280px;overflow:auto}.opt-st{color:#e0a321;font-weight:700}
/* Optimizer (was Parameter Sweep): the numbers in sections, one compact line each; the start bar stays at the bottom */
.sw-sec{border:1px solid var(--b1);border-radius:10px;padding:0 12px}.sw-sec>summary{display:flex;align-items:baseline;gap:10px;padding:10px 0;cursor:pointer;list-style:none}
.sw-sec>summary::-webkit-details-marker{display:none}.sw-sec>summary::before{content:"▸";color:var(--t2);font-size:11px}.sw-sec[open]>summary::before{content:"▾"}
.sw-sec>summary b{font-size:13.5px}.sw-g{padding-bottom:8px}.sw-gh{display:flex;align-items:baseline;gap:10px;padding:6px 4px 2px;font-size:12.5px}
.sw-row{display:grid;grid-template-columns:22px minmax(150px,1.1fr) 70px minmax(250px,2fr) minmax(0,auto) 86px;align-items:center;gap:8px 10px;padding:5px 8px;border-radius:8px;font-size:13px}
.sw-row.on{background:var(--adim)}.sw-l{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.sw-now{color:var(--t2);text-align:right}.sw-n{text-align:right;font-size:12px;color:var(--t2)}
.sw-row .rng{gap:5px}.sw-row .rng input{width:84px;min-height:30px}.sw-row .rng-time input[type=time]{width:112px}.sw-row .rng-time input[type=number]{width:58px}
@media (max-width:900px){.sw-row{grid-template-columns:22px 1fr 60px;}.sw-r,.sw-scope,.sw-n{grid-column:2/-1}}
.seg.sm button{padding:5px 11px;font-size:11.5px}.fchip.sm{padding:4px 10px;font-size:11.5px}
.sw-how{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,max-content));gap:12px 18px;align-items:end}.sw-how .fld input{max-width:130px}
.sw-goals{grid-column:1/-1}
.sw-foot{position:sticky;bottom:0;z-index:5;gap:12px;padding:10px 14px;background:var(--s1);border:1px solid var(--b1);border-radius:12px;box-shadow:0 -8px 28px -20px rgba(15,27,45,.4)}
.op-time{width:120px}.op-time.need{border-color:var(--short);box-shadow:0 0 0 3px color-mix(in srgb,var(--short) 14%,transparent)}.upd-bar{position:fixed;left:50%;bottom:18px;transform:translateX(-50%);z-index:60;display:flex;align-items:center;gap:12px;padding:8px 10px 8px 16px;border-radius:12px;background:var(--s1);border:1px solid var(--b1);box-shadow:0 8px 28px rgba(15,23,42,.16);font-size:13.5px;color:var(--t1);max-width:calc(100vw - 32px)}.sw-t td.spark-td{padding-top:2px;padding-bottom:2px;width:140px}.spark-w{display:inline-block;line-height:0;vertical-align:middle;border-radius:6px;padding:1px 3px;background:var(--s2)}.sw-t th[data-col^="k"]{white-space:normal;min-width:72px;max-width:150px;line-height:1.3;vertical-align:bottom}.spark{display:block}.sw-t th.srt{cursor:pointer;user-select:none}.sw-t th.srt:hover{color:var(--t1)}.sw-t th.srt.on{color:var(--acc)}.sw-t th.srt i{font-style:normal;margin-left:4px;font-size:10px}
.sw-ranks{gap:6px}
/* inside a trade: the trailing stop, the targets, the adjustments (owner 2026-11-24) */
.trail-b{white-space:nowrap}.trail-b.on{border-color:var(--accb);color:var(--acc)}
.tx-tg{display:flex;flex-direction:column;gap:6px;padding:10px 12px;border:1px solid var(--b1);border-radius:10px}.tx-tg>b{font-size:13.5px}
.fld.inl{flex-direction:row;align-items:center;flex-wrap:wrap;gap:8px;font-weight:500}.fld.inl input{width:72px}
.adjs{display:flex;flex-direction:column;gap:10px}
.adj{display:flex;flex-direction:column;gap:8px;padding:12px;border:1px solid color-mix(in srgb,var(--acc) 28%,var(--b1));border-radius:10px;background:color-mix(in srgb,var(--acc) 3%,var(--s1))}
.adj-name{max-width:260px;min-height:32px}
.cond.adj{background:color-mix(in srgb,var(--acc) 5%,var(--s1));border:1px solid color-mix(in srgb,var(--acc) 25%,transparent)}.cond.adj .cond-h b{color:var(--acc)}
.adj-act{display:flex;align-items:flex-start;gap:8px;min-width:0}.adj-act>select{min-height:34px;width:auto}.adj-act .tw{flex:1;min-width:0}.sw-checks{display:flex;flex-direction:column;gap:4px;font-size:13px;font-weight:600}.opt-side .kvg{grid-template-columns:repeat(auto-fill,minmax(125px,1fr));gap:8px 14px}.sw-sec>summary::before{font-size:13px;width:12px}.sw-h{margin:6px 0 -4px;font:600 13px var(--sans);color:var(--t2);text-transform:uppercase;letter-spacing:.05em}
.tip-leg{display:flex;align-items:center;gap:6px}.tip-leg i{width:8px;height:8px;border-radius:2px;display:inline-block}
.legend.tl{flex-wrap:wrap;gap:4px 14px;margin-top:8px}.legend.tl span{display:inline-flex;align-items:center;gap:6px}.legend.tl i{margin-left:0}
.tile b.dt{font-size:16px;line-height:24px}
.cond-row select,.cond-row input,.legs select,.legs input{min-height:34px;font-size:13px}
.cond-row .cmp{width:auto}.opnd{display:inline-flex;gap:6px;align-items:center;flex-wrap:wrap}.opnd select{width:auto;max-width:260px}
.join{padding-left:6px}.join .seg button{padding:4px 12px}
.legs td{vertical-align:middle;padding:8px 8px}.legs th{padding:9px 8px}.legs select{width:auto}.legs .opnd{flex-wrap:nowrap}
/* legs on one line each, the table scrolls sideways; a straddle / strangle pair is two linked rows */
.legs tr.pr td{background:color-mix(in srgb,var(--acc) 4%,var(--s1))}.legs tr.pr td:first-child{box-shadow:inset 3px 0 0 var(--acc)}
.legs tr.pr.p1 td{border-bottom-color:transparent}
.pair-tag{display:inline-flex;align-items:center;gap:4px;margin-left:6px;font:600 11px var(--sans);color:var(--acc)}
/* the search picker */
.pick{position:relative;display:inline-flex;min-width:0}
.pick-b{display:inline-flex;align-items:center;justify-content:space-between;gap:8px;min-height:34px;max-width:300px;padding:0 10px;border:1px solid var(--b2);border-radius:8px;
  background:var(--s1);color:var(--t1);font:500 13px var(--sans);cursor:pointer;text-align:left}
.pick-b span{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.pick-b svg{flex:none;color:var(--t2)}
.pick-b:hover,.pick-b[aria-expanded="true"]{border-color:var(--accb)}.pick-b:focus-visible{outline:2px solid var(--acc);outline-offset:1px}
.pick.full,.pick.full .pick-b{width:100%;max-width:none}.pick.full .pick-b{min-height:36px;font-size:13.5px}
.pick-pop{position:fixed;z-index:80;display:flex;flex-direction:column;background:var(--s1);border:1px solid var(--b1);border-radius:10px;
  box-shadow:0 18px 44px -16px rgba(15,27,45,.45);overflow:hidden}
.pick-q{margin:8px;width:calc(100% - 16px);min-height:34px;font-size:13px}
.pick-l{overflow:auto;padding:0 6px 6px}
.pick-g{padding:8px 8px 4px;font:700 10.5px var(--sans);letter-spacing:.05em;text-transform:uppercase;color:var(--t3)}
.pick-o{padding:7px 10px;border-radius:7px;font:500 13px var(--sans);color:var(--t1);cursor:pointer}
.pick-o.hi{background:var(--s2)}.pick-o.on{color:var(--acc);font-weight:600}
.pick-none{padding:10px;font-size:12.5px;color:var(--t2)}
/* a formula: values, signs and brackets as chips, then the buttons that add them */
.fx{display:flex;flex-wrap:wrap;align-items:center;gap:6px;min-height:44px;padding:8px;border:1px solid var(--b2);border-radius:10px;background:var(--s1)}
.fx .tk{display:inline-flex;align-items:center;min-height:28px;padding:0 9px;border-radius:7px;font:600 12.5px var(--sans)}
.fx .tk.v{background:var(--adim);color:var(--t1)}.fx .tk.o{color:var(--acc);font-size:15px;padding:0 3px}.fx .tk.p{color:var(--t2);font-size:17px;padding:0 2px}
.fx input.tk{width:84px;min-height:28px;padding:0 8px;border:1px solid var(--b2);font-weight:600}
.fx-keys{display:flex;flex-wrap:wrap;gap:6px;align-items:center}.fx-keys .ghost.sm{min-width:34px;font-size:14px}
.fx-ok{font-size:12.5px;font-weight:600}.modal.mid{max-width:760px}
/* a condition block read as a sentence */
.cond-say{display:flex;flex-wrap:wrap;align-items:center;gap:5px;font-size:12.5px;color:var(--t2)}
.cond-say .w{background:var(--s1);border:1px solid var(--b1);border-radius:6px;padding:2px 7px;color:var(--t1);font-weight:600}
.cond-say .j{font-weight:700;color:var(--t2)}.cond-say u{text-decoration-color:var(--b2)}
.bld{display:flex;flex-direction:column;gap:14px}
.bld-foot{position:sticky;bottom:0;padding:12px 0;background:color-mix(in srgb,var(--bg) 92%,transparent);backdrop-filter:blur(6px)}
.res{display:flex;flex-direction:column;gap:14px}
.res-name{display:flex;align-items:center;gap:4px}
.chart{width:100%}
.tip{position:absolute;pointer-events:none;background:var(--s1);border:1px solid var(--b1);border-radius:8px;padding:6px 10px;box-shadow:0 8px 24px -12px rgba(15,27,45,.4);font-size:12px;display:flex;flex-direction:column}
.lt-modal{max-width:720px}.lt-parts{display:flex;flex-direction:column;gap:8px}.lt-part{display:flex;gap:10px;align-items:flex-start;border:1px solid var(--b1);border-radius:10px;padding:10px 12px;cursor:pointer}.lt-part.on{border-color:var(--acc);background:color-mix(in srgb,var(--acc) 6%,transparent)}.lt-part input{margin-top:3px}.lt-part>span{display:flex;flex-direction:column;gap:2px;font-size:13px;line-height:1.45}.lt-part small{color:var(--t2);font-size:12.5px}.lt-cost{margin:0;font-size:12.5px;color:var(--t2);line-height:1.5}.lt-real{display:flex;flex-wrap:wrap;gap:10px 20px;align-items:flex-end}.lt-real>span{display:flex;align-items:center;gap:8px;font-size:13px}.lt-head{display:flex;flex-wrap:wrap;align-items:center;gap:6px 12px;font-size:13px}.lt-state{font-weight:700;padding:2px 10px;border-radius:999px;background:var(--s2)}.lt-state.running{color:var(--acc)}.lt-state.done{color:var(--long);background:color-mix(in srgb,var(--long) 12%,transparent)}.lt-state.failed,.lt-state.stopped{color:var(--short);background:color-mix(in srgb,var(--short) 10%,transparent)}.lt-sum{flex-basis:100%}.lt-sum .ok{color:var(--long)}.lt-sum .bad{color:var(--short)}.lt-steps{list-style:none;margin:0;padding:0;max-height:min(420px,55vh);overflow:auto;border:1px solid var(--b1);border-radius:10px}.lt-steps li{display:flex;gap:8px;align-items:flex-start;padding:7px 10px;border-bottom:1px solid var(--b1);font-size:13px;line-height:1.45}.lt-steps li:last-child{border-bottom:0}.lt-mark{flex:0 0 18px;height:18px;border-radius:50%;display:inline-flex;align-items:center;justify-content:center;font-size:11px;font-weight:700;margin-top:1px;background:var(--s2);color:var(--t2)}.lt-steps li.ok .lt-mark{background:color-mix(in srgb,var(--long) 18%,transparent);color:var(--long)}.lt-steps li.bad .lt-mark{background:color-mix(in srgb,var(--short) 18%,transparent);color:var(--short)}.lt-text{flex:1;min-width:0;overflow-wrap:anywhere}.lt-steps small{flex:none;font-variant-numeric:tabular-nums}.lt-wait .lt-mark{animation:optpulse 1.4s ease-in-out infinite}@media (prefers-reduced-motion:reduce){.lt-wait .lt-mark{animation:none}}.qm-ai{display:flex;gap:10px 14px;align-items:center;flex-wrap:wrap;background:color-mix(in srgb,var(--acc) 7%,transparent);border:1px solid color-mix(in srgb,var(--acc) 30%,transparent);border-radius:10px;padding:10px 12px;font-size:13px;line-height:1.5}.qm-ai>span{flex:1 1 360px;min-width:0}.qm-ai.new #qm-guide-off{color:var(--t1)}.vs-legend{display:flex;flex-wrap:wrap;justify-content:flex-end;gap:6px 20px;align-items:center;font-size:12.5px;font-weight:600;color:var(--t1);margin:2px 0 6px}.vs-legend span{display:inline-flex;align-items:center;gap:7px}.vs-legend svg{flex:none}
.legend{display:inline-flex;align-items:center;gap:6px;font-size:12px;color:var(--t2)}.legend i{width:10px;height:10px;border-radius:3px;margin-left:8px}
.legend i.hit,.sbar i.hit{background:#0891b2}.legend i.miss,.sbar i.miss{background:#d97706}.legend i.pro,.sbar i.pro{background:var(--long)}.legend i.los,.sbar i.los{background:var(--short)}
.an-g{display:grid;grid-template-columns:repeat(auto-fit,minmax(420px,1fr));gap:18px 28px}.an-g h4{margin:0 0 8px;font:600 13px var(--sans)}.an-wide{grid-column:1/-1}
.split{display:grid;grid-template-columns:90px 1fr 1fr;gap:12px;align-items:center;padding:6px 0}
.split-l{font-size:12.5px;color:var(--t2)}.split-n{display:flex;justify-content:space-between;gap:8px;font-size:11.5px;font-weight:600;margin-bottom:3px;white-space:nowrap}
.c-h label{display:inline-flex;align-items:center;gap:6px;white-space:nowrap}.c-h label select{width:auto;min-height:30px}
@media (max-width:520px){.an-g{grid-template-columns:1fr}.split{grid-template-columns:70px 1fr 1fr;gap:8px}}
.sbar{display:flex;gap:2px;height:8px}.sbar i{display:block;height:100%;border-radius:4px;min-width:2px}
@media (max-width:900px){
  .shell-main{padding-left:0}
  .sn{width:270px;transform:translateX(-102%);box-shadow:24px 0 60px -24px rgba(0,0,0,.5);z-index:45}
  .sn.open{transform:none}
  .sn-scrim{display:block;position:fixed;inset:0;z-index:44;background:rgba(6,11,20,.5);opacity:0;pointer-events:none;transition:opacity .2s}
  .sn-scrim.on{opacity:1;pointer-events:auto}
  .sn-burger{display:flex;align-items:center;justify-content:center;flex:0 0 38px;height:38px;border:1px solid var(--b2);border-radius:8px;background:var(--s2);color:var(--t1);cursor:pointer}
  .top{padding:0 16px}.page{padding:16px}
  .acct-btn .acct-name{display:none}.feed-btn .feed-t{display:none}.feed-btn{padding:0 10px}
}

/* the portfolio manager (pm.jsx, owner 2026-12-02) */
.pm{display:flex;flex-direction:column;gap:12px}
.pm-hero{display:flex;align-items:center;gap:16px;flex-wrap:wrap}.pm-hero>div{flex:1;min-width:260px}.pm-hero h3{margin:0 0 4px}.pm-hero p{margin:0;line-height:1.5;font-size:13px}
.pm-head{display:flex;align-items:center;gap:12px;flex-wrap:wrap}.pm-head h3{margin:0;flex:1;min-width:160px}
.pm-cols{display:grid;grid-template-columns:minmax(0,1.3fr) minmax(0,1fr) minmax(0,1.1fr);gap:18px}
.pm-step{display:flex;gap:10px;min-width:0}.pm-step>div{flex:1;min-width:0;display:flex;flex-direction:column;gap:8px}
.pm-n{flex:0 0 24px;height:24px;border-radius:50%;background:var(--s2);color:var(--t1);display:inline-flex;align-items:center;justify-content:center;font-size:12px}
.pm-sub{font:600 12.5px var(--sans);color:var(--t1);display:flex;align-items:center;gap:6px;margin-top:4px}
.pm-pickbar{display:flex;gap:8px;flex-wrap:wrap;align-items:center}.pm-pickbar input{flex:1;min-width:160px}
.pm-picklist{max-height:330px;overflow:auto;border:1px solid var(--b1);border-radius:10px}
.pm-pi{display:grid;grid-template-columns:auto minmax(0,1fr) auto;gap:8px;align-items:center;padding:7px 10px;border-bottom:1px solid var(--b1);font-size:12.5px;cursor:pointer}
.pm-pi:last-child{border-bottom:0}.pm-pi.on{background:color-mix(in srgb,var(--acc) 8%,transparent)}.pm-pi span{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.pm-pi small{color:var(--t2)}
.pm-chosen-l{max-height:410px;overflow:auto;display:flex;flex-direction:column;gap:4px}
.pm-ci{display:grid;grid-template-columns:minmax(0,1fr) 72px auto;gap:6px;align-items:center;font-size:12.5px}.pm-ci span{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.pm-ci input{width:72px;text-align:right}
.pm-chips{display:flex;flex-wrap:wrap;gap:6px}.pm-chips .chip{cursor:pointer;border:1px solid transparent}.pm-chips .chip.on{border-color:var(--acc);color:var(--t1)}
.pm-row{display:flex;align-items:center;gap:8px;flex-wrap:wrap}.pm-lim{width:130px;text-align:right}
.pm-foot{display:flex;justify-content:flex-end;align-items:center;gap:10px;margin-top:14px;flex-wrap:wrap}
.pm-run{display:flex;align-items:center;gap:10px;flex-wrap:wrap}.pm-prog{flex:1 1 100%;height:6px;border-radius:99px;background:var(--s2);overflow:hidden}.pm-prog i{display:block;height:100%;background:var(--acc);transition:width .4s}
.pm-goals{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:8px}@media (max-width:700px){.pm-goals{grid-template-columns:repeat(2,minmax(0,1fr));gap:6px}.pm-gc{padding:8px 9px}.pm-gc>span:nth-child(2){font-size:14px}#pm-goal-card .pm-sw{margin-left:0}}.pm-gc{display:flex;flex-direction:column;align-items:flex-start;gap:2px;text-align:left;padding:10px 12px;border-radius:10px;border:1px solid var(--b1);background:var(--s1);cursor:pointer;min-width:0}.pm-gc:hover{border-color:color-mix(in srgb,var(--acc) 45%,var(--b1))}.pm-gc.on{border-color:var(--acc);background:color-mix(in srgb,var(--acc) 8%,var(--s1));box-shadow:0 0 0 1px var(--acc) inset}.pm-gc-h{display:flex;align-items:center;gap:4px;font-size:12.5px;color:var(--t1)}.pm-gc>span:nth-child(2){font:600 16px var(--sans)}.pm-gc small{color:var(--t2);font-size:11.5px;line-height:1.35}.pm-eng{margin-left:auto;font-size:11.5px}#pm-goal-card .pm-sw{margin-left:12px}#pm-corr summary{cursor:pointer}#pm-corr[open] summary{margin-bottom:10px}.pm-two-c{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1.2fr);gap:12px;align-items:start}@media (max-width:900px){.pm-two-c{grid-template-columns:minmax(0,1fr)}}.pm-weak td{background:color-mix(in srgb,var(--short) 7%,transparent)}.pm-autoset{display:flex;flex-wrap:wrap;align-items:center;gap:6px 14px;background:var(--s2);border-radius:10px;padding:9px 12px;font-size:12.5px;margin-bottom:10px}.pm-autoset b{margin-right:6px}.pm-autoset button{margin-left:auto}.pm-dep-l{display:flex;flex-wrap:wrap;gap:8px}.pm-dep{display:flex;flex-direction:column;gap:2px;padding:8px 12px;border:1px solid var(--b1);border-radius:10px;font-size:12.5px;color:var(--t1);text-decoration:none;min-width:200px}.pm-dep small{color:var(--t2)}.pm-dep.running{border-left:3px solid var(--long)}.pm-dep.paused{border-left:3px solid var(--mixed,#d97706)}.pm-dep.stopped,.pm-dep.error{opacity:.6}#pm-live-modal{max-width:560px;width:calc(100% - 24px)}#pm-live-modal .seg{margin:6px 0 10px}.pm-live-acc{display:flex;flex-direction:column;gap:8px;margin-bottom:10px}#pm-live-t{margin-top:6px}.pm-opts{display:flex;flex-wrap:wrap;align-items:center;gap:8px 18px;margin:0 0 10px}.pm-adv{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:6px}.pm-adv li{display:grid;grid-template-columns:26px minmax(0,1fr) auto;gap:10px;align-items:center;padding:9px 12px;border-radius:10px;background:var(--s2);font-size:13px;line-height:1.5}.pm-adv li>i{width:26px;height:26px;border-radius:50%;display:inline-flex;align-items:center;justify-content:center;font-style:normal;font-weight:700;background:color-mix(in srgb,var(--acc) 15%,transparent);color:var(--acc)}.pm-adv-trim>i{background:color-mix(in srgb,var(--mixed,#d97706) 18%,transparent)!important;color:var(--mixed,#d97706)!important}.pm-adv-lots>i,.pm-adv-add>i{background:color-mix(in srgb,var(--long) 15%,transparent)!important;color:var(--long)!important}@media (max-width:700px){.pm-adv li{grid-template-columns:22px minmax(0,1fr)}.pm-adv li button{grid-column:2;justify-self:start}}#pm-play-t tr.on td{background:color-mix(in srgb,var(--acc) 6%,transparent)}.pm-lv-chart td{padding:8px 4px 14px}.pm :is(button.sm,button.primary,#pm-edit,#pm-again,#pm-go){height:30px;padding:0 13px;border-radius:8px;border:1px solid var(--b1);background:var(--s1);color:var(--t1);font:500 12.5px var(--sans);display:inline-flex;align-items:center;justify-content:center;gap:6px;white-space:nowrap;transition:background .15s,border-color .15s;min-height:0;line-height:1}.pm :is(button.sm,button.primary,#pm-edit,#pm-again,#pm-go):hover:not(:disabled){background:var(--s2);border-color:color-mix(in srgb,var(--acc) 35%,var(--b1))}.pm :is(button.sm,button.primary):disabled{opacity:.5;cursor:default}.pm button.primary{background:var(--acc);border-color:var(--acc);color:var(--on-acc,#fff);font-weight:600}.pm button.primary:hover:not(:disabled){background:color-mix(in srgb,var(--acc) 86%,#000);border-color:transparent}.pm button.lnk{height:auto;padding:2px 0;border:0;background:none;color:var(--acc);font:600 12.5px var(--sans);cursor:pointer}.pm button.lnk:hover:not(:disabled){background:none;text-decoration:underline}.pm button.lnk:disabled{opacity:.5}.pm-acts{margin-left:auto;display:inline-flex;align-items:center;gap:10px;flex-wrap:wrap}.pm-opt{display:inline-flex;align-items:center;gap:6px;font-size:13px}.pm-opt input{width:110px;text-align:right}.pm-preview{display:flex;flex-wrap:wrap;align-items:center;gap:8px 14px;background:color-mix(in srgb,var(--acc) 8%,var(--s2));border:1px solid color-mix(in srgb,var(--acc) 30%,transparent);border-radius:10px;padding:9px 12px;font-size:12.5px;margin:0 0 10px}.pm-preview>span{flex:1;min-width:240px}.pm-slipq{width:64px;text-align:right}.pm-chev{width:24px;color:var(--t2);text-align:center}.pm-h5{display:flex;align-items:center;gap:6px;margin:14px 0 6px;font:600 13px var(--sans)}.pm-good td{background:color-mix(in srgb,var(--long) 7%,transparent)}.pm-trap td{color:var(--t2)}#pm-rules tr.on td{background:color-mix(in srgb,var(--acc) 6%,transparent)}.pm-adv li .lnk{white-space:nowrap}.pm-adv-scale>i,.pm-adv-timing>i{background:color-mix(in srgb,var(--long) 15%,transparent)!important;color:var(--long)!important}.pm-adv-trap>i,.pm-adv-safe>i{background:color-mix(in srgb,var(--short) 15%,transparent)!important;color:var(--short)!important}.pm-know{display:flex;flex-direction:column;gap:2px;font-size:12px;min-width:170px}.pm-know small{color:var(--t2)}#pm-lots-t td:first-child{white-space:normal;min-width:200px;max-width:320px}#pm-lots-t td:first-child a{white-space:normal}#pm-lots-t .pm-know{white-space:normal}#pm-goal-card .pm-sh #pm-deploy{margin-left:8px}.pm-comp-ctl{margin-top:10px;gap:10px 14px}.pm-comp-say{margin:6px 0 0;font-size:12.5px}#pm-comp-t tr.on td{background:color-mix(in srgb,var(--acc) 6%,transparent)}.pm-cant td{color:var(--t2)}.pm-when{margin-top:12px}.pm-when summary{cursor:pointer;display:flex;gap:8px;align-items:center;font-size:13px}.pm-when[open] summary{margin-bottom:8px}.pm-adv-set{margin-top:6px;font-size:12.5px}.pm-adv-set summary{cursor:pointer;color:var(--t2)}.pm-adv-set p{margin:6px 0;line-height:1.5}.pm-dep-modal{max-width:620px;width:calc(100% - 24px)}.pm-dep-modal .seg{margin:6px 0 10px}.pm-need{display:flex;flex-wrap:wrap;align-items:stretch;gap:8px;margin-top:12px}.pm-need>div{flex:1 1 150px;background:var(--s2);border-radius:10px;padding:9px 12px;display:flex;flex-direction:column;gap:2px}.pm-need>div>span{font-size:12px;color:var(--t2);display:flex;gap:4px;align-items:center}.pm-need b{font-size:16px}.pm-need small{color:var(--t2);font-size:11.5px}.pm-need>div.ok{border-left:3px solid var(--long)}.pm-need>div.no{border-left:3px solid var(--short)}.pm-op{align-self:center;color:var(--t2);font-weight:600}.pm-buf{font-size:11.5px;color:var(--t2);display:inline-flex;gap:4px;align-items:center}.pm-buf input{width:44px;text-align:right;height:24px}.pm-strat{margin-top:14px;border-top:1px solid var(--b1);padding-top:10px}.pm-strat summary{cursor:pointer;display:flex;gap:8px;align-items:center}.pm-strat-g{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px}@media (max-width:900px){.pm-strat-g{grid-template-columns:minmax(0,1fr)}}.pm-rules{display:flex;flex-direction:column;gap:6px}.pm-rule{display:flex;flex-wrap:wrap;gap:6px;align-items:center;font-size:12.5px}.pm-join{color:var(--t2);font-size:11.5px;width:22px}.pm-opnd{display:inline-flex;gap:4px;align-items:center}.pm-n{width:48px;text-align:right}.pm-n2{width:72px;text-align:right}.pm-strat .pm-row{margin-top:8px;gap:8px 14px}.pm-strat-res{margin-top:10px;font-size:12.5px;line-height:1.6}.pm-rule select,.pm-strat select,.pm-opt select{width:auto;min-width:0;max-width:240px;height:30px;padding:0 8px;border-radius:6px}.pm-rule input,.pm-strat input,.pm-opt input{height:30px;border-radius:6px;padding:0 8px;min-width:0;box-sizing:border-box}.pm-rule{padding:6px 8px;background:var(--s2);border-radius:8px}.pm-rule .lnk{margin-left:auto}#pm-lots-t td:first-child{min-width:240px;max-width:360px}#pm-lots-t .pm-know{min-width:150px}.pm-strat input.pm-n,.pm-rule input.pm-n{width:60px;padding:0 6px;text-align:center}.pm-strat input.pm-n2,.pm-rule input.pm-n2{width:78px;padding:0 6px}.pm-rep{display:flex;flex-direction:column;gap:12px}
.pm-sh{display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:8px}.pm-sh h4{margin:0;font:600 14px var(--sans)}.pm-sh .seg{margin-left:auto}
.pm-tw{max-height:520px;overflow:auto}.pm-t thead th{position:sticky;top:0;background:var(--s1);z-index:1}.pm-t td{vertical-align:top}
.pm-what{display:block;color:var(--t2);font-size:11.5px;margin-top:2px}.pm-try{width:70px;text-align:right}.qm .modal-h{gap:10px}.qm .modal-h .sm{margin-left:auto}.qm-steps{list-style:none;margin:8px 0 0;padding:0;display:flex;flex-direction:column;gap:8px}.qm-steps>li{border:1px solid var(--b1);border-radius:10px;padding:8px 12px;background:var(--s1)}.qm-steps>li.qm-done{opacity:.55}.qm-h{display:flex;align-items:center;gap:8px}.qm-h .chk{flex:1}.qm-lines{display:flex;flex-direction:column;gap:3px;margin:6px 0 2px 26px}.qm-l{display:grid;grid-template-columns:minmax(120px,190px) 1fr;gap:8px;align-items:center;font-size:13px}.qm-k{color:var(--t2)}.qm-vs{display:flex;flex-wrap:wrap;gap:6px}.qm-v{display:inline-flex;align-items:center;gap:4px;background:var(--s2);border-radius:6px;padding:2px 4px 2px 8px}.qm-v b{font-weight:600}.qm-c{border:0;background:transparent;color:var(--t3);cursor:pointer;padding:2px 4px;border-radius:4px;display:inline-flex;line-height:1}.qm-c:hover,.qm-c:focus-visible{color:var(--acc);background:var(--s1)}.qm-c.on{color:var(--long)}@media (max-width:560px){.qm-l{grid-template-columns:1fr}}.pm-mx-w{margin-top:14px}.pm-mx-tw{max-height:520px;overflow:auto}.pm-mx{border-collapse:separate;border-spacing:2px;font-size:12px}.pm-mx th{position:sticky;top:0;background:var(--s1);z-index:2;font-size:11px;white-space:nowrap}.pm-mx tbody th{left:0;z-index:1;text-align:left;max-width:220px;overflow:hidden;text-overflow:ellipsis}.pm-mx tbody th small{color:var(--t2);font-weight:400}.pm-mx td{min-width:44px;text-align:center;padding:4px 6px;border-radius:4px;color:var(--t1)}.pm-under-k{display:flex;flex-wrap:wrap;gap:8px 28px;margin:6px 0 8px}.pm-under-k span{display:flex;flex-direction:column;font-size:12px;color:var(--t2)}.pm-under-k b{font-size:17px;color:var(--t1)}.pm-under-k b.down{color:var(--short)}.pm-under-k b.up{color:var(--long)}#pm-under .pm-sh select{margin-left:auto;max-width:320px}.card>.pm-mx-w{margin-top:0}#pm-under-at{margin-left:0}.pm-out td{opacity:.45}.pm-out td:first-child{opacity:1}#pm-sizing .pm-foot{display:flex;align-items:center;gap:10px;justify-content:flex-end;margin-top:10px}#pm-stats-sort{flex-wrap:wrap;max-width:100%}.pm-say{margin:4px 0 0;font-size:13px;line-height:1.55}.pm-say b.down,.pm-say .down{color:var(--short)}.pm-say .up{color:var(--long)}#pm-cap-sizes{flex-wrap:wrap}#pm-pnl .chart{margin-top:6px}#pm-an .legend{margin-left:auto}.pm-sw{display:inline-flex;align-items:center;gap:7px;font-size:13px;cursor:pointer}.pm-sw input{width:16px;height:16px;accent-color:var(--acc);margin:0}#pm-cap-sizes{max-width:100%}.bk{display:flex;flex-direction:column;gap:12px}.bk-hero{display:flex;flex-direction:row;align-items:center;justify-content:flex-start;gap:16px}.bk-hero>div{flex:1;min-width:0}.bk-hero>button{margin-left:auto}.bk-hero h3{margin:0 0 4px}.bk-hero p{margin:0;max-width:760px}.bk-list{display:grid;grid-template-columns:repeat(auto-fill,minmax(560px,1fr));gap:12px}.bk-acc-h{display:flex;align-items:center;gap:8px;margin-bottom:8px}.bk-kv{display:flex;flex-wrap:wrap;gap:6px 18px;font-size:13px;color:var(--t2)}.bk-kv b{color:var(--t1);font-weight:600;margin-left:4px}.bk-kv .muted b{color:var(--t3)}.bk-acc-f{display:flex;align-items:center;gap:8px;margin-top:10px}.bk-acc-f small{margin-right:auto}.bk-sh h4{margin:0 0 10px;font:600 14px var(--sans)}.bk-pick{display:grid;grid-template-columns:repeat(auto-fill,minmax(220px,1fr));gap:10px;margin-bottom:12px}.bk-card{display:flex;flex-direction:column;align-items:flex-start;gap:4px;text-align:left;padding:12px 14px;border:1px solid var(--b1);border-radius:10px;background:var(--s1);cursor:pointer}.bk-card.on{border-color:var(--acc);box-shadow:0 0 0 2px var(--adim)}.bk-card small{color:var(--t2);font-size:12px}.bk-fields{display:grid;grid-template-columns:repeat(auto-fill,minmax(320px,1fr));gap:10px 16px}.bk-in{display:flex;gap:6px;align-items:center}.bk-in input{flex:1;min-width:0}.bk-req{color:var(--short);font-style:normal}.bk-note h4{margin:0 0 6px}.bk-note ul{margin:0;padding-left:18px;font-size:13px;line-height:1.7}.bk-note code{font-size:12px;background:var(--s2);padding:1px 6px;border-radius:4px;word-break:break-all}@media (max-width:600px){.bk-hero{flex-direction:column;align-items:flex-start}.bk-list,.bk-fields{grid-template-columns:1fr}}#pm-cap-sizes button{white-space:normal}#pm-report>*{min-width:0}@media (max-width:600px){#pm-under .pm-sh select{max-width:100%;margin-left:0}}
@media (max-width:1100px){.pm-cols{grid-template-columns:minmax(0,1fr)}}
/* quant templates (2026-12-10) */
.tpl-card{gap:10px}.tpl-card .c-h{gap:12px}.tpl-card .c-h .seg{margin-left:0}
.b-toast{position:fixed;left:50%;bottom:84px;transform:translateX(-50%);z-index:1200;max-width:min(560px,calc(100vw - 32px));padding:10px 16px;border-radius:8px;
  background:var(--s1,#fff);color:var(--t1,inherit);box-shadow:inset 3px 0 0 var(--acc,#0891b2),0 8px 24px -6px rgba(16,24,40,.25);font-size:13px;line-height:1.4;
  animation:bToast 2.4s ease forwards;pointer-events:none}
@keyframes bToast{0%{opacity:0;transform:translate(-50%,8px)}10%,85%{opacity:1;transform:translate(-50%,0)}100%{opacity:0;transform:translate(-50%,0)}}
@media (prefers-reduced-motion:reduce){.b-toast{animation:none}}
.b-period{display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin-top:4px}.b-period .seg{margin-left:0;flex-wrap:wrap}.tpl-row{display:flex;align-items:center;gap:10px;flex-wrap:wrap}.tpl-row>.muted{width:64px}.tpl-row .seg{margin-left:0;flex-wrap:wrap}
.tpl-row .seg button{white-space:nowrap}
.b-agent #tpl-card~*{display:none!important}.b-agent .b-period,.b-agent #b-span,.b-agent .b-io{display:none}
#agent-card{display:flex;flex-direction:column;gap:10px}#agent-card .tpl-row>.muted:first-child{width:96px;flex:0 0 96px}#agent-card .tpl-row>small.muted,.tpl-card .tpl-row>small.muted{flex:1 1 200px;min-width:180px;max-width:440px}#b-start button:disabled{opacity:.45;cursor:not-allowed}#agent-locked{display:block}.b-agent label.fld:has(#b-from),.b-agent label.fld:has(#b-to),.b-agent label.fld:has(#b-name),.b-agent label.fld:has(#b-folder){display:none}#agent-card input[type=date]{width:160px;flex:0 0 auto}
#agent-trades.bad{background:color-mix(in srgb,var(--short,#dc2626) 10%,var(--s2));color:var(--t1)}#opt-agent{display:flex;flex-direction:column;gap:10px}#agent-vs td.num{min-width:120px}#agent-card input[type=number]{flex:0 0 auto}#agent-card .note{margin:0}#agent-run{display:flex;flex-direction:column;gap:6px}#agent-run .sbar{height:8px;background:var(--s2);border-radius:4px}
@media (max-width:520px){#agent-card .tpl-row>.muted:first-child{width:100%;flex-basis:100%}}#agent-card .seg,#b-start.seg{flex-wrap:wrap;height:auto;border-radius:12px;max-width:100%}@media (max-width:700px){.tpl-card .c-h{flex-wrap:wrap}}
.tpl-list{display:flex;flex-direction:column;gap:8px}.tpl-t{border:1px solid var(--b1);border-radius:10px;background:var(--s1)}.tpl-t.on{border-color:var(--acc)}
.tpl-th{display:flex;align-items:center;gap:12px;flex-wrap:wrap;padding:10px 12px;cursor:pointer}.tpl-th>b{min-width:130px}
.tpl-n{font-size:12.5px}.tpl-th>button{margin-left:auto}
.tpl-why{display:grid;grid-template-columns:minmax(0,3fr) minmax(0,2fr);gap:14px;padding:0 12px 12px;font-size:12.5px;line-height:1.5}
.tpl-why ul{margin:4px 0 0;padding-left:18px;display:flex;flex-direction:column;gap:6px}
.sg-pop{max-width:720px}.sg-q{height:34px;border:1px solid var(--b2);border-radius:8px;background:var(--bg);color:var(--t1);padding:0 10px;font:inherit}
.sg-list{display:flex;flex-direction:column;gap:6px;max-height:min(60vh,520px);overflow:auto}
.sg-row{display:flex;align-items:center;gap:10px;border:1px solid var(--b1);border-radius:10px;padding:8px 10px}
.sg-t{display:flex;flex-direction:column;gap:2px;flex:1;min-width:0;font-size:13px}.sg-t small{font-size:12px}
@media (max-width:760px){.tpl-why{grid-template-columns:minmax(0,1fr)}.tpl-th>button{margin-left:0}}

.lv{display:flex;flex-direction:column;gap:12px}.lv-top{display:flex;gap:10px;flex-wrap:wrap;align-items:stretch}
.lv-feed{display:flex;flex-direction:column;gap:2px;background:var(--s1);border:1px solid var(--b1);border-radius:10px;padding:8px 14px;min-width:170px}
.lv-feed b{font-size:12px;color:var(--t2)}.lv-feed span{font-size:16px;font-weight:700}.lv-feed small{font-size:11.5px;color:var(--t3)}
.lv-feed.ok span{color:var(--long,#16a34a)}.lv-feed.bad span{color:var(--short,#dc2626)}
.lv-tools{display:flex;gap:10px;align-items:center;margin-left:auto;flex-wrap:wrap}.lv-q{height:34px;min-width:240px}
.lv-card{padding:0;overflow:auto;max-height:calc(100vh - 220px)}.lv-same{color:var(--t3)}.lv-diff{color:var(--mixed,#d97706);font-weight:700}
.dp{display:flex;flex-direction:column;gap:12px}.dp-tabs{display:flex}.dp-row{cursor:pointer}.dp-row:hover td{background:var(--s2)}.dp-e{color:var(--short)}
.dp-head .c-h{gap:8px;flex-wrap:wrap}.dp-head h3{margin:0}.dp-acts{display:flex;gap:6px;margin-left:auto;flex-wrap:wrap}.dp-acts .ghost.sm{align-self:center}.dp-stop{color:var(--short)}
.dp-modal{max-width:760px}.dp-sec{display:flex;flex-direction:column;gap:8px}.dp-sec h4{margin:0;font:600 13px var(--sans);color:var(--t2)}
.dp-where{display:grid;grid-template-columns:repeat(auto-fill,minmax(210px,1fr));gap:8px}
.dp-opt{display:flex;flex-direction:column;align-items:flex-start;gap:3px;text-align:left;padding:10px 12px;border:1px solid var(--b1);border-radius:10px;background:var(--s1);cursor:pointer;color:var(--t1)}
.dp-opt b{font-size:13.5px}.dp-opt small{font-size:12px;color:var(--t2);line-height:1.4}.dp-opt.on{border-color:var(--acc);box-shadow:0 0 0 2px var(--adim)}.dp-opt.off{cursor:default;opacity:.7}
.dp-warn{margin:0;font-size:12.5px;padding:7px 10px;border-radius:8px;background:var(--mixedd);color:var(--mixed)}
.dp-adv summary{display:flex;align-items:baseline;gap:8px;cursor:pointer;list-style:none}.dp-adv summary::-webkit-details-marker{display:none}.dp-adv summary::before{content:"›";color:var(--t3);transition:transform .15s}.dp-adv[open] summary::before{transform:rotate(90deg)}
.dp-adv summary small{font-size:12px;color:var(--t3)}.dp-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(220px,1fr));gap:10px 16px;margin-top:10px;align-items:end}
.dp-lab{display:inline-flex;align-items:center;gap:6px;min-height:20px}.dp-grid .seg{align-self:flex-start}.dp-grid .chk{min-height:36px}.dp-in{display:flex;align-items:center;gap:6px}.dp-in input{width:100%;min-width:0}.dp-in em{font-style:normal;color:var(--t3);font-size:12px;white-space:nowrap}
.dp-ev{display:flex;flex-direction:column;max-height:320px;overflow:auto}.dp-evr{display:grid;grid-template-columns:150px 1fr;gap:10px;padding:6px 2px;border-bottom:1px solid var(--b1);font-size:13px}.dp-evr small{color:var(--t3)}
.dp-evr[data-kind=paper_in] span{color:var(--t1);font-weight:600}
.ck{display:grid;grid-template-columns:repeat(auto-fit,minmax(340px,1fr));gap:12px}.ck-c{border:1px solid var(--b1);border-radius:10px;padding:10px 12px;background:var(--s1);display:flex;flex-direction:column;gap:8px}
.ck-c.met{border-color:color-mix(in srgb,var(--long) 55%,var(--b1))}.ck-h{display:flex;align-items:center;gap:8px;flex-wrap:wrap}.ck-h small{flex-basis:100%;color:var(--t2);font-size:12px}
.ck-rows{display:flex;flex-direction:column;gap:4px}.ck-row{display:flex;align-items:center;gap:8px;padding:6px 10px;border-radius:8px;font-size:13px;background:var(--s2)}
.ck-row.yes{background:var(--longd)}.ck-row.no{background:var(--shortd)}.ck-ic{display:inline-flex;align-items:center;justify-content:center;width:20px;height:20px;border-radius:50%;flex:none;font-style:normal;font-weight:700;color:var(--t3)}
.ck-row.yes .ck-ic{background:var(--long);color:#fff}.ck-row.no .ck-ic{background:var(--short);color:#fff}.ck-t{flex:1;min-width:0}.ck-t u{text-decoration:none;font-weight:600;color:var(--t2)}
.ck-v{flex:none;font:500 12px var(--mono);font-feature-settings:"tnum";color:var(--t2);white-space:nowrap}.ck-v i{font-style:normal;color:var(--t3);margin:0 2px}.note-box{padding:10px 14px;border-radius:10px;background:var(--s2);border:1px solid var(--b1);color:var(--t1);font-size:13px}.dp-strip{display:flex;flex-wrap:wrap;gap:8px}.dp-strip>span{display:flex;flex-direction:column;gap:2px;padding:8px 12px;border-radius:10px;background:var(--s1);border:1px solid var(--b1);min-width:120px}.dp-strip small{font-size:11px;color:var(--t3)}.dp-strip b{font:600 15px var(--mono);font-feature-settings:"tnum"}.dp-strip em{display:inline-flex;gap:4px;font-style:normal}.dp-strip>span.warn{border-color:var(--mixed)}.dp-dot{display:inline-flex;align-items:center;justify-content:center;width:18px;height:18px;border-radius:50%;font:700 10px var(--sans);font-style:normal}.dp-dot.on{background:var(--longd);color:var(--long)}.dp-dot.off{background:var(--s2);color:var(--t3)}.sso-only{min-height:100vh;display:grid;place-items:center;padding:20px}.sso-only .card{max-width:420px;text-align:center}.sso-only h3{margin:0 0 6px}.bk-danger{color:var(--short)!important;border-color:color-mix(in srgb,var(--short) 40%,var(--b2))!important}.primary.bk-danger{background:var(--short)!important;color:#fff!important;border-color:var(--short)!important}.primary.bk-danger:disabled{opacity:.45}
.dp-phase{margin-top:8px;padding:6px 10px;border-radius:8px;background:var(--s2);font:500 13px var(--sans);color:var(--t2);display:flex;align-items:center;gap:8px}
.dp-phase.ph-running{background:color-mix(in srgb,var(--long) 9%,var(--s1));color:var(--t1)}.dp-phase.ph-starting,.dp-phase.ph-noprice{background:color-mix(in srgb,var(--mixed,#d97706) 10%,var(--s1))}
.dp-spin{display:inline-block;width:11px;height:11px;border:2px solid currentColor;border-right-color:transparent;border-radius:50%;animation:dpspin .9s linear infinite;margin-right:5px;vertical-align:-1px}
@keyframes dpspin{to{transform:rotate(360deg)}}@media (prefers-reduced-motion:reduce){.dp-spin{animation:none}}
.dp-tx td{vertical-align:middle}.dp-txr{cursor:pointer}.dp-txr:hover{background:var(--s2)}.dp-legr{cursor:pointer;background:color-mix(in srgb,var(--acc) 4%,var(--s1))}.dp-legr:hover{background:color-mix(in srgb,var(--acc) 9%,var(--s1))}
.dp-x{border:0;background:none;color:var(--t2);cursor:pointer;font-size:13px;padding:2px 4px}
.dp-side{display:inline-block;padding:1px 6px;border-radius:4px;font:600 10.5px var(--sans);letter-spacing:.3px}.dp-side.b{background:color-mix(in srgb,var(--acc) 14%,transparent);color:var(--acc)}.dp-side.s{background:color-mix(in srgb,var(--short) 14%,transparent);color:var(--short)}
.dp-st{font-size:10.5px;padding:1px 8px}
.dp-legm{max-width:1180px;width:96vw}.dp-cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:12px}
.dp-oc{border:1px solid var(--b1);border-radius:10px;padding:12px 14px;background:var(--s1)}.dp-oh{display:flex;align-items:center;gap:8px;margin-bottom:2px}.dp-oh b{font:600 14px var(--sans)}
.dp-oc dl{display:grid;grid-template-columns:auto 1fr;gap:6px 12px;margin:10px 0 0;font-size:12.5px}.dp-oc dt{color:var(--t2)}.dp-oc dd{margin:0;text-align:right;color:var(--t1)}
.modal.wide{max-width:1100px;width:95vw}
.bk-paste{display:flex;gap:8px;margin-top:8px}.bk-paste input{flex:1;min-width:0;font-size:12px}
.bk-conn{display:flex;flex-direction:column;gap:8px;margin:10px 0 4px;padding:10px 12px;border-radius:10px;background:var(--s2)}.bk-conn-row{display:flex;align-items:center;gap:10px;flex-wrap:wrap;font-size:13px}.bk-conn-acts{margin-left:auto;display:flex;gap:6px;flex-wrap:wrap;justify-content:flex-end}.bk-conn-acts button{white-space:nowrap}.bk-bad{color:var(--short)}.bk-halted{display:flex;flex-direction:column;gap:6px;align-items:flex-start}.bk-halted b{font-weight:700}.ck{align-items:start}.ck-c.wide{grid-column:1/-1}.ck-c.wide .ck-rows{display:grid;grid-template-columns:repeat(auto-fill,minmax(400px,1fr));gap:4px 8px}.ck-row{padding:5px 10px}.ck-j{font:700 10.5px var(--sans);font-style:normal;color:var(--t3);letter-spacing:.04em;width:28px;flex:none;text-align:center}
@media (max-width:600px){.ck-row{flex-wrap:wrap}.ck-v{margin-left:56px}.ck{grid-template-columns:1fr}.ck-c.wide .ck-rows{grid-template-columns:1fr}.dp-evr{grid-template-columns:1fr;gap:2px}}
/* 2026-12-14 the deployment page: tabs, filter bars, tall tables, per-leg actions */
.dp-tabbar{display:flex;gap:2px;border-bottom:1px solid var(--b1);overflow-x:auto;scrollbar-width:thin}.dp-tabbar button{background:none;border:0;border-bottom:2px solid transparent;border-radius:0;padding:9px 14px;margin-bottom:-1px;font:600 13px var(--sans);color:var(--t2);white-space:nowrap;cursor:pointer;display:inline-flex;gap:6px;align-items:center}.dp-tabbar button:hover{color:var(--t1)}.dp-tabbar button.on{color:var(--acc);border-bottom-color:var(--acc)}.dp-n{font:600 11px var(--sans);font-style:normal;padding:1px 7px;border-radius:999px;background:var(--shortd);color:var(--short)}
.dp-flt{display:flex;flex-wrap:wrap;gap:8px 10px;align-items:center}.dp-flt .seg button{padding:5px 11px}.dp-q{width:260px;max-width:100%;min-height:32px;padding:4px 10px;border:1px solid var(--b2);border-radius:8px;background:var(--s1);color:var(--t1);font:500 13px var(--sans)}.c-h .dp-q{margin-left:auto}.dp-fl{display:inline-flex;align-items:center;gap:6px;font:600 12px var(--sans);color:var(--t2)}.dp-fl input{width:150px;min-height:32px;padding:3px 8px;border:1px solid var(--b2);border-radius:8px;background:var(--s1);color:var(--t1);font:500 13px var(--sans)}.dp-flt select{width:auto;min-height:32px;padding:3px 8px;border:1px solid var(--b2);border-radius:8px;background:var(--s1);color:var(--t1);font:500 13px var(--sans)}.dp-fr{margin-left:auto;display:inline-flex;gap:8px;align-items:center}
.tw.dp-tall{max-height:min(640px,70vh);overflow:auto}.tw.dp-tall thead th{position:sticky;top:0;z-index:1}.t tr.dp-t1>td{border-top:2px solid var(--b2)}.t td.dp-wrap{white-space:normal;min-width:260px;max-width:620px;line-height:1.45}.t td.dp-why{max-width:220px;overflow:hidden;text-overflow:ellipsis}.dp-rowacts{display:flex;gap:6px;justify-content:flex-end}.dp-msg{display:flex;gap:10px;align-items:flex-start}.dp-msg>span{flex:1;min-width:0}.dp-h4{margin:16px 0 8px;font:600 13px var(--sans);color:var(--t2)}.dp-indt td small{color:var(--t2)}
@media (max-width:700px){.dp-q{width:100%}.c-h .dp-q{margin-left:0}.dp-fr{margin-left:0}.dp-fl input{width:130px}}
.bk-ca-tiles{margin:0 0 4px}.bk-ca-steps{max-height:220px;overflow:auto;font:500 12.5px/1.6 var(--sans);margin:10px 0}.bk-ca-deps{margin:4px 0 10px;padding-left:18px}
.dev-list{display:flex;flex-direction:column;gap:6px;max-height:240px;overflow:auto}.dev-row{display:flex;align-items:center;gap:10px;padding:8px 10px;border:1px solid var(--b1);border-radius:8px}
.dev-row>span{display:flex;flex-direction:column;gap:2px;min-width:0;flex:1}.dev-row b{font-size:13px}.dev-row>span .chip{align-self:flex-start;margin:2px 0}.dev-row small{font-size:11.5px}
.auth .code-in{font:600 22px/1 var(--mono,monospace);letter-spacing:8px;text-align:center}.auth .remember{display:flex;gap:8px;align-items:center;font-size:13px;color:var(--t2)}
`;
