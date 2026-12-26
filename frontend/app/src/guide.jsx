// Docs tab of the customer edition (file kept as guide.jsx): how to use Hyperplane and how to think with it, in plain words.
// It explains what every part MEANS — never how anything is calculated (the method stays private).
import React, { useEffect, useRef, useState } from "react";
import { BrandBand, Icon } from "./core.jsx";
import { addCss } from "./core.jsx";

const Bars = ({ v, d = "up" }) => {
  const lit = Math.max(1, Math.min(5, Math.ceil(v / 20)));
  return <span className={`meter ${d}`}><span className="bars" aria-hidden="true">{[1, 2, 3, 4, 5].map(i => <i key={i} className={i <= lit ? "on" : ""}/>)}</span>{v}%</span>;
};
const Tag = ({ k, children }) => <span className={`dirtag ${k}`}>{children}</span>;
const Tip = ({ kind = "tip", title, children }) => (
  <div className={`g-note ${kind}`}><div className="g-note-t"><Icon name={kind === "rule" ? "star" : kind === "warn" ? "alert" : "bulb"} size={14}/> {title}</div><div>{children}</div></div>
);

function Quadrants() {
  const q = [
    ["Strong + Downtrend", "Strong selling in this group. Not a place to buy.", "q-sb"],
    ["Strong + Uptrend", "The leaders. Most buying, strong trend. Start your search here.", "q-good"],
    ["Weak + Downtrend", "The laggards. Weak and falling. Avoid for buying.", "q-bad"],
    ["Weak + Uptrend", "Getting better, but still weak. Watch — it may become a leader later.", "q-wb"],
  ];
  return (
    <div className="g-quad">
      <div className="g-quad-y">↑ stronger</div>
      <div className="g-quad-grid">{q.map(([t, d, c]) => <div key={t} className={`g-q ${c}`}><b>{t}</b><span>{d}</span></div>)}</div>
      <div className="g-quad-x">← more downtrend · more uptrend →</div>
    </div>
  );
}

