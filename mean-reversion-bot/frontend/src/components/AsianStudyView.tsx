import { BarChart, Bar, XAxis, YAxis, Tooltip, ResponsiveContainer, CartesianGrid, LineChart, Line, Legend } from 'recharts'

const COLORS = { A: '#22d3ee', B: '#f472b6', C: '#a3e635', D: '#94a3b8', up: '#22c55e', down: '#ef4444', hi: '#38bdf8', lo: '#38bdf8', breakout: '#fbbf24' }

function fmt(n: any, d = 2): string {
  const v = Number(n)
  return Number.isFinite(v) ? v.toFixed(d) : 'N/A'
}

/** PnL growth / equity curve from one or more series. Each series: {name, color, points:[{x,y}]} */
export function PnLGrowthChart({ series, yLabel = 'Cumulative R', height = 260 }: { series: { name: string; color: string; points: { x: number | string; y: number }[] }[]; yLabel?: string; height?: number }) {
  if (!series.length || !series.some(s => s.points.length)) return null
  return (
    <div className="h-64 min-w-0" role="img" aria-label="PnL growth chart">
      <ResponsiveContainer width="100%" height={height}>
        <LineChart>
          <CartesianGrid stroke="#334155" />
          <XAxis dataKey="x" allowDuplicatedCategory={false} tick={{ fontSize: 11 }} />
          <YAxis tick={{ fontSize: 11 }} label={{ value: yLabel, angle: -90, position: 'insideLeft', fill: '#94a3b8', fontSize: 11 }} />
          <Tooltip isAnimationActive={false} />
          <Legend />
          {series.map(s => <Line key={s.name} data={s.points} dataKey="y" name={s.name} stroke={s.color} dot={false} strokeWidth={1.5} isAnimationActive={false} />)}
        </LineChart>
      </ResponsiveContainer>
    </div>
  )
}

/** Interactive SVG candle chart with Asian range shading + boundary lines + breakout marker. */
function DayCandles({ day }: { day: any }) {
  const ev = day.event
  const ohlc: any[] = (day.ohlc || []).filter((c: any) => {
    const m = Number(c.bt.slice(11, 13)) * 60 + Number(c.bt.slice(14, 16))
    return m >= 0 && m <= 17.5 * 60
  })
  if (!ohlc.length || !ev) return null
  const w = ohlc.length, pad = 30
  const lo = Math.min(...ohlc.map((c: any) => c.low), ev.asian_low), hi = Math.max(...ohlc.map((c: any) => c.high), ev.asian_high)
  const X = (i: number) => pad + i
  const Y = (p: number) => 10 + (hi - p) / (hi - lo || 1) * (240 - 20)
  const y = (p: number) => Y(p).toFixed(1)
  const asianEnd = 8 * 60 // Berlin minutes (label window used by the engine)
  const breakoutIdx = ohlc.findIndex((c: any) => c.bt.slice(0, 19) === ev.breakout_ts_berlin?.slice(0, 19))
  const retestIdx = ev.retest_ts ? ohlc.findIndex((c: any) => c.bt.slice(0, 19) === String(ev.retest_ts).slice(0, 19)) : -1
  const onRetest = retestIdx >= 0 ? X(retestIdx) : null
  const outcomeColor = COLORS[ev.outcome?.[0] as keyof typeof COLORS] ?? COLORS.D
  return (
    <div className="overflow-x-auto">
      <svg viewBox={`0 0 ${w + 2 * pad} 250`} width="100%" style={{ minWidth: 700, background: '#0f172a', borderRadius: 8 }} role="img" aria-label={`Candle chart ${day.date} with Asian range, breakout and outcome markers`}>
        <rect x={X(0)} y={Y(ev.asian_high)} width={X(Math.min(asianEnd, ohlc.length - 1)) - X(0)} height={Y(ev.asian_low) - Y(ev.asian_high)} fill="#1e293b" />
        <line x1={X(0)} x2={X(ohlc.length - 1)} y1={y(ev.asian_high)} y2={y(ev.asian_high)} stroke={COLORS.hi} strokeDasharray="3 3" strokeWidth={0.7}><title>Asian high {fmt(ev.asian_high, 2)}</title></line>
        <line x1={X(0)} x2={X(ohlc.length - 1)} y1={y(ev.asian_low)} y2={y(ev.asian_low)} stroke={COLORS.lo} strokeDasharray="3 3" strokeWidth={0.7}><title>Asian low {fmt(ev.asian_low, 2)}</title></line>
        {breakoutIdx >= 0 && <>
          <line x1={X(breakoutIdx)} x2={X(breakoutIdx)} y1={0} y2={250} stroke={COLORS.breakout} strokeOpacity={0.5} strokeWidth={1} />
          <text x={X(breakoutIdx) + 3} y={14} fill={COLORS.breakout} fontSize={9}>{ev.outcome} {ev.breakout_direction > 0 ? '▲' : '▼'}</text>
        <title /> </>}
        {onRetest !== null && <>
          <line x1={onRetest} x2={onRetest} y1={0} y2={250} stroke={outcomeColor} strokeOpacity={0.7} strokeDasharray="2 2" strokeWidth={0.9}>
            <title>{ev.outcome.startsWith('B_') ? 'Failed breakout: close back inside range' : 'Retest: boundary touched within tolerance'} · {String(ev.retest_ts).slice(5, 16)}</title>
          </line>
          <text x={onRetest + 3} y={26} fill={outcomeColor} fontSize={8}>{ev.outcome.startsWith('B_') ? 'failure' : 'retest'}</text>
        </>}
        {ohlc.map((c: any, i: number) => {
          const up = c.close >= c.open
          const bx = X(i)
          const bodyTop = Y(Math.max(c.open, c.close)), bodyBot = Y(Math.min(c.open, c.close))
          const title = `${c.bt.slice(5, 16)} O${fmt(c.open, 2)} H${fmt(c.high, 2)} L${fmt(c.low, 2)} C${fmt(c.close, 2)} vol ${c.tick_volume ?? 'N/A'}`
          return <g key={i}><title>{title}</title>
            <line x1={bx} x2={bx} y1={y(c.high)} y2={y(c.low)} stroke={up ? COLORS.up : COLORS.down} strokeWidth={0.4} />
            <rect x={bx - 0.5} y={bodyTop} width={1.5} height={Math.max(0.6, bodyBot - bodyTop)} fill={up ? COLORS.up : COLORS.down} />
          </g>
        })}
        <text x={X(5)} y={246} fill="#64748b" fontSize={9}>{day.date} · blue band = Asian range 00:00–08:00 Berlin · gold line = breakout</text>
      </svg>
    </div>
  )
}