const ALL_SECTIONS = [
  { id: "welcome", t: "Welcome", body: <>
    <p><b>Hyperplane</b> shows you, in one screen, <b>which way Indian stocks are trending and how strong that trend is</b> — stock by
      stock, and also for every <b>sector</b> and <b>industry</b>. It helps you find good candidates quickly and avoid weak ones.</p>
    <p><b>The side menu on the left</b> lists the applications on your plan — <b>Deep Research</b> (the Control Tower: filters, summary
      tiles, sector and industry charts and the full stock list), <b>AI Mode</b> and <b>AI Portfolio Analyser</b> — and,
      below them, <b>Docs</b> and <b>Helpdesk</b>. It starts narrow — each icon with its name underneath. Press <b><Icon name="menu" size={14} title="menu"/></b> at the top of the
      menu to open it wider, and <b>«</b> to make it narrow again. Your choice is remembered on this device. The menu shows up to
      <b> 6 pinned apps</b>; <b>More apps</b> at the bottom lists every app on your plan — search them, open one, or press the pin to put it
      in the menu (or take it out). Your pins are saved to your account. On a phone, tap <b><Icon name="menu" size={14} title="menu"/></b> (top left) to open
      the menu. If an application is missing from your menu, it is not part of your plan — ask us in the Helpdesk. The menu under
      <b> your name</b> (top right) has:</p>
    <ul>
      <li><b>Account</b> — your details, your plan, its applications and how long your access lasts.</li>
      <li><b>Helpdesk</b> — ask us anything; our replies arrive there and on the <Icon name="bell" size={14}/> bell.</li>
      <li><b>Docs</b> — this page. Sections <b className="g-gold">9</b> and <b className="g-gold">10</b> are a must-read.</li>
      <li><b>Appearance</b> — switch between the dark and the light screen. Your choice is remembered on this device.</li>
      <li><b>Sign out</b>.</li>
    </ul>
    <p><b>Data as of</b> (top right) tells you when the data was taken. Trends change during the day, so always glance at it.</p>
    <Tip kind="warn" title="Hyperplane is a filter, not a buy / sell signal">It tells you where the strength is. It does not tell you
      what to buy, at what price, or when. Always check the chart yourself and decide your own entry, stop-loss and position size.</Tip>
  </> },

  { id: "quick", t: "Quick start in 5 steps", body: <>
    <ol className="g-steps">
      <li><b>Check the market mood.</b> Look at the tiles: are there many more <Tag k="up">▲ Uptrend</Tag> stocks than
        <Tag k="down">▼ Downtrend</Tag>? A strong market makes everything easier.</li>
      <li><b>Find the strong sectors.</b> In <i>Sector Strength Leaderboard</i>, look at the bubbles in the <b>top-right</b>
        (Strong + Uptrend). Click one or more to select them.</li>
      <li><b>Find the strong industries inside them.</b> The <i>Industry Bias Momentum</i> chart now shows only those sectors'
        industries. Again prefer the top-right ones and click them.</li>
      <li><b>Pick the stocks.</b> In <i>Master data</i>, keep <b>Trend = Up</b>, <b>Stock reliability = Strong</b>, and sort by
        <i>Strongest uptrend first</i>. Prefer stocks whose timeframe meters are green on the timeframes you care about.</li>
      <li><b>Confirm and copy.</b> Click a stock to open its card. Check that its sector and industry are strong too, then
        <b> Copy / TV</b> it into your TradingView watchlist and do your own chart check.</li>
    </ol>
  </> },

  { id: "words", t: "Key words explained", body: <>
    <h3>Trend — which way the stock is moving</h3>
    <div className="g-defs">
      <div><Tag k="up">▲ Uptrend</Tag><span>Price is moving up on that timeframe.</span></div>
      <div><Tag k="down">▼ Downtrend</Tag><span>Price is moving down on that timeframe.</span></div>
      <div><Tag k="side">◆ Sideways</Tag><span>No clear direction — price is going nowhere. There is no edge here.</span></div>
    </div>
    <h3>Trend strength — how strong and clean that trend is (0–100%)</h3>
    <p>Shown as a bar meter: more bars lit = stronger trend. Green = uptrend strength, red = downtrend strength, grey = sideways.</p>
    <p>Long bars run from <b>−100 to +100</b> with a <b>0 mark in the middle</b>: a bar to the <b>right</b> of 0 is an uptrend, to the <b>left</b> a downtrend; the longer the bar, the stronger the trend.</p>
    <div className="g-defs">
      <div><Bars v={88}/><span><b>81–100% · Strong</b> — a clear, powerful trend.</span></div>
      <div><Bars v={70}/><span><b>61–80% · Good</b> — a healthy trend.</span></div>
      <div><Bars v={45}/><span><b>31–60% · Average</b> — a trend, but not a convincing one yet.</span></div>
      <div><Bars v={27}/><span><b>24–30% · Weak</b> — only just a trend.</span></div>
      <div><Bars v={12} d="side"/><span><b>Below 24% · Sideways</b> — no clear trend.</span></div>
      <div><Bars v={85} d="down"/><span>Red = the same scale, but for a <b>down</b>trend (85% = a strong downtrend).</span></div>
    </div>
    <Tip kind="warn" title="Strength is NOT a price target">“84%” means the trend is very strong and clean right now. It does
      <b> not</b> mean the price will rise 84%, and it is not a probability. Price changes are shown separately, e.g. “+2.1% today”.</Tip>
    <h3>Regime analyser — is the current regime of the stock up or down?</h3>
    <p>The <b>regime</b> tells you whether the stock is in an up phase or a down phase right now. Hyperplane trusts a trend only
      when it goes the same way as the regime. If the regime is down, a rise is <b>not trusted yet</b>: it is shown as
      <Tag k="side">◆ Sideways</Tag>, even if it looks strong. This applies to every timeframe and to all three applications.</p>
    <div className="g-defs">
      <div><span className="rgtag good"><i>▲</i>Regime up</span><span>The current regime of the stock is up.</span></div>
      <div><span className="rgtag mid"><i>↘</i>Regime turning down</span><span>The regime is still up, but it has started changing from up to down. A complete change to down is expected soon.</span></div>
      <div><span className="rgtag bad"><i>▼</i>Regime changed to down</span><span>The change from up to down is complete (since the previous trading day).</span></div>
      <div><span className="rgtag bad"><i>▼</i>Regime down</span><span>The current regime of the stock is down. Any rise is not trusted until it turns up.</span></div>
      <div><span className="rgtag mid"><i>↗</i>Regime turning up (not confirmed)</span><span>The regime is down, but recently it has started changing towards up. It is not confirmed and can turn down again at any time, so monitor it for a few more days.</span></div>
      <div><span className="rgtag good"><i>▲</i>Regime changed to up</span><span>The change from down to up is complete (since the previous trading day).</span></div>
    </div>
    <p>Next to the regime, Hyperplane also tells you what it means for the stock itself. For example, "the stock is falling
      along with it, stay away until the regime turns up", or "the stock is still rising, but this rise may not last, protect
      your gains". The Deep Research shows every stock's regime in the <b>Regime</b> column, with a filter above the stock list.</p>
    <h3>Timeframes — how far you are looking</h3>
    <table className="g-table"><tbody>
      <tr><td><b>Daily</b></td><td>Short term — the last days to a few weeks. For short-term traders.</td></tr>
      <tr><td><b>Weekly</b></td><td>The last few weeks to months. For swing traders.</td></tr>
      <tr><td><b>Monthly</b></td><td>Several months. For positional traders.</td></tr>
      <tr><td><b>Quarterly</b></td><td>About a year or more. For investors.</td></tr>
      <tr><td><b>Yearly</b></td><td>The long-term picture over years.</td></tr>
      <tr><td><b>Balanced · Swing · Investing</b></td><td>All five blended into one number for your trading style — Balanced: all equal ·
        Swing: Monthly &amp; Quarterly count most (D 10 · W 20 · M 30 · Q 30 · Y 10 %) · Investing: Quarterly &amp; Yearly count most (D 0 · W 5 · M 15 · Q 40 · Y 40 %).</td></tr>
    </tbody></table>
    <h3>Stock reliability</h3>
    <p>How steady the stock's whole price history is, as a 0–100 stability score: how deep and how recently it fell, how close it
      stays to its peak, how calmly it rises, how fast it ran up and whether its price zones keep stepping up. <b>High</b> = 58 and above,
      <b>Medium</b> = 30 to 57, <b>Low</b> = below 30, or it once fell more than 70% (a huge fall, e.g. Vodafone Idea). Prefer <b>High</b>.</p>
    <p><b><Icon name="flame" size={14}/> Stretched</b> — the stock has run up <b>3× or more in about a year</b> (for example ₹100 → ₹1,000). A big winner,
      but prices this stretched often fall back sharply. It is shown with a <Icon name="flame" size={14} title="flame"/> and is never called a “best case” —
      <b>don't chase it</b>; wait for it to cool down.</p>
    <h3>Sector and industry</h3>
    <p>A <b>sector</b> is a big group (for example Bank, IT, Healthcare). An <b>industry</b> is a smaller group inside it
      (for example Pharmaceuticals inside Healthcare). Stocks in the same group usually move together.</p>
    <h3>Other words</h3>
    <ul>
      <li><b>Market cap</b> — company size: Large, Mid, Small, Others.</li>
      <li><b>F&amp;O</b> — the stock also trades in Futures &amp; Options.</li>
      <li><b>Chart left ↔ right</b> — whether more of a group is in an uptrend (right) or a downtrend (left).</li>
    </ul>
  </> },

  { id: "filters", t: "The filter bar", body: <>
    <p>The filter bar at the top of the Control Tower narrows down what you see. Filters work together (all of them must match).</p>
    <table className="g-table"><tbody>
      <tr><td><b>Trading mode</b><span className="g-sub">Balanced · Swing · Investing</span></td>
        <td>Start here. Pick your <b>trading style</b> — it blends <b>all five timeframes</b> into one number, giving more weight to the
          ones that matter for how long you hold (see the table below). The whole page — list, tiles, charts and stock card — follows it.
          Picking a mode <b>clears the Timeframe</b> filter.</td></tr>
      <tr><td><b>Timeframe · one</b><span className="g-sub">D · W · M · Q · Y</span></td>
        <td>Pick a single timeframe to see <b>only that one</b> — for example <b>W</b> shows the weekly trend alone. The Trading mode
          switches off; clear the timeframes to go back to it.</td></tr>
      <tr><td><b>Timeframe · several</b><span className="g-sub">e.g. D + W</span></td>
        <td>Pick more than one. A stock counts as an uptrend <b>only if it is up on all of them</b> — a stricter check.</td></tr>
      <tr><td><b>Trend</b></td><td>All, ▲ Up, ▼ Down or ◆ Sideways on the chosen timeframe(s). Up / Down also sorts the list for you.</td></tr>
      <tr><td><b>Market cap</b></td><td>Large, Mid, Small, Others — pick one or more.</td></tr>
      <tr><td><b>Stock reliability</b></td><td>Strong, Moderate, Weak — pick one or more.</td></tr>
      <tr><td><b>Segment</b></td><td>F&amp;O only — just stocks that trade in futures &amp; options.</td></tr>
      <tr><td><b>Sector / Industry</b></td><td>Pick one or more from the list (or click bubbles in the charts). Removing a sector also removes its industries.</td></tr>
      <tr><td><b><Icon name="x" size={14}/> Reset</b></td><td>Clears every filter at once.</td></tr>
    </tbody></table>
    <h3>How much each timeframe counts in each style</h3>
    <table className="g-table g-weights"><thead><tr><th>Style</th><th>D</th><th>W</th><th>M</th><th>Q</th><th>Y</th><th>Best for</th></tr></thead><tbody>
      <tr><td><b>Balanced</b></td><td>20%</td><td>20%</td><td>20%</td><td>20%</td><td>20%</td><td>a general, all-round view</td></tr>
      <tr><td><b>Swing</b></td><td>10%</td><td>20%</td><td className="hi">30%</td><td className="hi">30%</td><td>10%</td><td>swing &amp; positional trades — weeks to months</td></tr>
      <tr><td><b>Investing</b></td><td>0%</td><td>5%</td><td>15%</td><td className="hi">40%</td><td className="hi">40%</td><td>holding for a year or more</td></tr>
    </tbody></table>
    <Tip title="Each filter has an ⓘ">Hover or tap the small ⓘ next to a name for a one-line reminder.</Tip>
  </> },

  { id: "tiles", t: "Summary tiles", body: <>
    <ul>
      <li><b>Stocks in view</b> — how many stocks match your filters.</li>
      <li><b>▲ Uptrend / ▼ Downtrend / ◆ Sideways</b> — how many of them are in each state (each stock is counted once). The thin bar shows the share.
        This is the <b>market mood</b>: many more uptrends than downtrends = a supportive market.</li>
      <li><b>Strongest / Weakest sector</b> — the sector at the top and at the bottom of the strength ranking.</li>
    </ul>
  </> },

  { id: "sectors", t: "Sector & industry charts", body: <>
    <p>Two charts sit side by side: <b>Sector Strength Leaderboard</b> (left) and <b>Industry Bias Momentum</b> (right).
      Each bubble is a group of stocks.</p>
    <ul>
      <li><b>Left ↔ right</b> = trend: further right = more of the group in an uptrend, further left = more in a downtrend.</li>
      <li><b>Down ↕ up</b> = strength (0–100): higher = stronger.</li>
      <li><b>Bubble size</b> = activity: bigger = more happening in that group.</li>
    </ul>
    <Quadrants/>
    <h3>Using the charts</h3>
    <ul>
      <li><b>Click a bubble</b> to select it (white ring); the other bubbles fade. Click more bubbles to select several. Click again to remove.</li>
      <li>Selecting sectors shows only <b>their</b> industries on the right chart, and filters the stock list below.</li>
      <li>Selecting industries filters the stock list to those industries.</li>
      <li><b>Bubble / List</b> switch: the list shows the ranking as bars, if you prefer numbers.</li>
      <li>The charts follow the <b>Timeframe</b> you picked — compare <i>D</i> with <i>M</i> to see short-term vs medium-term leaders.</li>
    </ul>
  </> },

  { id: "table", t: "Master data (the stock list)", body: <>
    <table className="g-table"><tbody>
      <tr><td><b>Stock</b></td><td>Symbol and name. <span className="fno">F&amp;O</span> = trades in F&amp;O. <b>⇅</b> = timeframes disagree.</td></tr>
      <tr><td><b>Sector · Industry</b></td><td>The groups the stock belongs to.</td></tr>
      <tr><td><b>Price</b></td><td>Last price and today's change in %. <b>This</b> is the price move.</td></tr>
      <tr><td><b>Trend</b></td><td>Uptrend, Downtrend or Sideways for the timeframe(s) you picked.</td></tr>
      <tr><td><b>Trend strength</b></td><td>How strong that trend is, 0–100%, with a bar.</td></tr>
      <tr><td><b>Trend strength by timeframe</b></td><td>One meter per timeframe, Daily to Yearly — see at a glance where the stock is strong.</td></tr>
      <tr><td><b>Ticker copy</b></td><td><b>⎘</b> copies the symbol, <b>TV</b> copies it in TradingView format.</td></tr>
    </tbody></table>
    <ul>
      <li><b>Search</b> by symbol or name. The default sort, <b>Best uptrend first</b>, puts reliable, not-stretched uptrends at the
        top; you can also sort by pure strongest uptrend, strongest downtrend, biggest gain today or name.</li>
      <li><b>Ticker copy · N</b> (top right of the table) copies <b>every stock in your current list</b>: <i>Copy</i> gives
        <code>A,B,C</code>; <i>TV</i> gives <code>NSE:A,NSE:B,</code> — paste it into a TradingView watchlist.</li>
      <li>Click any row to open the <b>stock card</b>.</li>
    </ul>
  </> },

  { id: "card", t: "The stock card", body: <>
    <ul>
      <li><b>Header</b> — name, sector › industry, size, F&amp;O, <b>stock reliability</b>, price and today's change, and
        <b> Copy &lt;symbol&gt;</b> to copy just this stock.</li>
      <li><b>Overall trend</b> — the same meter as in AI Mode: the stock (50%), its sector (25%) and its industry (25%)
        combined into one needle, with the number below the dial (e.g. “38% · Average uptrend”) and the three inputs underneath.
        On the downtrend side the number is red with a minus, e.g. “−24%”. Next to it: the <b>Direction</b> (one-directional up /
        down, or sideways), the verdict and a one-line summary of the stock.</li>
      <li><b>AI insights</b> — the stock, its <b>sector</b> and its <b>industry</b> read together, three short lines
        (<b>Good</b> · <b>Watch out</b> · <b>Focus</b>) and a verdict:
         <b><Icon name="check" size={14}/> Best case</b> (all three strong), <b><Icon name="alert" size={14}/> Careful</b> (strong stock, weak group), <b><Icon name="half" size={14}/> Okay</b> (group only average),
         <b><Icon name="eye" size={14}/> Watch</b> (strong group, but the stock is weak or only average) or <b><Icon name="x" size={14}/> Avoid for buying</b>. Sector and industry use the same
        words on their strength: <b>Weak</b> 0–30% · <b>Average</b> 31–60% · <b>Good</b> 61–80% · <b>Strong</b> 81–100%. A group backs the stock
        when it is Good or Strong, and counts against it when it is Weak.</li>
      <li><b>Timeframe rows</b> — Daily to Yearly, each with a bar, “xx% strength” and Uptrend / Downtrend / Sideways.</li>
      <li><b>Sector &amp; industry strength</b> — how strong the stock's sector and industry are (0–100%) on every timeframe, and their
        rank: <b>#3/26</b> means 3rd strongest of 26 sectors. ▲ / ▼ = how many stocks in the group are rising / falling.</li>
      <li><b>Top 5 strongest in its industry</b> — the best stocks of the same industry. Click one to open it; the copy button copies those 5.</li>
    </ul>
    <Tip title="Read the card top-down">First: is the sector strong? Then: is the industry strong? Then: is the stock strong on
      the timeframes you trade? Three “yes” answers make a much better candidate than one.</Tip>
  </> },

  { id: "rules", t: "How to think — the golden rules", must: true, body: <>
    <p>Hyperplane is built around one idea: <b>trade with the tide, not against it</b>. These rules help you use it well.</p>
    <Tip kind="rule" title="1 · Go top-down: market → sector → industry → stock">A large part of a stock's move comes from its group. Choose the
      strong groups first, then the strong stocks inside them.</Tip>
    <Tip kind="rule" title="2 · Even a good stock in a weak sector or industry — avoid it">When its sector or industry is weak, money is
      usually leaving the whole group, and a good stock struggles against that current. Prefer strong stocks in strong industries in strong sectors.</Tip>
    <table className="g-table g-matrix"><thead><tr><th>Stock</th><th>Industry / sector</th><th>What to do</th></tr></thead><tbody>
      <tr><td><Tag k="up">Strong</Tag></td><td><Tag k="up">Strong</Tag></td><td><b>Best candidates</b> — focus here.</td></tr>
      <tr><td><Tag k="up">Strong</Tag></td><td><Tag k="down">Weak</Tag></td><td><b>Avoid or wait</b> — fighting its own group.</td></tr>
      <tr><td><Tag k="down">Weak</Tag></td><td><Tag k="up">Strong</Tag></td><td><b>Watch only</b> — a laggard; it may or may not catch up.</td></tr>
      <tr><td><Tag k="down">Weak</Tag></td><td><Tag k="down">Weak</Tag></td><td><b>Avoid</b> for buying.</td></tr>
    </tbody></table>
    <Tip kind="rule" title="3 · Let the timeframes agree">The best trends are up on your timeframe <b>and</b> on the bigger ones. Up on Daily
      but down on Monthly / Yearly is often just a bounce inside a downtrend. When they disagree, wait for them to line up.</Tip>
    <Tip kind="rule" title="4 · Use the timeframe that matches how long you hold">Short-term trades → Daily and Weekly. Swing → Weekly and
      Monthly. Investing → Monthly, Quarterly and Yearly.</Tip>
    <Tip kind="rule" title="5 · Prefer Strong reliability">Weak-reliability stocks can gap and swing wildly even in a good trend.</Tip>
    <Tip kind="rule" title="6 · Sideways means no edge">If the trend is sideways on your timeframe, skip it — there are better candidates.</Tip>
    <Tip kind="rule" title="7 · Respect the market mood">When downtrends far outnumber uptrends in the tiles, be pickier and trade smaller.</Tip>
    <Tip kind="rule" title="8 · Strength is not a target — don't chase">A very strong trend is a reason to look, not a reason to buy at any price.
      A stock marked <b><Icon name="flame" size={14}/> Stretched</b> (3× or more in a year) can fall sharply at any time. Plan your entry on the chart.</Tip>
    <Tip kind="rule" title="9 · Always manage risk">Decide your stop-loss and position size before you enter. Hyperplane shows where the strength
      is — your plan protects your capital.</Tip>
  </> },

  { id: "example", t: "Examples — finding ideas in 2 minutes", must: true, body: <>
    <h3>A swing trader (holds for weeks)</h3>
    <ol className="g-steps">
      <li>Trading mode: pick <b>Swing</b>. Trend: <b>▲ Up</b>. Stock reliability: <b>Strong</b>.</li>
      <li>In the sector chart, click the 2–3 bubbles highest and furthest right.</li>
      <li>In the industry chart, click the strongest industries of those sectors.</li>
      <li>The list now shows strong stocks, in strong industries, in strong sectors, weighted for swing trading (Monthly and Quarterly count most).</li>
      <li>Open the top few cards, check the sector &amp; industry ranks, then <b>Ticker copy · N → TV</b> and paste into TradingView.</li>
    </ol>
    <h3>An investor (holds for months or years)</h3>
    <ol className="g-steps">
      <li>Trading mode: <b>Investing</b>. Trend: <b>▲ Up</b>. Market cap: <b>Large</b> and <b>Mid</b>. Reliability: <b>Strong</b>.</li>
      <li>Use the <b>Investing</b> mode in the Trading mode filter — it gives Quarterly and Yearly the most weight.</li>
      <li>Shortlist stocks that are <b>One-directional up</b>, then study the businesses.</li>
    </ol>
    <h3>Spotting what to avoid</h3>
    <ul>
      <li>Trend: <b>▼ Down</b> shows the weakest stocks — check before buying anything on that list.</li>
      <li>Bubbles in the bottom-left (Weak + Downtrend) are groups to stay away from for buying.</li>
    </ul>
  </> },

  { id: "simple", t: "AI Mode & the overall trend meter", body: <>
    <p>Open <b>AI Mode</b> in the side menu on the left. Type a company name or ticker, pick it from the list, and the page shows:</p>
    <ul>
      <li><b>Trading mode</b> — Balanced, Swing or Investing. It is the same setting as Deep Research; changing it in one changes both.</li>
      <li><b>Hyperplane AI summary</b> — one verdict and a short paragraph in plain words, then four tiles:
        <b> Stock trend strength</b>, <b>Sector strength</b>, <b>Industry strength</b> (all in %, on a bar from −100 to +100: right of 0 = uptrend / bullish, left of 0 = downtrend / bearish — for the sector and industry the side is the same as in the bubble chart) and <b>Historical reliability</b>{" "}
        (High = Strong, Medium = Moderate, Low = Weak reliability).</li>
      <li><b>Overall trend meter</b> — the stock, its sector and its industry combined into one needle (how it is worked out is below).</li>
    </ul>
    <Tip kind="warn" title="Percentages are trend strength, not price moves">“−49%” means a fairly strong <b>down</b>trend — it does not mean the
      price fell 49%. Anything on the downtrend side is shown in red with a minus sign.</Tip>

    <h3>How the overall trend meter is calculated</h3>
    <p><b>Step 1 — put the three parts on one scale</b>, from −100 (strong downtrend) to +100 (strong uptrend):</p>
    <table className="g-table"><tbody>
      <tr><td><b>Stock</b></td><td>The stock's trend strength as it is — already on this scale (e.g. −49 for a downtrend, +62 for an uptrend).</td></tr>
      <tr><td><b>Sector</b></td><td>Sector strength is 0–100%, where <b>50% is neutral</b>. It becomes <b>(sector − 50) × 2</b>:
        50% → 0 · 75% → +50 · 100% → +100 · 25% → −50 · 0% → −100.</td></tr>
      <tr><td><b>Industry</b></td><td>Same as the sector: <b>(industry − 50) × 2</b>.</td></tr>
    </tbody></table>
    <p><b>Step 2 — combine them with fixed weights:</b> <b>Stock 50%</b> · <b>Sector 25%</b> · <b>Industry 25%</b>.
      In other words: overall = 0.5 × stock + 0.25 × sector + 0.25 × industry. The stock counts most because it is what you
      trade; its groups adjust the picture. If the sector or industry has no data, its share goes to the parts that do.</p>
    <p><b>Step 3 — read the needle</b> with the same cut-offs used everywhere in Hyperplane:</p>
    <table className="g-table"><tbody>
      <tr><td><b>+81 to +100</b></td><td>Strong uptrend</td></tr>
      <tr><td><b>+61 to +80</b></td><td>Good uptrend</td></tr>
      <tr><td><b>+31 to +60</b></td><td>Average uptrend</td></tr>
      <tr><td><b>+24 to +30</b></td><td>Weak uptrend</td></tr>
      <tr><td><b>−23 to +23</b></td><td>Sideways — no clear direction (the number still shows which way it leans)</td></tr>
      <tr><td><b>−24 to −30</b></td><td>Weak downtrend</td></tr>
      <tr><td><b>−31 to −60</b></td><td>Average downtrend</td></tr>
      <tr><td><b>−61 to −80</b></td><td>Good downtrend</td></tr>
      <tr><td><b>−81 to −100</b></td><td>Strong downtrend</td></tr>
    </tbody></table>
    <h3>Worked example — Indian Oil (IOC), Balanced mode</h3>
    <table className="g-table"><tbody>
      <tr><td><b>Stock</b></td><td>−49% → <b>−49</b></td></tr>
      <tr><td><b>Sector</b> (Energy)</td><td>52% → (52 − 50) × 2 = <b>+4</b></td></tr>
      <tr><td><b>Industry</b> (Refineries)</td><td>49% → (49 − 50) × 2 = <b>−2</b></td></tr>
      <tr><td><b>Overall</b></td><td>0.5 × (−49) + 0.25 × (+4) + 0.25 × (−2) = −24.5 + 1 − 0.5 = <b>−24% · Weak downtrend</b> (just past the sideways line)</td></tr>
    </tbody></table>
    <p>The stock's average downtrend carries half the weight; its average sector and industry soften it, so the overall picture is a
      weak downtrend. The three inputs are always listed under the meter, so you can check the sum yourself (they are shown rounded, so your own sum may differ by 1).</p>
    <Tip title="Trading mode changes the inputs">The stock, sector and industry numbers follow your trading mode, so the needle moves when
      you switch between Balanced, Swing and Investing.</Tip>
  </> },

  { id: "portfolio", t: "AI Portfolio · Hyperplane AI by QuantFriday", body: <>
    <p>Open <b>AI Portfolio Analyser</b> in the side menu on the left. Add the stocks you own one by one. No quantities are needed, and you can add as many as
      you like. When your list is ready, press <b>Analyse my portfolio</b>. You can add more stocks or edit the list at any time.</p>
    <p><b>Private to you:</b> your stock list is visible only to you, the account holder. It is never visible to other users or to
      the admin, as per SEBI norms. We take the privacy of your investments seriously.</p>
    <h3>What you see</h3>
    <ul>
      <li><b>Hyperplane AI summary</b>: a few short lines about your whole portfolio.</li>
      <li><b>Current strength of the portfolio</b>: one meter for all your stocks together. Right of 0 is moving up, left of 0 is moving down.</li>
      <li>Four coloured boxes with your stocks: <b style={{ color: "var(--short)" }}>Look at first</b>,
        <b style={{ color: "var(--mixed)" }}> Keep an eye on</b>, <b style={{ color: "var(--long)" }}>Doing well</b> and
        <b> Recently listed</b> (less than 3 years of yearly data, so no view yet).</li>
      <li>Next to the coloured boxes, a <b>Trend map</b> with one dot per stock (quarterly trend left to right, yearly trend bottom
        to top). Click a dot to open that stock's card.</li>
      <li><b>Holdings</b>: one card per stock with its status, strength, monthly, quarterly and yearly strength (0% is shown as
        Sideways), its reliability and the reasons in plain words, always open. Show one colour at a time, or sort
        weakest first or best first. To remove a stock, use <b>Edit list</b>.</li>
      <li><b>Download report</b>: <b>PDF</b>, <b>Word</b> or <b>Markdown</b> — a cover page, the summary, the gauge, the colour groups, the Trend map and
        every stock with its reasons. It is made on your own device; your list is not sent anywhere to make it.</li>
      <li><b>Hyperplane AI watch</b>: the stocks of your list that need a look today, each with a better alternative and a
        <b> Swap</b> button. Turn <b>Alerts</b> on and the <Icon name="bell" size={14}/> bell tells you when a stock turns weak.</li>
    </ul>
    <h3>How the strength and colours are decided</h3>
    <p>Hyperplane AI uses <b>only the stock's own data</b>. For the month, the quarter and the year it looks at two things:</p>
    <ul>
      <li><b>The trend</b>: is it going up, flat or going down, and for how long? For example, "going down for the last 3
        quarters" or "turned up this month".</li>
      <li><b>How strong today's price is</b> for this month, quarter and year: very strong, holding up well, weak or very weak.</li>
    </ul>
    <p>These give a strength for each period and one <b>stock strength</b> from −100% to +100%. The quarter counts most, then the
      year, then the month. Daily and weekly moves are left out. The sector and industry are shown on each card for reference only
      (see its ⓘ); they are never used in the strength and never change a colour.</p>
    <p><b>The long-term regime</b> comes first. It works like the regime in <i>Key words explained</i>, but over a longer
      period, because the AI Portfolio Analyser is for holding stocks. If the month, quarter or year goes against the long-term
      regime, it is not trusted yet and is shown as <b>sideways</b>. So a stock whose long-term regime is down cannot be
      <b> Doing well</b>. Each card shows the long-term regime, and the reasons say when it has <b>started changing</b> or has
      <b> changed</b>. The month, quarter and year tiles show the <b>strength</b> of each trend from <b>−100 to +100</b> (minus =
      downtrend, plus = uptrend). This is how strong the trend is, not how much the price moved.</p>
    <table className="g-table"><tbody>
      <tr><td><b>Doing well</b></td><td>Stock strength +24% or more, and the quarterly view is not negative.</td></tr>
      <tr><td><b>Keep an eye on</b></td><td>Stock strength between −24% and +24% (moving sideways), or strong but with a negative
        quarter. Also any stock that went up more than 3 times in a year.</td></tr>
      <tr><td><b>Look at first</b></td><td>Stock strength −24% or lower. Also any stock with low reliability (an unsteady price
        history), whatever its strength.</td></tr>
      <tr><td><b>Recently listed</b></td><td>Less than 3 years of yearly data. No view is given.</td></tr>
    </tbody></table>
    <Tip kind="warn" title="Information, not advice">Hyperplane AI is built on Hyperplane's own quant algorithms (fixed rules on our
      data), with no outside AI service. It describes the trend; it does not tell you to buy or sell. Decide with your own research or a
      SEBI-registered adviser.</Tip>
  </> },

  { id: "builder", app: "builder", t: "AI Portfolio Builder · Hyperplane AI", body: <>
    <p>The <b>AI Portfolio Builder</b> turns an amount into a ready list of stocks, with how many shares of each to buy. It uses the
      same engine as the AI Portfolio Analyser. Depending on your access, the amount, the number of stocks and the options you
      can change may be limited; the page shows your limits under the amount.</p>
    <ol className="g-steps">
      <li><b>Amount to invest.</b> Type it, or pick one of the amounts shown (up to what your access allows).</li>
      <li><b>Number of stocks.</b> Pick one, or <b>Custom</b> for any number from 5 up to what your access allows. The page shows about
        how much goes into each stock.</li>
      <li><b>Market cap and cash.</b> Pick a starting mix, then move the sliders to make it your own. <b>Large cap</b>: 70% large,
        10% mid, 10% small, 10% cash. <b>Mid cap</b>: 20% large, 50% mid, 20% small, 10% cash. <b>Small cap</b>: 15% large, 15% mid,
        60% small, 10% cash. <b>Multi cap</b>: 25% each, with 25% cash. Cash never goes below 5%: it pays for charges and rounding,
        and lets you buy on dips. The plan keeps the cash you chose.</li>
      <li><b>Reliability.</b> High is always used. Where your access allows it, you can add Medium. Low is never used: those stocks once
        fell more than 70%.</li>
      <li><b>More options</b>: the standard settings are long term, proven trends, confirmed uptrend, leave out
        stocks up more than 30% in 3 months, at most 5% in one stock and 10% in one sector, the standard buying pace, and the same
        money in each stock. Where your access does not allow changes, these stay fixed.</li>
    </ol>
    <p>Press <b>Build my portfolio</b>. In a moment you get the shopping list: each stock with its price, the number of whole
      shares, the money and the reasons it was picked, grouped by market cap, plus where the money goes and the cash kept.</p>
    <h3>How Hyperplane AI picks</h3>
    <ul>
      <li>Only stocks whose <b>long-term regime is up</b> and whose long-term trend is strong. If there are not enough, it adds
        stocks whose trend is still building and marks them <b>Building</b>.</li>
      <li>Stocks that have <b>already run up a lot</b> are left out (very fast gains in the last few months, or 3 times in a
        year): most of their move has already happened.</li>
      <li>At least 3 years of price history, and no sector or industry gets too big a share.</li>
      <li>If fewer stocks pass the checks than you asked for, each stock that passed gets a bigger share, so your cash stays
        as you chose. No stock gets more than the single-stock limit (5% of the money as standard), and the page tells you
        when that limit leaves extra cash.</li>
      <li><b>Free float</b> is the part of a company's shares that the public can actually buy and sell: all its shares minus
        those held by the promoters (the founders and their group). One portfolio should hold only a small part of it, so it
        can be sold later without trouble. When a stock would take a large part of its free float, its details say so; with
        <b> Size by free float</b> (More options), no stock gets more than 1% of its free float.</li>
    </ul>
    <p><b>PDF</b>, <b>Word</b> and <b>Markdown</b> download the whole portfolio as a report; <b>Excel</b> saves the list; <b>Ticker copy</b> copies the tickers for TradingView. <b>Send to AI Portfolio
      Analyser</b> puts the stocks in your Analyser list so you can follow them: choose <b>Add to my list</b> to keep the stocks
      already there, or <b>Replace my list</b> to start again with only these.</p>
    <p><b>Save + alerts</b> keeps the portfolio in <b>My portfolios</b>. There, <b>Momentum check</b> re-checks every stock on the
      latest data and suggests a better one for a stock that turned weak; <b>Apply changes</b> updates the saved portfolio. With
      alerts on, the <Icon name="bell" size={14}/> bell tells you about each change.</p>
    <Tip kind="warn" title="A model portfolio, not advice">The builder uses fixed rules on our trend data. Prices change during
      the day, so check each price before you buy. It is for education only: decide with your own research or a SEBI-registered adviser.</Tip>
  </> },

  { id: "sip", app: "sip", t: "AI ETF SIP Builder (Reliable)", body: <>
    <p>The <b>AI ETF SIP Builder</b> plans a SIP in <b>ETFs only</b> — the same amount every month or quarter, ₹5,000 to ₹1 crore:</p>
    <ul>
      <li><b>Core index ETFs</b>, always: Nifty 50 and Next 50 (large), Midcap 150 (mid), Smallcap 250 (small). Set the mix with the sliders.</li>
      <li><b>Gold</b> (10% to start, up to 50%): it moves differently from shares and steadies the SIP.</li>
      <li><b>Number of ETFs</b> (6 to 20): after the core index and gold, the other places go to the strongest ETFs today — themes in an uptrend,
        steady strategy or international ETFs, other broad indices — each kept small and all easy to trade. If fewer qualify, the form tells you.</li>
    </ul>
    <ol className="g-steps">
      <li>Enter the amount and the plan years, set gold and the cap mix, pick the number of ETFs and press <b>Build my SIP</b>.</li>
      <li>The table shows each ETF with the units, the price per unit and the money every month. Click a market in <b>Markets</b> to show only
        its ETFs in the table. <b>How to buy</b> shows the steps in your broker.</li>
      <li>The <b>Growth simulator</b> adds an assumed growth and a yearly step-up — an illustration, not a forecast.</li>
      <li>Press <b>Save</b>; <b>My portfolios</b> tracks it every day. Turn on <b>Alerts</b> inside it.</li>
    </ol>
  </> },

  { id: "msip", app: "msip", t: "AI Momentum SIP Builder (Risk)", body: <>
    <p>The <b>AI Momentum SIP Builder</b> plans a SIP in <b>momentum stocks only</b>, spread over many stocks and sectors even at ₹10,000.
      It carries more risk than ETFs: single stocks can fall sharply.</p>
    <ol className="g-steps">
      <li>Pick the reliability (High, Medium, Low — any mix), the large / mid / small cap mix and how many stocks.</li>
      <li>Each stock gets the <b>same money every month</b>; a costly share is bought every few months by itself.</li>
      <li>Save it, then turn on <b>Alerts</b> in My portfolios: after every update, if a stock's <b>long-term regime turns down</b>, the 🔔 tells
        you, with a better stock and a <b>Swap</b>. Ordinary pullbacks never ask for a swap.</li>
    </ol>
    <Tip kind="warn" title="Higher risk">Invest only money you can keep for years. For education only, not investment advice.</Tip>
  </> },

  { id: "etf", app: "etf", t: "ETF Analyser", body: <>
    <p>The <b>ETF Analyser</b> lists every ETF you can buy on the exchange: gold, silver, the main market indices, sectors and
      themes, strategies and international ETFs. Funds that hold bonds or cash are not included.</p>
    <ul>
      <li><b>Strength</b> is the long-term trend of the ETF on the same −100 to +100 scale as the stocks: above zero and green is an
        uptrend, around zero is sideways, red is a downtrend.</li>
      <li>It opens on <b>Best in segment</b>: one row for each market with its <b>Recommended</b> ETF — the one traded the most every day,
        with a long history, the easiest to buy and to sell. Press the button again to see every ETF.</li>
      <li>Use the type cards, the trend buttons or the search box to find what you want. A row opens the ETF's card.</li>
    </ul>
    <ol className="g-steps">
      <li><b>Basket</b>: press <b>+</b> on any ETF (or <b>Add to basket</b> on its card) — up to 30. The bar at the bottom shows your basket;
        click it to see the list, remove one, or empty it. Your basket is saved to your account.</li>
      <li><b>Analyse basket</b> reads it like the AI Portfolio Analyser: the strength of the basket, a summary, the trend map, and a card for
        each ETF. The <b>AI check</b> shows when an easier ETF follows the same market, or when two ETFs follow the same market.</li>
      <li><b>Save portfolio</b> keeps the basket in <b>My portfolios</b>, tracked from that day as 1 unit of each ETF.
        <b> Download report</b> gives it as a PDF, a Word document or Markdown.</li>
      <li><b>Make it a SIP</b>: the amount, monthly or quarterly, the years and the split (equal, or your own %). You get the same page as the
        AI ETF SIP Builder — save it to track it, set a monthly reminder and send each instalment to Zerodha.</li>
      <li><b>Buy on Zerodha</b>: one time — enter the amount, check the units of each ETF, then confirm on Kite.</li>
    </ol>
  </> },

  { id: "planner", app: "planner", t: "Hyperplane Planner", body: <>
    <p>One place for your to-dos, notes and plans. Everything you write is private to your account.</p>
    <ol className="g-steps">
      <li><b>Notebooks</b> are on the left (Trading journal to start with): <b>+</b> adds one; the three dots beside a notebook rename it, change its colour or
        delete it. Below them are the <b>views</b>: <b>Dashboard</b>, <b>To-do</b>, <b>Planner</b> and <b>Notes</b>. The panel button folds the side into a strip
        of icons when you want more room.</li>
      <li>The <b>Dashboard</b> shows To-do, Planner and Notes on one screen, each with its own scroll bar and a <b>maximise</b> button.
        Drag the line between two parts to make one bigger, or drag the <b>dot</b> where the lines meet to resize all three; double-click for the usual sizes.
        <b>Calendar</b> at the top
        shows your to-dos and dated notes by day (Month), or by the hour (Week).</li>
      <li><b>To-do</b>: type and press Enter — it goes on today. Click the date for Today / Tomorrow / Next week or any day; the clock for a time (24-hour) and a
        length; the three dots to make it repeat. The ring marks it <b>done</b>; the calendar-cross marks it <b>missed</b>. Done and missed to-dos leave the list —
        see them in the Done and Missed tabs. <b>Clear</b> only takes them off the dashboard; they stay in the calendar and the To-do view. A repeating to-do is
        one line: the next one comes when you finish (or miss) this one; the calendar shows its coming days faintly.</li>
      <li><b>Planner</b>: as many planners as you like in a notebook — one per project, study plan or fitness block. Each is a table with <b>Start</b>, <b>End</b>,
        <b> Progress</b> (a slider) and <b>Status</b>. Enter adds the next row, Tab puts a row under the one above, Shift + Tab brings it back. It also works like
        Excel: pick cells, drag the small square to fill down, Ctrl + C to copy into Excel, Ctrl + V to paste rows from Excel. A row with rows under it shows their
        average progress. The eye hides finished rows; one button expands or collapses everything.</li>
      <li><b>Notes</b>: <b>New</b> → a common note or a note for today; give any note a date in the note. Type <b>/</b> for headings, lists, tables, formulas and
        more; paste pictures, formulas from ChatGPT or Claude, and cells from Excel (they become a table); type <b>[[</b> to link notes — <b>Graph</b> shows how they connect.</li>
      <li><b>Search</b> (Ctrl K) finds any word in notes, to-dos and plans. Filter by topic or dates — including <b>This FY</b> / <b>Last FY</b>.</li>
      <li><b>Download</b> notes as a PDF, a Word document or Markdown. The PDF prints English letters, numbers and common signs; for other scripts choose Word.</li>
      <li>Each morning the <b>Inbox</b> lists what is due and late (switch it off at the bottom of the side panel). Deleted notes stay in the <b>Trash</b> for 30 days.</li>
    </ol>
  </> },

  { id: "helpdesk", t: "Helpdesk & notifications", body: <>
    <ol className="g-steps">
      <li>Open the menu under <b>your name</b> (top right) → <b>Helpdesk</b>, and press <b>New query</b>.</li>
      <li>Write a short <b>Subject</b> and choose a <b>Severity</b>: <b>High</b> = something is broken or blocking you,
        <b> Medium</b> = something is not working as expected, <b>Low</b> = a question or a suggestion.</li>
      <li>Describe the issue. You can <b>paste or drop screenshots</b> right into the text (images only — other files are not allowed).</li>
      <li>Press <b>Send</b>. Our replies appear in the conversation, with a red number on the <b><Icon name="bell" size={14}/> bell</b> and a red dot on your name. Click the bell to jump straight to the reply.</li>
      <li>The same bell holds <b>Hyperplane AI alerts</b> for your saved SIPs, saved portfolios and Analyser list: click one to see
        what to remove and the better alternative, then <b>Open</b> to act on it.</li>
      <li>When your question is solved, press <b>Close query</b>. Need more help later? Just raise a new one.</li>
    </ol>
  </> },

  { id: "phone", t: "Use Hyperplane as an app on your phone", body: <>
    <p>Hyperplane installs on your phone like an app: its own icon in your app list, full screen, no browser bar. It updates by
      itself — every time you open it you get the latest version.</p>
    <ol className="g-steps">
      <li><b>Android:</b> open the menu under <b>your name</b> → <b>Mobile app</b> → <b>Download for Android</b>, open the downloaded
        file and tap <b>Install</b> (allow <b>Install unknown apps</b> once if your phone asks). Or in <b>Chrome</b>: <b>⋮ menu</b> →
        <b>Add to Home screen</b> → <b>Install</b>.</li>
      <li><b>iPhone:</b> open Hyperplane in <b>Safari</b>, press the <b>Share</b> button → <b>Add to Home Screen</b> → <b>Add</b>.</li>
      <li>Open <b>Hyperplane</b> from your app list or home screen. You stay signed in, just as in the browser.</li>
      <li><b>Phone notifications</b>: every new Inbox item (stocks to change, a SIP instalment due, a Community mention, news from
        Hyperplane) and your Planner reminders arrive on your phone like any other app's messages. Tap one to open it in the Inbox.
        In the <b>Android app</b>, tap <b>Allow</b> the first time you open it; that's all. Choose which kinds in Android
        <b>Settings → Apps → Hyperplane → Notifications</b>. On <b>iPhone</b> or in Chrome: your name → <b>Account</b> →
        <b>Phone notifications</b> → <b>Turn on</b>, then <b>Allow</b>.</li>
      <li><b>Planner reminders:</b> a to-do or plan with a time reminds you 15 minutes before; day-only ones at 8 am, then at 12, 4 pm and
        7 pm while something is still left. Notes never remind. Switch them off in the Planner (<b>Reminders in the Inbox</b>).</li>
    </ol>
  </> },

  { id: "faq", t: "Questions people ask", body: <>
    <dl className="g-faq">
      <dt>How often is the data updated?</dt><dd>Several times on trading days. The time is always shown as <b>Data as of</b> at the top.</dd>
      <dt>Why can't I find a stock?</dt><dd>Check your filters (press <b>Reset</b>). Indices and ETFs are not listed — only stocks.</dd>
      <dt>Why is a stock strong on Daily but weak on Yearly?</dt><dd>Different timeframes look at different periods. A short-term rise can happen inside a long-term fall — see golden rule 3.</dd>
      <dt>What does “—” mean?</dt><dd>Not enough data for that timeframe yet (for example a recently listed stock).</dd>
      <dt>What is AI Mode?</dt><dd>Switch in the side menu between <b>Deep Research</b> (the full Control Tower) and <b>AI Mode</b>. In AI Mode you type a company name, pick it from the list, and read it in plain words: an <b>overall trend meter</b> (down ← sideways → up; see <b>AI Mode &amp; the overall trend meter</b> above for how it is worked out), and a <b>Hyperplane AI summary</b>: one overall verdict plus four tiles — the stock, its sector and its industry (each as a percentage), and the stock's historical reliability (High / Medium / Low). Hyperplane AI is built on our own quant algorithms (fixed rules on the same data) — no outside AI service.</dd>
      <dt>Can I look at an earlier day?</dt><dd>When it is available, click <b>Data as of</b> at the top, pick a date, then <b>Day open</b> or <b>Day end</b>. The button turns yellow and says <b>Viewing</b> while you look at a past day — open it again and press <b>↺ Latest data</b> to return.</dd>
      <dt>Do the bubble charts follow my filters?</dt><dd>They follow the <b>Timeframe</b> and they filter the list when you click them. They always show the whole market, so you can compare every group.</dd>
      <dt>Is this a recommendation?</dt><dd>No. It is trend information for education — see below.</dd>
    </dl>
  </> },
];

export default function Guide({ disclaimer, apps = null }) {
  // a section tied to an application (e.g. the builder) shows only when the customer's plan has it
  const SECTIONS = ALL_SECTIONS.filter(s => !s.app || !apps || apps.includes(s.app));
  const [active, setActive] = useState(SECTIONS[0].id);
  const refs = useRef({});
  useEffect(() => {
    const io = new IntersectionObserver(es => {
      const vis = es.filter(e => e.isIntersecting).sort((a, b) => a.boundingClientRect.top - b.boundingClientRect.top);
      if (vis[0]) setActive(vis[0].target.id.replace("g-", ""));
    }, { rootMargin: "-80px 0px -65% 0px" });
    Object.values(refs.current).forEach(el => el && io.observe(el));
    return () => io.disconnect();
  }, []);
  const go = id => { const el = refs.current[id]; if (el) el.scrollIntoView({ behavior: "smooth", block: "start" }); };
  return (
    <div className="guide">
      <aside className="g-toc">
        <div className="g-toc-t">Docs</div>
        {SECTIONS.map((s, i) => <button key={s.id} type="button" className={`${active === s.id ? "on" : ""} ${s.must ? "must" : ""}`} onClick={() => go(s.id)} title={s.must ? "Must read" : undefined}><span>{i + 1}</span>{s.t}</button>)}
      </aside>
      <article className="g-body">
        <BrandBand product="Docs" title="Find strong stocks in strong sectors" accent="in minutes" id="g-band"
          sub="Everything on the screen explained in simple words."/>
        {SECTIONS.map((s, i) => (
          <section key={s.id} id={`g-${s.id}`} ref={el => { refs.current[s.id] = el; }} className={`g-sec ${s.must ? "must" : ""}`}>
            <h2><span>{i + 1}</span>{s.t}{s.must && <em className="g-must"><Icon name="star" size={12}/> Must read</em>}</h2>
            {s.body}
          </section>
        ))}
        <section className="g-sec g-disc"><h2>Disclaimer</h2><p>{disclaimer}</p></section>
      </article>
    </div>
  );
}

export const GUIDE_CSS = `
.guide{display:grid;grid-template-columns:230px minmax(0,1fr);gap:22px;margin-top:16px;align-items:start}
.g-toc{position:sticky;top:12px;display:flex;flex-direction:column;gap:2px;background:var(--s1);border:1px solid var(--b1);border-radius:8px;padding:12px}
.g-toc-t{font:600 10px/16px var(--sans);text-transform:uppercase;letter-spacing:.6px;color:var(--t2);padding:2px 8px 8px}
.g-toc button{display:flex;align-items:center;gap:8px;text-align:left;padding:8px;border:0;border-radius:4px;background:none;color:var(--t2);font:500 13px/16px var(--sans)}
.g-toc button span{width:20px;height:20px;border-radius:4px;background:var(--s2);border:1px solid var(--b2);font:600 11px/18px var(--sans);text-align:center;flex-shrink:0}
.g-toc button:hover{color:var(--t1);background:var(--s2)}.g-toc button.on{color:var(--acc);background:var(--adim);font-weight:600}.g-toc button.on span{border-color:var(--acc);color:var(--acc)}
.g-toc button.must span,.g-sec.must h2 span{border:1px solid var(--mixed);color:var(--mixed);background:var(--mixedd)}
.g-toc button.must{color:var(--t1)}.g-sec.must{box-shadow:inset 3px 0 0 var(--mixed)}
.g-must{margin-left:auto;display:inline-flex;align-items:center;gap:4px;height:24px;font:500 11px/16px var(--sans);font-style:normal;color:var(--mixed);background:var(--mixedd);padding:0 8px;border-radius:999px}
.g-gold{display:inline-block;min-width:20px;text-align:center;border:1px solid var(--mixed);color:var(--mixed);border-radius:4px;font:600 11px/18px var(--sans)}
.g-body{min-width:0;display:flex;flex-direction:column;gap:14px}
.g-hero{padding:24px;border-radius:8px;border:1px solid var(--b1);background:var(--s1);box-shadow:inset 3px 0 0 var(--acc)}
.g-hero-k{font:600 10px/16px var(--sans);letter-spacing:.6px;text-transform:uppercase;color:var(--acc)}
.g-hero h1{margin:4px 0;font:600 20px/28px var(--sans);letter-spacing:-.01em;color:var(--t1)}.g-hero p{margin:0;color:var(--t2);font-size:13px;line-height:20px}
.g-sec{background:var(--s1);border:1px solid var(--b1);border-radius:8px;padding:20px 24px;scroll-margin-top:12px;font-size:13px;line-height:22px;color:var(--t1)}
.g-sec h2{display:flex;align-items:center;gap:10px;margin:0 0 12px;font:600 18px/24px var(--sans);letter-spacing:-.01em}
.g-sec h2 span{width:24px;height:24px;border-radius:6px;background:var(--adim);border:1px solid var(--accb);color:var(--acc);font:600 12px/22px var(--sans);text-align:center}
.g-sec h3{margin:16px 0 4px;font:600 14px/20px var(--sans);color:var(--acc)}
.g-sec p{margin:0 0 8px}.g-sec ul,.g-sec ol{margin:0 0 8px;padding-left:20px}.g-sec li{margin-bottom:5px}
.g-sec code{font:12px var(--mono);background:var(--s2);border:1px solid var(--b2);border-radius:4px;padding:0 5px}
.g-sec .dirtag{margin:0 3px;vertical-align:middle}
.g-steps{counter-reset:s;list-style:none;padding-left:0!important}.g-steps li{counter-increment:s;position:relative;padding-left:36px;margin-bottom:9px}
.g-steps li:before{content:counter(s);position:absolute;left:0;top:-1px;width:24px;height:24px;border-radius:50%;background:var(--ds-action-bg);color:var(--on-acc);font:600 12px/24px var(--sans);text-align:center}
.g-defs{display:flex;flex-direction:column;gap:8px;margin:6px 0 10px}.g-defs>div{display:grid;grid-template-columns:150px minmax(0,1fr);gap:12px;align-items:center}
.g-table{width:100%;border-collapse:collapse;margin:6px 0 10px;font-size:13px}.g-table td,.g-table th{padding:8px 10px;border-bottom:1px solid var(--b1);vertical-align:top;text-align:left}
.g-table td:first-child{width:190px;white-space:nowrap}.g-table th{position:static;height:40px;font:700 12px/16px var(--sans);text-transform:uppercase;letter-spacing:.4px;color:var(--t2);background:var(--s2)}
.g-matrix td:first-child,.g-matrix td:nth-child(2){width:130px}
.g-sub{display:block;font-size:11px;font-weight:400;color:var(--t2);margin-top:2px}
.g-weights td,.g-weights th{text-align:center}.g-weights td:first-child,.g-weights th:first-child,.g-weights td:last-child,.g-weights th:last-child{text-align:left}
.g-weights td:first-child{width:110px}.g-weights td.hi{color:var(--acc);font-weight:600;background:var(--adim)}
.g-note{border:1px solid var(--b2);border-left:3px solid var(--acc);border-radius:8px;padding:10px 14px;margin:10px 0;background:var(--s2)}
.g-note-t{display:flex;align-items:center;gap:6px;font-weight:600;margin-bottom:2px;color:var(--t1)}.g-note.warn{border-left-color:var(--mixed)}.g-note.rule{border-left-color:var(--long)}
.g-quad{display:grid;grid-template-columns:auto minmax(0,1fr);grid-template-rows:auto auto;gap:6px 8px;margin:12px 0}
.g-quad-y{writing-mode:vertical-rl;transform:rotate(180deg);font-size:11px;color:var(--t2);text-align:center}
.g-quad-grid{display:grid;grid-template-columns:1fr 1fr;gap:6px}.g-quad-x{grid-column:2;text-align:center;font-size:11px;color:var(--t2)}
.g-q{border-radius:8px;padding:10px 12px;border:1px solid var(--b2);display:flex;flex-direction:column;gap:3px;font-size:12px;line-height:1.5}
.g-q b{font:600 10px/16px var(--sans);text-transform:uppercase;letter-spacing:.6px}.g-q span{color:var(--t2)}
.q-good{background:var(--longd);border-color:color-mix(in srgb,var(--long) 40%,transparent)}.q-good b{color:var(--long)}
.q-sb{background:var(--mixedd);border-color:color-mix(in srgb,var(--mixed) 35%,transparent)}.q-sb b{color:var(--mixed)}
.q-bad{background:var(--shortd);border-color:color-mix(in srgb,var(--short) 35%,transparent)}.q-bad b{color:var(--short)}
.q-wb{background:var(--retd);border-color:color-mix(in srgb,var(--ret) 35%,transparent)}.q-wb b{color:var(--ret)}
.g-faq dt{font-weight:600;margin-top:12px}.g-faq dd{margin:2px 0 0;color:var(--t2)}
.g-disc p{color:var(--t2);font-size:12px}
@media (max-width:900px){.guide{grid-template-columns:1fr}.g-toc{position:static;flex-direction:row;flex-wrap:wrap}.g-toc-t{width:100%}
  .g-defs>div{grid-template-columns:1fr;gap:4px}.g-table td:first-child{white-space:normal;width:auto}.g-sec{padding:16px}}
`;

addCss("guide", GUIDE_CSS);                         // Docs is loaded on demand and brings its own styles