function MetricGrid({ items }: { items: [string, any][] }) {
  return <div className="grid grid-cols-2 md:grid-cols-4 gap-3">{items.map(([k, v]) => <div key={k} className="bg-slate-900 rounded p-3"><div className="text-sm text-slate-400">{k}</div><strong>{typeof v === 'number' ? fmt(v) : (v ?? 'N/A')}</strong></div>)}</div>
}

function SimTable({ sim, which }: { sim: any; which: string }) {
  const rows = ['development', 'validation', 'out_of_sample', 'x1.0', 'x1.5', 'x2.0'].map(s => { const m = sim[`${which}_${s}`]; return m && m.trades ? m : null }).filter(Boolean)
  if (!rows.length) return null
  return <table className="w-full text-sm"><thead className="text-slate-400"><tr><th className="text-left">Sample</th><th>Trades</th><th>Expectancy R</th><th>Profit factor</th><th>Win rate</th><th>Max DD</th><th>Costs (pts)</th></tr></thead>
    <tbody>{rows.map(m => <tr key={m.sample || m.strategy} className="border-t border-slate-700"><td>{(m.sample || '')}</td><td className="text-center">{m.trades}</td><td className="text-center">{fmt(m.expectancy_R, 3)}</td><td className="text-center">{fmt(m.profit_factor, 3)}</td><td className="text-center">{fmt(m.win_rate * 100, 1)}%</td><td className="text-center">{fmt(m.max_drawdown_R)}</td><td className="text-center">{fmt(m.total_cost_pts, 1)}</td></tr>)}</tbody></table>
}

export default function AsianStudyView({ study, symbol }: { study: any; symbol: string }) {
  const evStats = study?.evidence || {}
  const overall = evStats.overall || {}
  const cond = evStats.conditionals || []
  const sim = study?.simulation || {}
  const costs = sim.cost_assumptions || {}
  const eqA: number[] = study?.equity_curves?.A_retest || []
  const eqB: number[] = study?.equity_curves?.B_reversal || []
  const dist = ['A_retest_continuation', 'B_reversal', 'C_no_retest_continuation', 'D_inconclusive'].map(o => ({ outcome: o.replace('_', ' ').split(' ')[0], pct: overall[o]?.pct ?? 0, label: `${o.replace(/_/g, ' ')} ${fmt(overall[o]?.pct, 1)}% (n=${overall[o]?.events ?? 0})` }))
  const condFeatures = [...new Set(cond.map((c: any) => c.feature))]
  const refine = study?.entry_refinement || {}
  const devVars = refine.dev_variants || {}
  const sampleDays = study?.sample_days || {}
  return (
    <div className="space-y-4 mt-4 border-t border-slate-700 pt-4">
      {costs.cost_unverified !== false && <p className="text-amber-200 text-sm">⚠ Cost model <strong>unverified</strong>: commission unknown, spread is a live snapshot ({fmt(costs.spread_price_pts)} index points), not historical. This research cannot qualify for execution.</p>}
      <MetricGrid items={[['Breakout events', overall.A_retest_continuation?.events ?? evStats.overall?.sample], ['Continuation (A)', `${fmt(overall.A_retest_continuation?.pct, 1)}%`], ['Reversal (B)', `${fmt(overall.B_reversal?.pct, 1)}%`], ['No-retest (C)', `${fmt(overall.C_no_retest_continuation?.pct, 1)}%`], ['Inconclusive (D)', `${fmt(overall.D_inconclusive?.pct, 1)}%`], ['Events total', (study.events || []).length], ['Spread used (pts)', fmt(costs.spread_price_pts)], ['Commission', costs.commission ?? 'unknown']]} />
      <h3 className="font-semibold">Outcome distribution</h3>
      <div className="h-48"><ResponsiveContainer width="100%" height="100%"><BarChart data={dist}><CartesianGrid stroke="#334155" /><XAxis dataKey="label" tick={{ fontSize: 10 }} /><YAxis unit="%" /><Tooltip isAnimationActive={false} /><Bar dataKey="pct" unit="%" /></BarChart></ResponsiveContainer></div>
      <h3 className="font-semibold">Simulated PnL growth (net of spread + slippage; commission unknown → not included)</h3>
      <PnLGrowthChart series={[
        { name: 'B reversal (net R, all samples)', color: COLORS.B, points: eqB.map((v, i) => ({ x: i + 1, y: v })) },
        { name: 'A retest-continuation (net R)', color: COLORS.A, points: eqA.map((v, i) => ({ x: i + 1, y: v })) },
      ]} />
      <h3 className="font-semibold">Strategy B · failed-breakout reversal</h3>
      <SimTable sim={sim} which="B_reversal" />
      <h3 className="font-semibold">Strategy A · retest-continuation</h3>
      <SimTable sim={sim} which="A_retest" />
      <h3 className="font-semibold">Conditional probabilities (full sample; CIs are wide — ~53 events only)</h3>
      <div className="overflow-auto"><table className="w-full text-sm"><thead className="text-slate-400"><tr><th className="text-left">Feature</th><th className="text-left">Group</th><th>n</th><th>Continuation %</th><th>95% CI</th><th>Reversal %</th><th>95% CI</th></tr></thead>
        <tbody>{cond.map((c: any, i: number) => <tr key={i} className="border-t border-slate-700"><td>{c.feature}</td><td>{c.group}</td><td className="text-center">{c.n}</td><td className="text-center">{fmt(c.continuation_pct, 1)}</td><td className="text-center text-slate-400">[{fmt(c.continuation_ci?.[0], 1)}, {fmt(c.continuation_ci?.[1], 1)}]</td><td className="text-center">{fmt(c.reversal_pct, 1)}</td><td className="text-center text-slate-400">[{fmt(c.reversal_ci?.[0], 1)}, {fmt(c.reversal_ci?.[1], 1)}]</td></tr>)}</tbody></table></div>
      <details>
        <summary className="font-semibold cursor-pointer">Time-to-resolution and excursion (MFE/MAE) by outcome</summary>
        <table className="w-full text-sm mt-2"><thead className="text-slate-400"><tr><th className="text-left">Outcome</th><th>n</th><th>Median retest (min)</th><th>Median resolution (min)</th><th>Median MFE (ATR)</th><th>Median MAE (ATR)</th></tr></thead><tbody>
          {Object.entries(study?.evidence?.timing_and_excursion || {}).map(([out, t]: any) => <tr key={out} className="border-t border-slate-700"><td>{out.replace(/_/g, ' ')}</td><td className="text-center">{t.n}</td><td className="text-center">{fmt(t.median_retest_min, 1)}</td><td className="text-center">{fmt(t.median_resolution_min, 1)}</td><td className="text-center">{fmt(t.median_mfe_atr)}</td><td className="text-center">{fmt(t.median_mae_atr)}</td></tr>)}
        </tbody></table>
      </details>
      <details>
        <summary className="font-semibold cursor-pointer">All tested configurations · sensitivity grid (dev-only, never used for selection)</summary>
        <table className="w-full text-sm mt-2"><thead className="text-slate-400"><tr><th className="text-left">Buffer × retest tolerance</th><th>Events</th><th>Continuation %</th><th>Reversal %</th><th>No-retest %</th><th>Inconclusive %</th></tr></thead><tbody>
          {Object.entries(evStats.sensitivity || {}).map(([name, s]: any) => <tr key={name} className="border-t border-slate-700"><td>{name.replace('buf', 'buffer ').replace('_tol', ' × tolerance ')}</td><td className="text-center">{s.events}</td><td className="text-center">{fmt(s.continuation_retest?.pct, 1)}</td><td className="text-center">{fmt(s.reversal?.pct, 1)}</td><td className="text-center">{fmt(s.no_retest?.pct, 1)}</td><td className="text-center">{fmt(s.inconclusive?.pct, 1)}</td></tr>)}
        </tbody></table>
        <p className="text-xs text-slate-400 mt-1">Grid: breakout buffer 0/2/5 ticks × retest tolerance 0.1/0.25/0.5 × M5-ATR. Development sample only — used to report sensitivity, never to pick parameters.</p>
      </details>
      <details open>
        <summary className="font-semibold cursor-pointer">Entry-rule refinement (dev-only tuning → single validation pass → OOS)</summary>
        {refine.chosen ? <p className="text-sm mt-2">Chosen: <strong>{refine.chosen.name}</strong> · validation expectancy {fmt(refine.validation?.expectancy_R, 3)}R · OOS expectancy {fmt(refine.out_of_sample?.expectancy_R, 3)}R ({refine.out_of_sample?.trades} trades). Baseline rules were NOT beaten, no tuning applied.</p> : <p>No variant selected.</p>}
        <table className="w-full text-sm mt-2"><thead className="text-slate-400"><tr><th className="text-left">Dev variant</th><th>Trades</th><th>Expectancy R</th><th>Profit factor</th><th>Win rate</th></tr></thead><tbody>
          {Object.entries(devVars).map(([name, m]: any) => <tr key={name} className="border-t border-slate-700"><td>{name}</td><td className="text-center">{m.trades ?? 0}</td><td className="text-center">{fmt(m.expectancy_R, 3)}</td><td className="text-center">{fmt(m.profit_factor, 3)}</td><td className="text-center">{fmt(m.win_rate * 100, 1)}%</td></tr>)}
        </tbody></table>
      </details>
      <details>
        <summary className="font-semibold cursor-pointer">Sample-day charts · Asian range, breakout and outcome ({Object.keys(sampleDays).length} representative days)</summary>
        <p className="text-sm text-slate-400 mt-1">Hover any candle for OHLC and volume. Dashed blue = Asian range boundaries; gold = candle that closed outside the range (M1 close confirmation); dashed coloured line = retest / failed-breakout close (coloured by outcome: cyan A continuation, pink B reversal).</p>
        {Object.entries(sampleDays).map(([outcome, day]: any) => <div key={outcome} className="mt-3"><p className="text-sm text-cyan-300">{outcome.replace(/_/g, ' ')} · {day.date} · dir {day.event?.breakout_direction > 0 ? 'long' : 'short'} · width {fmt(day.event?.range_width_atr, 2)}×ATR</p><DayCandles day={day} /></div>)}
      </details>
      <details>
        <summary className="font-semibold cursor-pointer">Session calibration & data notes</summary>
        <ul className="list-disc pl-5 text-sm text-slate-300">
          <li>Server-time offset used: {fmt(study.calibration?.estimated_server_offset_hours_vs_utc, 1)} h vs UTC</li>
          <li>Skipped days: {(study.skipped_days || []).length} {(study.skipped_days || []).map((s: any) => `${s.date} (${s.reason})`).join('; ')}</li>
          <li>Tick value currency {sim.tick_meta?.tick_value_currency ?? 'N/A'} vs account currency: conversion <strong>unverified</strong></li>
        </ul>
      </details>
      <details>
        <summary className="font-semibold cursor-pointer">All {condFeatures.length} feature groups raw · stats JSON</summary>
        <pre className="overflow-auto max-h-80 text-xs">{JSON.stringify({ overall: evStats.overall, development: evStats.development, validation: evStats.validation, out_of_sample: evStats.out_of_sample, sensitivity: evStats.sensitivity }, null, 2)}</pre>
      </details>
    </div>
  )
}
