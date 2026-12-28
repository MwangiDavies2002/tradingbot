/**
 * components/lab/LabBuilder.tsx
 * ─────────────────────────────────────────────────────────────────────────────
 * General research-lab builder — the dataset-driven half of the Experiments
 * Lab. Talks only to /api/research-lab/* and is fully metadata-driven:
 *   • pick ANY uploaded dataset (all timeframes, explicit warnings),
 *   • pick a lab strategy family + load/save reusable templates,
 *   • edit the family's parameter schema (progressive disclosure),
 *   • for `custom_condition`: compose indicators & a condition tree,
 *   • validate → run → inspect results/verdict/report,
 *   • compare multiple historical runs side by side.
 * Research only — this component can never place an order.
 * ─────────────────────────────────────────────────────────────────────────────
 */
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Beaker, Play, RefreshCw, FileText, Copy, Download, XCircle, CheckCircle2, Loader2, Info, Trash2, Save, FlaskConical, AlertTriangle, ChevronDown } from 'lucide-react'
import {
  Bar, BarChart, CartesianGrid, Cell, ErrorBar, Legend, Line, LineChart,
  ResponsiveContainer, Tooltip, XAxis, YAxis,
} from 'recharts'
import { api } from '../../api/client'
import MiniMarkdown from '../MiniMarkdown'

/* ── API payload types (loose — backend is the source of truth) ─────────────── */

interface DatasetDesc {
  dataset_id: string
  name: string
  symbol: string
  timeframe: number
  timeframe_label: string
  row_count: number
  first_ts: string
  last_ts: string
  provider: string
  feed_symbol?: string
  price_type: string
  currency: string | null
  has_volume?: boolean
  span_days?: number | null
  warnings: string[]
  instrument_spec?: any
}
interface FamilyInfo { key: string; engine: string; label: string; description: string }
interface SchemaParam {
  name: string; group: string; type: string; label?: string
  default?: any; options?: { value: string; label: string }[]
  min?: number; max?: number; help?: string
}
interface FamilySchema {
  key: string; engine: string; label: string; description: string
  params_schema: SchemaParam[]; default_config: any
  requires_volume: boolean; timeframe_class: string | null; max_timeframe_sec: number | null
}
interface IndicatorDoc { name: string; params: Record<string, { type: string; default?: number; min?: number }>; doc: string; inputs?: any }
interface RunInfo {
  run_id: string; status: string; stage?: string | null
  family?: string; family_label?: string; symbol?: string
  dataset_name?: string; dataset_id?: string
  created_at?: string; duration_s?: number | null
  deterministic?: boolean | null
  comparison_table?: any[]; answers?: any; verdict?: any
  config?: any; config_fingerprint?: string
  error?: string; integrity_ok?: boolean
}
interface TemplateInfo { id: string; name: string; description: string; config: any; seed?: boolean }
interface Validation { ready: boolean; errors: string[]; warnings: string[]; blockers: string[]; summary: string[] }

const clone = (o: any) => JSON.parse(JSON.stringify(o))

// families the portfolio_multi combiner accepts as members (must mirror
// portfolio.ALL_MEMBER_FAMILIES in the backend)
const PORTFOLIO_MEMBER_FAMILIES = ['drive_reversal', 'custom_condition', 'mean_reversion',
  'level_limit_gold', 'gold_liquidity_trading_v3']
const R = (x: any, digits = 2): string =>
  x === null || x === undefined || !isFinite(Number(x)) ? '—' : Number(x).toFixed(digits)

const chipCls = 'inline-flex items-center px-2 py-0.5 rounded-full text-[11px] border'

function VerdictChip({ verdict }: { verdict?: { outcome?: string } | null }) {
  const outcome = verdict?.outcome ?? 'unknown'
  const map: Record<string, { cls: string; icon: React.ReactNode; label: string }> = {
    promising: { cls: 'text-emerald-300 bg-emerald-900/30 border-emerald-700', icon: <CheckCircle2 className="w-3.5 h-3.5" />, label: 'Promising' },
    interesting_statistical_signal: { cls: 'text-amber-300 bg-amber-900/30 border-amber-700', icon: <Info className="w-3.5 h-3.5" />, label: 'Interesting statistical signal' },
    no_meaningful_evidence: { cls: 'text-red-300 bg-red-900/30 border-red-700', icon: <XCircle className="w-3.5 h-3.5" />, label: 'No meaningful evidence' },
    insufficient_evidence: { cls: 'text-slate-300 bg-slate-800/60 border-slate-600', icon: <Info className="w-3.5 h-3.5" />, label: 'Insufficient evidence' },
    no_robust_improvement: { cls: 'text-slate-300 bg-slate-800/60 border-slate-600', icon: <Info className="w-3.5 h-3.5" />, label: 'No robust improvement' },
  }
  const st = map[outcome] ?? map.insufficient_evidence
  return <span className={`${chipCls} ${st.cls}`}>{st.icon} {st.label}</span>
}

/** Compact recursive renderer for nested result payloads. */
export function PrettyValue({ v, depth = 0 }: { v: any; depth?: number }) {
  if (v === null || v === undefined) return <span className="text-slate-500">—</span>
  if (typeof v === 'number') {
    if (!isFinite(v)) return <span className="text-slate-500">—</span>
    if (v !== 0 && Math.abs(v) < 0.001) return <span className="text-cyan-200">{v.toExponential(2)}</span>
    if (Math.abs(v) >= 100000) return <span className="text-cyan-200">{Math.round(v).toLocaleString()}</span>
    return <span className="text-cyan-200">{parseFloat(v.toFixed(4)).toString()}</span>
  }
  if (typeof v === 'boolean') return <span className="text-slate-300">{v ? 'yes' : 'no'}</span>
  if (typeof v === 'string') return <span className="text-slate-300">{v}</span>
  if (Array.isArray(v)) {
    if (v.length === 0) return <span className="text-slate-500">none</span>
    if (v.length <= 6 && v.every((x: any) => x === null || typeof x !== 'object'))
      return <span className="text-slate-300">{v.map((x: any) => (x === null ? '—' : String(x))).join(', ')}</span>
    return <span className="text-slate-500">[{v.length} items]</span>
  }
  if (depth >= 2) return <span className="text-slate-500">…</span>
  return (
    <div className="pl-3 border-l border-slate-700/70 space-y-0.5">
      {Object.entries(v as Record<string, any>).map(([k2, v2]) => (
        <div key={k2} className="text-xs flex gap-2 flex-wrap">
          <span className="text-slate-500 font-mono text-[11px] min-w-[10rem] max-w-[14rem]">{k2.replace(/_/g, ' ')}</span>
          <span className="flex-1 min-w-[8rem]"><PrettyValue v={v2} depth={depth + 1} /></span>
        </div>
      ))}
    </div>
  )
}

function LiquidityStudyResults({ result, run }: { result: any; run: RunInfo }) {
  const categories = result.categories ?? {}
  const rows = Object.values(categories) as any[]
  const summary = result.summary ?? {}
  const chartData = result.charts ?? {}
  const comparisonChartData = (chartData.comparison_vs_control ?? []).map((row: any) => ({
    ...row,
    error: row.risk_difference != null && row.ci_low != null && row.ci_high != null
      ? [Math.abs(row.risk_difference - row.ci_low), Math.abs(row.ci_high - row.risk_difference)]
      : [0, 0],
  }))
  const dataset = result.dataset ?? {}
  const meta = result.meta ?? {}
  const bestKey = summary.best_observed_category
  const bestCategory = bestKey ? categories[bestKey] : null
  const control = categories.ordinary_control
  const percent = (value: any) => value == null ? '—' : `${(Number(value) * 100).toFixed(1)}%`
  const interval = (value: any) => Array.isArray(value) && value.length === 2
    ? `${percent(value[0])}–${percent(value[1])}` : '—'
  const chartFrame = 'h-64 min-w-0 rounded-lg bg-slate-950/40 p-3'
  const axis = { tick: { fill: '#94a3b8', fontSize: 10 }, axisLine: { stroke: '#475569' }, tickLine: false }
  const tooltipStyle = { background: '#0f172a', border: '1px solid #334155', borderRadius: 8, color: '#e2e8f0' }

  return (
    <div className="space-y-4">
      <section className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        {[
          ['Instrument', dataset.symbol ?? run.symbol ?? 'XAUUSD'],
          ['Dataset coverage', `${dataset.first_ts ?? meta.data?.first_ts ?? '—'} → ${dataset.last_ts ?? meta.data?.last_ts ?? '—'}`],
          ['M1 observations', Number(dataset.unique_bars ?? meta.data?.m1_bars ?? 0).toLocaleString()],
          ['Completed', meta.completed_at ? new Date(meta.completed_at).toLocaleString() : '—'],
        ].map(([label, value]) => (
          <div key={label} className="rounded-lg border border-slate-700 bg-slate-900/70 p-3">
            <div className="text-[10px] uppercase tracking-wider text-slate-500">{label}</div>
            <div className="mt-1 break-words text-xs text-slate-200">{value}</div>
          </div>
        ))}
      </section>
      <section className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        {[
          ['Qualifying breakouts', Number(summary.qualifying_breakouts ?? 0).toLocaleString()],
          ['Observed reversals', Number(summary.reversals ?? 0).toLocaleString()],
          ['Event reversal frequency', percent(summary.reversal_hit_rate)],
          ['Wilson 95% CI', interval(summary.wilson_95_ci)],
          ['Best significant category', bestCategory?.label ?? '—'],
          ['Best minus control', summary.best_category_difference_vs_control == null
            ? '—' : `${(Number(summary.best_category_difference_vs_control) * 100).toFixed(1)} pp`],
          ['Ordinary-control frequency', percent(control?.reversal_hit_rate)],
          ['Execution status', meta.status ?? run.status],
        ].map(([label, value]) => (
          <div key={label} className="rounded-lg border border-slate-700 bg-slate-900/70 p-3">
            <div className="text-[10px] uppercase tracking-wider text-slate-500">{label}</div>
            <div className="mt-1 text-sm font-semibold text-cyan-200">{value}</div>
          </div>
        ))}
      </section>
      <p className="text-xs text-amber-300/90">
        Event reversal frequency is not a trading win rate; the experiment does not model entries, fills, costs, or returns.
      </p>

      <section className="overflow-x-auto rounded-lg border border-slate-700">
        <table className="w-full min-w-[850px] text-xs">
          <thead className="bg-slate-900 text-left text-slate-400">
            <tr>
              {['Category', 'Qualifying', 'Observed', 'Reversals', 'Hit rate', 'Wilson 95% CI', 'Difference vs control', 'Holm p'].map(x =>
                <th key={x} className="px-3 py-2 font-medium">{x}</th>)}
            </tr>
          </thead>
          <tbody>
            {rows.map(row => (
              <tr key={row.category} className="border-t border-slate-800">
                <td className="px-3 py-2 text-slate-200">{row.label}</td>
                <td className="px-3 py-2 text-slate-300">{Number(row.qualifying_breakouts ?? 0).toLocaleString()}</td>
                <td className="px-3 py-2 text-slate-300">{Number(row.observed_breakouts ?? 0).toLocaleString()}</td>
                <td className="px-3 py-2 text-slate-300">{Number(row.reversals ?? 0).toLocaleString()}</td>
                <td className="px-3 py-2 text-cyan-200">{percent(row.reversal_hit_rate)}</td>
                <td className="px-3 py-2 text-slate-300">{interval(row.wilson_95_ci)}</td>
                <td className="px-3 py-2 text-slate-300">{row.difference_vs_control == null ? '—' : `${(row.difference_vs_control * 100).toFixed(1)} pp`}</td>
                <td className="px-3 py-2 text-slate-300">{row.comparison_p_holm == null ? '—' : Number(row.comparison_p_holm).toFixed(4)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      <section className="grid gap-4 xl:grid-cols-2">
        <div className={chartFrame}>
          <h3 className="mb-2 text-xs font-semibold text-slate-300">Reversal probability by category</h3>
          <ResponsiveContainer width="100%" height="88%">
            <BarChart data={chartData.category_probabilities ?? []} margin={{ bottom: 42, left: 0, right: 12 }}>
              <CartesianGrid stroke="#334155" strokeDasharray="3 3" />
              <XAxis dataKey="label" {...axis} angle={-25} textAnchor="end" interval={0} height={55} />
              <YAxis {...axis} tickFormatter={v => `${(v * 100).toFixed(0)}%`} domain={[0, 'auto']} />
              <Tooltip contentStyle={tooltipStyle} formatter={(v: any) => percent(v)} />
              <Bar dataKey="hit_rate" name="Event reversal frequency" fill="#22d3ee">
                {(chartData.category_probabilities ?? []).map((entry: any) =>
                  <Cell key={entry.category} fill={entry.is_control ? '#fbbf24' : '#22d3ee'} />)}
              </Bar>
            </BarChart>
          </ResponsiveContainer>
        </div>
        <div className={chartFrame}>
          <h3 className="mb-2 text-xs font-semibold text-slate-300">Wilson confidence interval by category</h3>
          <ResponsiveContainer width="100%" height="88%">
            <LineChart data={chartData.category_probabilities ?? []} margin={{ bottom: 42, left: 0, right: 12 }}>
              <CartesianGrid stroke="#334155" strokeDasharray="3 3" />
              <XAxis dataKey="label" {...axis} angle={-25} textAnchor="end" interval={0} height={55} />
              <YAxis {...axis} tickFormatter={v => `${(v * 100).toFixed(0)}%`} domain={[0, 'auto']} />
              <Tooltip contentStyle={tooltipStyle} formatter={(v: any) => percent(v)} />
              <Legend />
              <Line dataKey="ci_low" name="95% CI lower" stroke="#f472b6" dot={false} />
              <Line dataKey="hit_rate" name="Observed frequency" stroke="#22d3ee" />
              <Line dataKey="ci_high" name="95% CI upper" stroke="#f472b6" dot={false} />
            </LineChart>
          </ResponsiveContainer>
        </div>
        <div className={chartFrame}>
          <h3 className="mb-2 text-xs font-semibold text-slate-300">Important levels versus ordinary control</h3>
          <ResponsiveContainer width="100%" height="88%">
            <BarChart data={comparisonChartData} margin={{ bottom: 42, left: 0, right: 12 }}>
              <CartesianGrid stroke="#334155" strokeDasharray="3 3" />
              <XAxis dataKey="label" {...axis} angle={-25} textAnchor="end" interval={0} height={55} />
              <YAxis {...axis} tickFormatter={v => `${(v * 100).toFixed(0)} pp`} />
              <Tooltip contentStyle={tooltipStyle} formatter={(v: any) => `${(Number(v) * 100).toFixed(2)} pp`} />
              <Bar dataKey="risk_difference" name="Absolute difference vs control" fill="#a3e635">
                <ErrorBar dataKey="error" direction="y" stroke="#e2e8f0" />
              </Bar>
            </BarChart>
          </ResponsiveContainer>
        </div>
        <div className={chartFrame}>
          <h3 className="mb-2 text-xs font-semibold text-slate-300">Reversal probability by time horizon</h3>
          <ResponsiveContainer width="100%" height="88%">
            <LineChart data={chartData.horizon_probabilities ?? []}>
              <CartesianGrid stroke="#334155" strokeDasharray="3 3" />
              <XAxis dataKey="horizon_hours" {...axis} tickFormatter={v => `${v}h`} />
              <YAxis {...axis} tickFormatter={v => `${(v * 100).toFixed(0)}%`} />
              <Tooltip contentStyle={tooltipStyle} labelFormatter={v => `${v} hours`} formatter={(v: any) => percent(v)} />
              <Legend />
              {Object.keys(categories).map((key, index) =>
                <Line key={key} dataKey={key} name={categories[key].label}
                  stroke={['#22d3ee', '#f472b6', '#a3e635', '#c084fc', '#fb923c', '#fbbf24'][index]}
                  dot={false} />)}
            </LineChart>
          </ResponsiveContainer>
        </div>
        <div className={chartFrame}>
          <h3 className="mb-2 text-xs font-semibold text-slate-300">Upside versus downside breakout</h3>
          <ResponsiveContainer width="100%" height="88%">
            <BarChart data={chartData.direction_comparison ?? []} margin={{ bottom: 42, left: 0, right: 12 }}>
              <CartesianGrid stroke="#334155" strokeDasharray="3 3" />
              <XAxis dataKey="label" {...axis} angle={-25} textAnchor="end" interval={0} height={55} />
              <YAxis {...axis} tickFormatter={v => `${(v * 100).toFixed(0)}%`} />
              <Tooltip contentStyle={tooltipStyle} formatter={(v: any) => percent(v)} />
              <Legend />
              <Bar dataKey="upside" name="Upside breakout" fill="#22c55e" />
              <Bar dataKey="downside" name="Downside breakout" fill="#ef4444" />
            </BarChart>
          </ResponsiveContainer>
        </div>
        <div className={chartFrame}>
          <h3 className="mb-2 text-xs font-semibold text-slate-300">Development versus out-of-sample</h3>
          <ResponsiveContainer width="100%" height="88%">
            <BarChart data={chartData.development_vs_oos ?? []} margin={{ bottom: 42, left: 0, right: 12 }}>
              <CartesianGrid stroke="#334155" strokeDasharray="3 3" />
              <XAxis dataKey="label" {...axis} angle={-25} textAnchor="end" interval={0} height={55} />
              <YAxis {...axis} tickFormatter={v => `${(v * 100).toFixed(0)}%`} />
              <Tooltip contentStyle={tooltipStyle} formatter={(v: any) => percent(v)} />
              <Legend />
              <Bar dataKey="development" name="Development" fill="#38bdf8" />
              <Bar dataKey="out_of_sample" name="Out-of-sample" fill="#f97316" />
            </BarChart>
          </ResponsiveContainer>
        </div>
      </section>

      {[
        ['Complete category-level metrics and time horizons', categories],
        ['Methodology and configuration', { definitions: result.definitions, config: result.config }],
        ['Dataset provenance', { dataset, coverage: meta.data }],
        ['Statistical analysis', { statistics: result.statistics, comparisons: result.comparisons_vs_control }],
        ['Market regime and predictive-variable analysis', result.market_regimes],
        ['Sensitivity analysis', result.sensitivity],
        ['Out-of-sample validation', result.out_of_sample],
        ['Limitations and conclusions', { limitations: result.limitations, verdict: result.verdict, summary }],
      ].map(([title, value]: any) => (
        <details key={title} className="rounded-lg border border-slate-700 px-3 py-2">
          <summary className="cursor-pointer select-none text-xs font-semibold uppercase tracking-wider text-slate-400">{title}</summary>
          <div className="pt-3"><PrettyValue v={value} /></div>
        </details>
      ))}
    </div>
  )
}

function GoldLiquidityTradingV3Results({ result, run }: { result: any; run: RunInfo }) {
  const [dollarMode, setDollarMode] = useState('trend_pullback')
  const [dollarTarget, setDollarTarget] = useState(1000)
  const [dollarRisk, setDollarRisk] = useState(50)
  const [dollarCostKey, setDollarCostKey] = useState('recorded_median_spread_assumed_1pip_slippage')
  const [startingCapital, setStartingCapital] = useState(1000)
  const [dollarScope, setDollarScope] = useState('prior_month_week_day_combined')
  const meta = result.meta ?? {}
  const dataset = result.dataset ?? {}
  const counts = result.counts ?? {}
  const charts = result.charts ?? {}
  const scopeOptions: [string, string][] = [
    ['prior_month_week_day_combined', 'Month + week + day'],
    ['prior_month', 'Previous month only'],
    ['prior_week', 'Previous week only'],
    ['prior_day', 'Previous day only'],
    ['session_asia', 'Asia session only'],
    ['session_london', 'London session only'],
    ['session_new_york', 'New York session only'],
    ['sessions_combined', 'Asia + London + New York'],
    ['prior_month_week_day_sessions_combined', 'Month + week + day + sessions'],
    ['equal_high_low', 'Equal highs/lows only'],
    ['prior_month_week_day_equal_combined', 'Month + week + day + equal highs/lows'],
    ['all_source_categories', 'All source categories (includes controls)'],
  ]
  const scopeRequirements: Record<string, string[]> = {
    prior_month_week_day_combined: ['prior_month', 'prior_week', 'prior_day'],
    prior_month_week_day_equal_combined: [
      'prior_month', 'prior_week', 'prior_day', 'equal_high_low',
    ],
    sessions_combined: ['session_asia', 'session_london', 'session_new_york'],
    prior_month_week_day_sessions_combined: [
      'prior_month', 'prior_week', 'prior_day',
      'session_asia', 'session_london', 'session_new_york',
    ],
  }
  const selectedLevelCategories = new Set(Array.isArray(result.config?.level_categories)
    ? result.config.level_categories
    : [
      'prior_month', 'prior_week', 'prior_day', 'session_asia', 'session_london',
      'session_new_york', 'equal_high_low', 'confirmed_swing', 'ordinary_control',
    ])
  const scopeWasSelected = (scope: string) => {
    const required = scopeRequirements[scope]
    return required
      ? required.every(category => selectedLevelCategories.has(category))
      : selectedLevelCategories.has(scope)
  }
  const availableScopeValues = new Set((result.by_level_type ?? [])
    .filter((row: any) => row.mode === dollarMode && row.target_pips === dollarTarget
      && !row.pyramiding && row.recovery_variant === 'none' && row.recovery_depth === 0)
    .map((row: any) => row.group_value))
  const scopeChoices = scopeOptions.filter(([value]) => value === 'all_source_categories'
    ? (result.overall_scenarios ?? []).some((row: any) =>
      row.mode === dollarMode && row.target_pips === dollarTarget && !row.pyramiding
      && row.recovery_variant === 'none' && row.recovery_depth === 0)
    : scopeWasSelected(value) && availableScopeValues.has(value))
  const activeDollarScope = scopeChoices.some(([value]) => value === dollarScope)
    ? dollarScope
    : scopeChoices.some(([value]) => value === 'prior_month_week_day_combined')
      ? 'prior_month_week_day_combined' : scopeChoices[0]?.[0] ?? 'all_source_categories'
  const scopeGroup = activeDollarScope === 'all_source_categories' ? 'all' : activeDollarScope
  const dollarRows = activeDollarScope === 'all_source_categories'
    ? result.overall_scenarios ?? [] : result.by_level_type ?? []
  const hasDollarPersistence = (result.overall_scenarios ?? [])
    .some((row: any) => row.dollar_performance != null)
  const dollarOverall = dollarRows.find((row: any) =>
    row.mode === dollarMode && row.target_pips === dollarTarget && !row.pyramiding
    && row.recovery_variant === 'none' && row.recovery_depth === 0
    && row.group_value === scopeGroup)
  const costScenarios = dollarOverall?.dollar_performance?.cost_scenarios ?? {}
  const availableCostKeys = Object.keys(costScenarios)
  const activeCostKey = availableCostKeys.includes(dollarCostKey)
    ? dollarCostKey : availableCostKeys.includes('gross') ? 'gross' : ''
  const dollarScenario = activeCostKey ? costScenarios[activeCostKey] : null
  const dollarStats = dollarScenario?.risk_levels?.[String(dollarRisk)]
  const dollarSizing = dollarOverall?.dollar_performance?.contract_sizing
  const pnlLabel = dollarScenario?.gross_only ? 'Gross P&L' : 'Modeled net P&L'
  const dollarRobustness = activeDollarScope === 'prior_month_week_day_combined'
    && result.dollar_robustness?.scenario_id === dollarOverall?.scenario_id
    ? result.dollar_robustness : null
  const dollarCategoryRows = (result.by_level_type ?? []).filter((row: any) =>
    row.mode === dollarMode && row.target_pips === dollarTarget && !row.pyramiding
    && row.recovery_variant === 'none' && row.recovery_depth === 0
    && scopeWasSelected(row.group_value)
    && row.group_value !== 'ordinary_control' && row.group_value !== 'confirmed_swing')
  const selectedCapital = dollarStats?.capital_analysis?.find(
    (row: any) => row.starting_capital_usd === startingCapital,
  )
  const formatUsd = (value: any) => value == null || !Number.isFinite(Number(value))
    ? '—' : `${Number(value) < 0 ? '−' : ''}$${Math.abs(Number(value)).toFixed(2)}`
  const scenarioRows = (result.by_level_type ?? []).filter((row: any) =>
    row.mode === 'switch_3' && row.target_pips === 1000 && !row.pyramiding
    && row.recovery_variant === 'none' && row.recovery_depth === 0
    && scopeWasSelected(row.group_value))
  const categoryOrder = [
    'prior_month', 'prior_week', 'prior_day', 'session_asia', 'session_london',
    'session_new_york', 'sessions_combined', 'prior_month_week_day_sessions_combined',
    'equal_high_low', 'confirmed_swing', 'ordinary_control',
    'prior_month_week_day_combined', 'prior_month_week_day_equal_combined',
  ]
  const categoryRows = scenarioRows.sort((a: any, b: any) =>
    categoryOrder.indexOf(a.group_value) - categoryOrder.indexOf(b.group_value))
  const best = categoryRows.filter((row: any) => row.expectancy_r != null)
    .sort((a: any, b: any) => Number(b.expectancy_r) - Number(a.expectancy_r))[0]
  const scenarioId = categoryRows[0]?.scenario_id
  const flagRows = (result.by_flag ?? []).filter((row: any) => row.scenario_id === scenarioId)
  const directionRows = flagRows.filter((row: any) =>
    row.group_value === 'breakout_direction=up' || row.group_value === 'breakout_direction=down')
  const regimeRows = flagRows.filter((row: any) =>
    /^(atr_regime|trend_alignment|session|relative_tick_volume_bin)=/.test(row.group_value))
  const comparisonRows = (result.expectancy_comparisons_vs_control ?? []).filter((row: any) =>
    row.scenario_id === scenarioId)
  const levelChart = (charts.expectancy_by_level_type_reference ?? []).map((row: any) => ({
    ...row,
    ci_low: row.ci?.[0] ?? null,
    ci_high: row.ci?.[1] ?? null,
  }))
  const comparisonChart = comparisonRows.map((row: any) => ({
    ...row,
    label: row.category_label,
    difference_r: row.expectancy_difference_vs_control_r,
    ci_low: row.difference_ci_r?.[0] ?? null,
    ci_high: row.difference_ci_r?.[1] ?? null,
  }))
  const equityCurves = charts.equity_curves ?? []
  const equityMap = new Map<string, Record<string, any>>()
  for (const curve of equityCurves) {
    for (const point of curve.points ?? []) {
      const current = equityMap.get(point.time) ?? { time: point.time }
      current[curve.label] = point.equity_r
      equityMap.set(point.time, current)
    }
  }
  const equityData = [...equityMap.values()].sort((a, b) => a.time.localeCompare(b.time))
  const colors = ['#22d3ee', '#f472b6', '#a3e635', '#c084fc', '#fb923c', '#fbbf24']
  const chartFrame = 'h-72 min-w-0 rounded-lg bg-slate-950/40 p-3'
  const axis = { tick: { fill: '#94a3b8', fontSize: 10 }, axisLine: { stroke: '#475569' }, tickLine: false }
  const tooltipStyle = { background: '#0f172a', border: '1px solid #334155', borderRadius: 8, color: '#e2e8f0' }
  const pct = (value: any) => value == null ? '—' : `${(Number(value) * 100).toFixed(1)}%`
  const interval = (value: any) => Array.isArray(value) && value.length === 2
    ? `[${R(value[0], 3)}, ${R(value[1], 3)}]` : '—'
  const labelFor = (value: string) => ({
    prior_month: 'Previous month high/low',
    prior_week: 'Previous week high/low',
    prior_day: 'Previous day high/low',
    session_asia: 'Asia session high/low',
    session_london: 'London session high/low',
    session_new_york: 'New York session high/low',
    sessions_combined: 'Asia + London + New York sessions',
    prior_month_week_day_sessions_combined: 'Previous month + week + day + sessions',
    equal_high_low: 'Equal highs/lows',
    confirmed_swing: 'Confirmed M15 swing',
    ordinary_control: 'M15 control',
    prior_month_week_day_combined: 'Previous month + week + day',
    prior_month_week_day_equal_combined: 'Previous month + week + day + equal highs/lows',
  } as Record<string, string>)[value] ?? value
  const detailSections: [string, any][] = [
    ['Preregistration, methodology and configuration', {
      preregistration: result.preregistration, config: result.config, definitions: result.definitions,
    }],
    ['Dataset provenance and bar construction', { dataset, data: meta.data, counts }],
    ['Statistical analysis', result.statistics],
    ['Sensitivity and approved variants', {
      target_and_recovery_depth_results: result.comparative_tables,
    }],
    ['Chronological out-of-sample validation', {
      split: result.chronological_70_30,
      best_development: result.summary?.best_development_scenario,
      best_out_of_sample: result.summary?.best_out_of_sample_scenario,
    }],
    ['Limitations and conclusions', { limitations: result.limitations, verdict: result.verdict, summary: result.summary }],
  ]

  return (
    <div className="space-y-4">
      <div className="rounded-lg border border-red-800 bg-red-950/40 px-4 py-3 text-xs font-semibold tracking-wide text-red-200">
        HISTORICAL SIMULATION — cost-adjusted USD values are estimates, not verified live performance. Commission, swap and broker margin are unavailable.
      </div>
      <section className="space-y-3 rounded-lg border border-slate-700 bg-slate-900/50 p-4">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <h3 className="text-sm font-bold uppercase tracking-wider text-slate-200">Trading strategy performance</h3>
            <p className="mt-1 text-[11px] text-slate-400">
              Dollar P&L is calculated from this persisted run’s trade chains. Risk is per filled leg; no pyramiding or recovery.
            </p>
          </div>
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-6">
            <label className="text-[10px] text-slate-400">Approach
              <select value={dollarMode} onChange={event => setDollarMode(event.target.value)}
                className="mt-1 block w-full rounded border border-slate-700 bg-slate-950 px-2 py-1.5 text-xs text-slate-200">
                {[
                  ['trend_pullback', 'Trend pullback'],
                  ['trend_breakout', 'Trend breakout'],
                  ['always_reversal', 'Sweep reversal'],
                  ['always_continuation', 'Breakout continuation'],
                  ['switch_3', '3-bar switch'],
                  ['switch_5', '5-bar switch'],
                ].map(([value, label]) => <option key={value} value={value}>{label}</option>)}
              </select>
            </label>
            <label className="text-[10px] text-slate-400">Level scope
              <select value={activeDollarScope} onChange={event => setDollarScope(event.target.value)}
                className="mt-1 block w-full rounded border border-slate-700 bg-slate-950 px-2 py-1.5 text-xs text-slate-200">
                {scopeChoices.map(([value, label]) =>
                  <option key={value} value={value}>{label}</option>)}
              </select>
            </label>
            <label className="text-[10px] text-slate-400">Target
              <select value={dollarTarget} onChange={event => setDollarTarget(Number(event.target.value))}
                className="mt-1 block w-full rounded border border-slate-700 bg-slate-950 px-2 py-1.5 text-xs text-slate-200">
                {[500, 1000, 1500].map(value => <option key={value} value={value}>{value} pips</option>)}
              </select>
            </label>
            <label className="text-[10px] text-slate-400">Risk / leg
              <select value={dollarRisk} onChange={event => setDollarRisk(Number(event.target.value))}
                className="mt-1 block w-full rounded border border-slate-700 bg-slate-950 px-2 py-1.5 text-xs text-slate-200">
                {[10, 25, 50, 100].map(value => <option key={value} value={value}>${value}</option>)}
              </select>
            </label>
            <label className="text-[10px] text-slate-400">Starting capital
              <select value={startingCapital} onChange={event => setStartingCapital(Number(event.target.value))}
                className="mt-1 block w-full rounded border border-slate-700 bg-slate-950 px-2 py-1.5 text-xs text-slate-200">
                {[500, 1000, 2000, 5000].map(value => <option key={value} value={value}>${value}</option>)}
              </select>
            </label>
            <label className="text-[10px] text-slate-400">Cost scenario
              <select value={activeCostKey} onChange={event => setDollarCostKey(event.target.value)}
                className="mt-1 block w-full rounded border border-slate-700 bg-slate-950 px-2 py-1.5 text-xs text-slate-200">
                {availableCostKeys.map(key =>
                  <option key={key} value={key}>{costScenarios[key].label}</option>)}
              </select>
            </label>
          </div>
        </div>
        {!dollarStats ? (
          <p className="rounded border border-amber-700/70 bg-amber-950/30 p-3 text-xs text-amber-200">
            {hasDollarPersistence
              ? 'This run has dollar results, but not for the selected level scope, approach, and target.'
              : 'This preserved historical run predates dollar-based persistence. Its original results remain unchanged; rerun the experiment to generate this dashboard.'}
          </p>
        ) : (
          <>
            <p className="text-[11px] text-amber-300/90">
              {dollarScenario.gross_only
                ? 'Gross results only: no spread or slippage deduction is available in this run.'
                : `${dollarScenario.label}. Commission and swap are excluded; broker margin is not verified. Do not treat this as complete net profitability.`}
            </p>
            <p className="text-[11px] text-slate-400">
              Combined scopes count each deduplicated event once, using its primary level attribution. This run has no Asia, London, or New York session-level groups.
            </p>
            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
              {[
                [pnlLabel, formatUsd(dollarStats.net_profit_usd)],
                ['Maximum drawdown', formatUsd(-dollarStats.max_drawdown_usd)],
                ['Total trade chains', Number(dollarStats.trades).toLocaleString()],
                ['Win rate', dollarStats.win_rate == null ? '—' : `${(dollarStats.win_rate * 100).toFixed(1)}%`],
                ['Expectancy', `${formatUsd(dollarStats.expectancy_usd)} / ${R(dollarStats.expectancy_r, 3)} R`],
                ['Profit factor', R(dollarStats.profit_factor, 3)],
                ['Largest winner / loser', `${formatUsd(dollarStats.largest_winning_trade_usd)} / ${formatUsd(dollarStats.largest_losing_trade_usd)}`],
                ['Average holding time', dollarStats.average_holding_minutes == null ? '—' : `${R(dollarStats.average_holding_minutes, 1)} min`],
                ['Gross profit / losses', `${formatUsd(dollarStats.gross_profit_usd)} / ${formatUsd(-dollarStats.gross_losses_usd)}`],
                ['Break-even / losing streak', `${dollarStats.breakeven_trades} / ${dollarStats.maximum_losing_streak}`],
                ['Average monthly P&L / return', `${formatUsd(dollarStats.average_monthly_net_profit_usd)} / ${R(dollarStats.average_monthly_net_profit_usd / startingCapital * 100, 2)}%`],
                ['Return on starting capital', selectedCapital ? `${R(selectedCapital.fixed_dollar.return_pct, 1)}%` : '—'],
                ['Weekly block-bootstrap 95% CI', interval(dollarStats.weekly_block_bootstrap_95_ci_expectancy_r)],
                ['OOS modeled P&L', formatUsd(dollarStats.out_of_sample?.net_profit_usd)],
                ['OOS expectancy', `${formatUsd(dollarStats.out_of_sample?.expectancy_usd)} / ${R(dollarStats.out_of_sample?.expectancy_r, 3)} R`],
                ['OOS trades / win rate', `${dollarStats.out_of_sample?.trades ?? '—'} / ${dollarStats.out_of_sample?.win_rate == null ? '—' : `${(dollarStats.out_of_sample.win_rate * 100).toFixed(1)}%`}`],
                ['OOS max drawdown', formatUsd(-dollarStats.out_of_sample?.max_drawdown_usd)],
              ].map(([label, value]) => (
                <div key={label} className="rounded-lg border border-slate-700 bg-slate-950/60 p-3">
                  <div className="text-[10px] uppercase tracking-wider text-slate-500">{label}</div>
                  <div className="mt-1 text-sm font-semibold text-cyan-200">{value}</div>
                </div>
              ))}
            </div>
            <div className="grid gap-4 xl:grid-cols-2">
              <div className={chartFrame}>
                <h4 className="mb-2 text-xs font-semibold text-slate-300">Monthly cumulative P&L (USD)</h4>
                <ResponsiveContainer width="100%" height="88%">
                  <LineChart data={dollarStats.monthly_performance ?? []}>
                    <CartesianGrid stroke="#334155" strokeDasharray="3 3" />
                    <XAxis dataKey="month" {...axis} />
                    <YAxis {...axis} tickFormatter={(value: number) => `$${value}`} />
                    <Tooltip contentStyle={tooltipStyle} formatter={(value: any) => formatUsd(value)} />
                    <Line dataKey="cumulative_equity_usd" name="Cumulative P&L" stroke="#22d3ee" dot={false} />
                  </LineChart>
                </ResponsiveContainer>
              </div>
              <div className={chartFrame}>
                <h4 className="mb-2 text-xs font-semibold text-slate-300">Monthly peak-to-trough drawdown (USD)</h4>
                <ResponsiveContainer width="100%" height="88%">
                  <LineChart data={dollarStats.monthly_performance ?? []}>
                    <CartesianGrid stroke="#334155" strokeDasharray="3 3" />
                    <XAxis dataKey="month" {...axis} />
                    <YAxis {...axis} tickFormatter={(value: number) => `$${value}`} />
                    <Tooltip contentStyle={tooltipStyle} formatter={(value: any) => formatUsd(value)} />
                    <Line dataKey="drawdown_usd" name="Drawdown" stroke="#fb7185" dot={false} />
                  </LineChart>
                </ResponsiveContainer>
              </div>
            </div>
            <div className="overflow-x-auto rounded-lg border border-slate-700">
              <table className="w-full min-w-[820px] text-xs">
                <thead className="bg-slate-950 text-left text-slate-400">
                  <tr>{['Month', pnlLabel, `Return on $${startingCapital}`, 'Cumulative P&L', 'Drawdown']
                    .map(label => <th key={label} className="px-3 py-2 font-medium">{label}</th>)}</tr>
                </thead>
                <tbody>{(dollarStats.monthly_performance ?? []).map((month: any) => (
                  <tr key={month.month} className="border-t border-slate-800">
                    <td className="px-3 py-2 text-slate-200">{month.month}</td>
                    <td className="px-3 py-2 text-cyan-200">{formatUsd(month.net_profit_usd)}</td>
                    <td className="px-3 py-2 text-slate-300">{R(month.net_profit_usd / startingCapital * 100, 2)}%</td>
                    <td className="px-3 py-2 text-slate-300">{formatUsd(month.cumulative_equity_usd)}</td>
                    <td className="px-3 py-2 text-red-300">{formatUsd(-month.drawdown_usd)}</td>
                  </tr>
                ))}</tbody>
              </table>
            </div>
            <div className="overflow-x-auto rounded-lg border border-slate-700">
              <table className="w-full min-w-[620px] text-xs">
                <thead className="bg-slate-950 text-left text-slate-400">
                  <tr>{['Quarter', pnlLabel, 'Cumulative P&L', 'Drawdown']
                    .map(label => <th key={label} className="px-3 py-2 font-medium">{label}</th>)}</tr>
                </thead>
                <tbody>{(dollarStats.quarterly_performance ?? []).map((quarter: any) => (
                  <tr key={quarter.quarter} className="border-t border-slate-800">
                    <td className="px-3 py-2 text-slate-200">{quarter.quarter}</td>
                    <td className="px-3 py-2 text-cyan-200">{formatUsd(quarter.net_profit_usd)}</td>
                    <td className="px-3 py-2 text-slate-300">{formatUsd(quarter.cumulative_equity_usd)}</td>
                    <td className="px-3 py-2 text-red-300">{formatUsd(-quarter.drawdown_usd)}</td>
                  </tr>
                ))}</tbody>
              </table>
            </div>
            <div className="overflow-x-auto rounded-lg border border-slate-700">
              <table className="w-full min-w-[1050px] text-xs">
                <thead className="bg-slate-950 text-left text-slate-400">
                  <tr>{['Level category', 'Chains', 'Win rate', 'Gross profit', 'Gross losses', pnlLabel, 'Expectancy', 'Max DD', 'PF']
                    .map(label => <th key={label} className="px-3 py-2 font-medium">{label}</th>)}</tr>
                </thead>
                <tbody>{dollarCategoryRows.map((row: any) => {
                  const metrics = row.dollar_performance?.cost_scenarios?.[activeCostKey]?.risk_levels?.[String(dollarRisk)]
                  return (
                    <tr key={row.group_id} className="border-t border-slate-800">
                      <td className="px-3 py-2 text-slate-200">{labelFor(row.group_value)}</td>
                      <td className="px-3 py-2 text-slate-300">{metrics?.trades ?? '—'}</td>
                      <td className="px-3 py-2 text-slate-300">{metrics?.win_rate == null ? '—' : `${(metrics.win_rate * 100).toFixed(1)}%`}</td>
                      <td className="px-3 py-2 text-slate-300">{formatUsd(metrics?.gross_profit_usd)}</td>
                      <td className="px-3 py-2 text-slate-300">{formatUsd(-metrics?.gross_losses_usd)}</td>
                      <td className="px-3 py-2 text-cyan-200">{formatUsd(metrics?.net_profit_usd)}</td>
                      <td className="px-3 py-2 text-slate-300">{formatUsd(metrics?.expectancy_usd)} / {R(metrics?.expectancy_r, 3)} R</td>
                      <td className="px-3 py-2 text-red-300">{formatUsd(-metrics?.max_drawdown_usd)}</td>
                      <td className="px-3 py-2 text-slate-300">{R(metrics?.profit_factor, 3)}</td>
                    </tr>
                  )
                })}</tbody>
              </table>
            </div>
            {dollarRobustness && (
              <div className="grid gap-4 xl:grid-cols-2">
                <div className="overflow-x-auto rounded-lg border border-slate-700">
                  <table className="w-full min-w-[560px] text-xs">
                    <thead className="bg-slate-950 text-left text-slate-400">
                      <tr>{['Actual trade direction', 'Trades', 'Win rate', pnlLabel, 'OOS P&L', 'Max DD']
                        .map(label => <th key={label} className="px-3 py-2 font-medium">{label}</th>)}</tr>
                    </thead>
                    <tbody>{Object.entries(dollarRobustness.trade_direction ?? {}).map(([direction, split]: [string, any]) => {
                      const metrics = split.dollar_performance?.cost_scenarios?.[activeCostKey]?.risk_levels?.[String(dollarRisk)]
                      return (
                        <tr key={direction} className="border-t border-slate-800">
                          <td className="px-3 py-2 text-slate-200">{direction}</td>
                          <td className="px-3 py-2 text-slate-300">{metrics?.trades ?? '—'}</td>
                          <td className="px-3 py-2 text-slate-300">{metrics?.win_rate == null ? '—' : `${(metrics.win_rate * 100).toFixed(1)}%`}</td>
                          <td className="px-3 py-2 text-cyan-200">{formatUsd(metrics?.net_profit_usd)}</td>
                          <td className="px-3 py-2 text-slate-300">{formatUsd(metrics?.out_of_sample?.net_profit_usd)}</td>
                          <td className="px-3 py-2 text-red-300">{formatUsd(-metrics?.max_drawdown_usd)}</td>
                        </tr>
                      )
                    })}</tbody>
                  </table>
                </div>
                <div className="overflow-x-auto rounded-lg border border-slate-700">
                  <table className="w-full min-w-[560px] text-xs">
                    <thead className="bg-slate-950 text-left text-slate-400">
                      <tr>{['ATR volatility regime', 'Events', 'Trades', pnlLabel, 'OOS P&L', 'Expectancy']
                        .map(label => <th key={label} className="px-3 py-2 font-medium">{label}</th>)}</tr>
                    </thead>
                    <tbody>{Object.entries(dollarRobustness.atr_regime ?? {}).map(([regime, split]: [string, any]) => {
                      const metrics = split.dollar_performance?.cost_scenarios?.[activeCostKey]?.risk_levels?.[String(dollarRisk)]
                      return (
                        <tr key={regime} className="border-t border-slate-800">
                          <td className="px-3 py-2 text-slate-200">{regime}</td>
                          <td className="px-3 py-2 text-slate-300">{split.event_opportunities}</td>
                          <td className="px-3 py-2 text-slate-300">{metrics?.trades ?? '—'}</td>
                          <td className="px-3 py-2 text-cyan-200">{formatUsd(metrics?.net_profit_usd)}</td>
                          <td className="px-3 py-2 text-slate-300">{formatUsd(metrics?.out_of_sample?.net_profit_usd)}</td>
                          <td className="px-3 py-2 text-slate-300">{R(metrics?.expectancy_r, 3)} R</td>
                        </tr>
                      )
                    })}</tbody>
                  </table>
                </div>
              </div>
            )}
            {selectedCapital && (
              <div className="rounded-lg border border-slate-700 bg-slate-950/50 p-3 text-xs text-slate-300">
                <div className="font-semibold text-slate-200">Capital simulation — starting balance {formatUsd(startingCapital)}</div>
                <div className="mt-1">
                  Fixed ${dollarRisk} risk/leg: {formatUsd(selectedCapital.fixed_dollar.net_profit_usd)} {dollarScenario.gross_only ? 'gross' : 'modeled'}
                  ({R(selectedCapital.fixed_dollar.return_pct, 1)}%); executed {selectedCapital.fixed_dollar.trades_executed} /
                  {' '}{dollarStats.trades}. Historical-loss buffer estimate: {formatUsd(selectedCapital.fixed_dollar.historical_risk_buffer_capital_usd)}.
                </div>
                <div className="mt-1">
                  Fixed fractional: {selectedCapital.fixed_fractional.map((item: any) =>
                    `${(item.risk_fraction_per_leg * 100).toFixed(0)}% → ${formatUsd(item.net_profit_usd)} (${R(item.return_pct, 1)}%, ${item.trades_executed} trades)`
                  ).join(' · ')}
                </div>
                <div className="mt-1">
                  Individual legs: {dollarStats.individual_legs.trade_legs} ·
                  {' '}{dollarStats.individual_legs.winning_legs} wins /
                  {' '}{dollarStats.individual_legs.losing_legs} losses ·
                  {' '}{formatUsd(dollarStats.individual_legs.net_profit_usd)} after the selected cost scenario.
                </div>
                <div className="mt-1">
                  Size estimate: {R(dollarSizing?.equivalent_gold_units?.[String(dollarRisk)], 4)} gold units
                  {dollarSizing?.equivalent_broker_lots?.[String(dollarRisk)] == null
                    ? ' · broker lots unavailable'
                    : ` · ${R(dollarSizing.equivalent_broker_lots[String(dollarRisk)], 4)} broker lots (current spec snapshot)`}
                  {' '}· margin requirement unavailable.
                </div>
                <div className="mt-1">
                  Development: {dollarStats.development.trades} chains, {formatUsd(dollarStats.development.net_profit_usd)} {dollarScenario.gross_only ? 'gross' : 'modeled'},
                  {' '}expectancy {formatUsd(dollarStats.development.expectancy_usd)} ·
                  {' '}OOS: {dollarStats.out_of_sample.trades} chains, {formatUsd(dollarStats.out_of_sample.net_profit_usd)} {dollarScenario.gross_only ? 'gross' : 'modeled'},
                  {' '}expectancy {formatUsd(dollarStats.out_of_sample.expectancy_usd)}.
                </div>
                <p className="mt-1 text-amber-300/80">Capital figures are historical path simulations, not margin checks or future risk guarantees.</p>
              </div>
            )}
          </>
        )}
      </section>
      <section className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        {[
          ['Instrument', dataset.symbol ?? run.symbol ?? 'XAUUSD'],
          ['Experiment ID', meta.experiment_id ?? run.run_id],
          ['M1 observations', Number(dataset.unique_bars ?? meta.data?.m1_bars ?? 0).toLocaleString()],
          ['Dataset coverage', `${dataset.first_ts ?? meta.data?.first_ts ?? '—'} → ${dataset.last_ts ?? meta.data?.last_ts ?? '—'}`],
          ['Qualifying events after dedup', Number(counts.deduplicated_event_count ?? 0).toLocaleString()],
          ['Reference-scenario trade chains', categoryRows.reduce((sum: number, row: any) => sum + Number(row.filled_primary_trades ?? 0), 0).toLocaleString()],
          ['Best reference category', best ? labelFor(best.group_value) : '—'],
          ['Difference vs M15 control', best?.expectancy_difference_vs_control_r == null
            ? '—' : `${R(best.expectancy_difference_vs_control_r, 3)} R`],
          ['Status', meta.status ?? run.status],
          ['Completed', meta.completed_at ? new Date(meta.completed_at).toLocaleString() : '—'],
          ['Best OOS expectancy', R(result.summary?.best_out_of_sample_scenario?.expectancy_r, 3) + ' R'],
          ['Verdict', result.verdict?.outcome ?? 'inconclusive'],
        ].map(([label, value]) => (
          <div key={label} className="rounded-lg border border-slate-700 bg-slate-900/70 p-3">
            <div className="text-[10px] uppercase tracking-wider text-slate-500">{label}</div>
            <div className="mt-1 break-words text-sm font-semibold text-cyan-200">{value}</div>
          </div>
        ))}
      </section>
      <p className="text-xs text-amber-300/90">
        Expectancy and win rate are computed per filled trade chain. They are not event-hit rate or evidence of net profitability.
        The table below is the fixed switch-3, 2R target, depth-0, no-pyramiding reference configuration.
      </p>

      <section className="overflow-x-auto rounded-lg border border-slate-700">
        <table className="w-full min-w-[980px] text-xs">
          <thead className="bg-slate-900 text-left text-slate-400">
            <tr>{['Liquidity category', 'Breakouts', 'Filled chains', 'Expectancy (R)', 'Median (R)', 'Chain win rate', '95% block CI', 'Difference vs control (R)']
              .map(label => <th key={label} className="px-3 py-2 font-medium">{label}</th>)}</tr>
          </thead>
          <tbody>
            {categoryRows.map((row: any) => (
              <tr key={row.group_id} className="border-t border-slate-800">
                <td className="px-3 py-2 text-slate-200">{labelFor(row.group_value)}</td>
                <td className="px-3 py-2 text-slate-300">{Number(row.event_opportunities ?? 0).toLocaleString()}</td>
                <td className="px-3 py-2 text-slate-300">{Number(row.filled_primary_trades ?? 0).toLocaleString()}</td>
                <td className={`px-3 py-2 ${row.expectancy_r > 0 ? 'text-emerald-300' : 'text-red-300'}`}>{R(row.expectancy_r, 3)}</td>
                <td className="px-3 py-2 text-slate-300">{R(row.median_r, 3)}</td>
                <td className="px-3 py-2 text-slate-300">{pct(row.win_rate)}</td>
                <td className="px-3 py-2 text-slate-300">{interval(row.weekly_block_bootstrap_95_ci_expectancy_r)}</td>
                <td className="px-3 py-2 text-slate-300">{row.expectancy_difference_vs_control_r == null ? '—' : R(row.expectancy_difference_vs_control_r, 3)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      <section className="grid gap-4 xl:grid-cols-2">
        <div className={chartFrame}>
          <h3 className="mb-2 text-xs font-semibold text-slate-300">Expectancy by liquidity category (R)</h3>
          <ResponsiveContainer width="100%" height="88%">
            <BarChart data={levelChart} margin={{ bottom: 42, left: 0, right: 12 }}>
              <CartesianGrid stroke="#334155" strokeDasharray="3 3" />
              <XAxis dataKey="label" {...axis} angle={-20} textAnchor="end" interval={0} height={55} />
              <YAxis {...axis} />
              <Tooltip contentStyle={tooltipStyle} formatter={(v: any) => `${R(v, 3)} R`} />
              <Bar dataKey="expectancy_r" name="Chain expectancy" fill="#22d3ee" />
            </BarChart>
          </ResponsiveContainer>
        </div>
        <div className={chartFrame}>
          <h3 className="mb-2 text-xs font-semibold text-slate-300">Weekly block-bootstrap CI and development/OOS expectancy</h3>
          <ResponsiveContainer width="100%" height="88%">
            <LineChart data={levelChart} margin={{ bottom: 42, left: 0, right: 12 }}>
              <CartesianGrid stroke="#334155" strokeDasharray="3 3" />
              <XAxis dataKey="label" {...axis} angle={-20} textAnchor="end" interval={0} height={55} />
              <YAxis {...axis} />
              <Tooltip contentStyle={tooltipStyle} formatter={(v: any) => `${R(v, 3)} R`} />
              <Legend />
              <Line dataKey="ci_low" name="95% CI lower" stroke="#f472b6" dot={false} />
              <Line dataKey="expectancy_r" name="Full sample" stroke="#22d3ee" />
              <Line dataKey="ci_high" name="95% CI upper" stroke="#f472b6" dot={false} />
              <Line dataKey="development_expectancy_r" name="Development" stroke="#38bdf8" dot={false} />
              <Line dataKey="out_of_sample_expectancy_r" name="Out-of-sample" stroke="#f97316" dot={false} />
            </LineChart>
          </ResponsiveContainer>
        </div>
        <div className={chartFrame}>
          <h3 className="mb-2 text-xs font-semibold text-slate-300">Liquidity categories versus ordinary M15 control (R)</h3>
          <ResponsiveContainer width="100%" height="88%">
            <BarChart data={comparisonChart} margin={{ bottom: 42, left: 0, right: 12 }}>
              <CartesianGrid stroke="#334155" strokeDasharray="3 3" />
              <XAxis dataKey="label" {...axis} angle={-20} textAnchor="end" interval={0} height={55} />
              <YAxis {...axis} />
              <Tooltip contentStyle={tooltipStyle} formatter={(v: any) => `${R(v, 3)} R`} />
              <Bar dataKey="difference_r" name="Expectancy difference vs control" fill="#a3e635" />
            </BarChart>
          </ResponsiveContainer>
        </div>
        <div className={chartFrame}>
          <h3 className="mb-2 text-xs font-semibold text-slate-300">Upside versus downside breakout expectancy</h3>
          <ResponsiveContainer width="100%" height="88%">
            <BarChart data={directionRows} margin={{ bottom: 42, left: 0, right: 12 }}>
              <CartesianGrid stroke="#334155" strokeDasharray="3 3" />
              <XAxis dataKey="group_value" {...axis} />
              <YAxis {...axis} />
              <Tooltip contentStyle={tooltipStyle} formatter={(v: any) => `${R(v, 3)} R`} />
              <Bar dataKey="expectancy_r" name="Chain expectancy" fill="#22c55e" />
            </BarChart>
          </ResponsiveContainer>
        </div>
        <div className={chartFrame}>
          <h3 className="mb-2 text-xs font-semibold text-slate-300">Pyramiding on versus off (reference setup)</h3>
          <ResponsiveContainer width="100%" height="88%">
            <BarChart data={charts.pyramiding_reference ? [charts.pyramiding_reference] : []}>
              <CartesianGrid stroke="#334155" strokeDasharray="3 3" />
              <XAxis dataKey="mode" {...axis} />
              <YAxis {...axis} />
              <Tooltip contentStyle={tooltipStyle} formatter={(v: any) => `${R(v, 3)} R`} />
              <Legend />
              <Bar dataKey="expectancy_off_r" name="Pyramiding off" fill="#38bdf8" />
              <Bar dataKey="expectancy_on_r" name="Pyramiding on" fill="#f97316" />
            </BarChart>
          </ResponsiveContainer>
        </div>
        <div className={`${chartFrame} xl:col-span-2`}>
          <h3 className="mb-2 text-xs font-semibold text-slate-300">Cumulative equity (R): development-selected setups and baselines</h3>
          <ResponsiveContainer width="100%" height="88%">
            <LineChart data={equityData}>
              <CartesianGrid stroke="#334155" strokeDasharray="3 3" />
              <XAxis dataKey="time" {...axis} minTickGap={45} />
              <YAxis {...axis} />
              <Tooltip contentStyle={tooltipStyle} />
              <Legend />
              {equityCurves.map((curve: any, index: number) =>
                <Line key={curve.scenario_id} dataKey={curve.label} name={curve.label}
                  stroke={colors[index % colors.length]} dot={false} connectNulls />)}
            </LineChart>
          </ResponsiveContainer>
        </div>
      </section>

      <details className="rounded-lg border border-slate-700 px-3 py-2">
        <summary className="cursor-pointer select-none text-xs font-semibold uppercase tracking-wider text-slate-400">
          Market regimes and predictive flags
        </summary>
        <div className="mt-3 overflow-x-auto">
          <table className="w-full min-w-[760px] text-xs">
            <thead className="bg-slate-900 text-left text-slate-400">
              <tr>{['Flag/value', 'Events', 'Filled chains', 'Expectancy (R)', 'Win rate', '95% block CI']
                .map(label => <th key={label} className="px-3 py-2 font-medium">{label}</th>)}</tr>
            </thead>
            <tbody>{regimeRows.map((row: any) => (
              <tr key={row.group_id} className="border-t border-slate-800">
                <td className="px-3 py-2 text-slate-200">{row.group_value}</td>
                <td className="px-3 py-2 text-slate-300">{Number(row.event_opportunities ?? 0).toLocaleString()}</td>
                <td className="px-3 py-2 text-slate-300">{Number(row.filled_primary_trades ?? 0).toLocaleString()}</td>
                <td className="px-3 py-2 text-cyan-200">{R(row.expectancy_r, 3)}</td>
                <td className="px-3 py-2 text-slate-300">{row.win_rate == null ? '—' : `${(Number(row.win_rate) * 100).toFixed(1)}%`}</td>
                <td className="px-3 py-2 text-slate-300">{interval(row.weekly_block_bootstrap_95_ci_expectancy_r)}</td>
              </tr>
            ))}</tbody>
          </table>
        </div>
      </details>

      <details className="rounded-lg border border-slate-700 px-3 py-2">
        <summary className="cursor-pointer select-none text-xs font-semibold uppercase tracking-wider text-slate-400">
          Expectancy comparisons versus M15 control
        </summary>
        <div className="mt-3 overflow-x-auto">
          <table className="w-full min-w-[780px] text-xs">
            <thead className="bg-slate-900 text-left text-slate-400">
              <tr>{['Category', 'Difference (R)', '95% difference CI', 'Bootstrap p', 'Holm-adjusted p']
                .map(label => <th key={label} className="px-3 py-2 font-medium">{label}</th>)}</tr>
            </thead>
            <tbody>{comparisonRows.map((row: any) => (
              <tr key={row.category_group_id} className="border-t border-slate-800">
                <td className="px-3 py-2 text-slate-200">{row.category_label}</td>
                <td className="px-3 py-2 text-cyan-200">{R(row.expectancy_difference_vs_control_r, 3)}</td>
                <td className="px-3 py-2 text-slate-300">{interval(row.difference_ci_r)}</td>
                <td className="px-3 py-2 text-slate-300">{R(row.bootstrap_p, 4)}</td>
                <td className="px-3 py-2 text-slate-300">{R(row.holm_adjusted_p, 4)}</td>
              </tr>
            ))}</tbody>
          </table>
        </div>
      </details>

      <details className="rounded-lg border border-slate-700 px-3 py-2">
        <summary className="cursor-pointer select-none text-xs font-semibold uppercase tracking-wider text-slate-400">
          Walk-forward quarter results
        </summary>
        <div className="mt-3 overflow-x-auto">
          <table className="w-full min-w-[900px] text-xs">
            <thead className="bg-slate-900 text-left text-slate-400">
              <tr>{['Category', 'Quarter', 'Events', 'Filled chains', 'Expectancy (R)', 'OOS expectancy (R)']
                .map(label => <th key={label} className="px-3 py-2 font-medium">{label}</th>)}</tr>
            </thead>
            <tbody>{categoryRows.flatMap((row: any) => (row.quarterly ?? []).map((quarter: any) => (
              <tr key={`${row.group_id}-${quarter.quarter}`} className="border-t border-slate-800">
                <td className="px-3 py-2 text-slate-200">{labelFor(row.group_value)}</td>
                <td className="px-3 py-2 text-slate-300">{quarter.quarter}</td>
                <td className="px-3 py-2 text-slate-300">{quarter.event_count}</td>
                <td className="px-3 py-2 text-slate-300">{quarter.trade_chains}</td>
                <td className="px-3 py-2 text-cyan-200">{R(quarter.expectancy_r, 3)}</td>
                <td className="px-3 py-2 text-slate-300">{R(quarter.out_of_sample?.expectancy_r, 3)}</td>
              </tr>
            )))}</tbody>
          </table>
        </div>
      </details>

      <details className="rounded-lg border border-slate-700 px-3 py-2">
        <summary className="cursor-pointer select-none text-xs font-semibold uppercase tracking-wider text-slate-400">
          Recovery-depth risk table
        </summary>
        <div className="mt-3 overflow-x-auto">
          <table className="w-full min-w-[1050px] text-xs">
            <thead className="bg-slate-900 text-left text-slate-400">
              <tr>{['Variant/depth', 'Target', 'Pyramid', 'Chains', 'Expectancy (R)', 'Worst chain (R)', '95th/99th loss (R)', 'Max drawdown (R)', 'Concurrent orders']
                .map(label => <th key={label} className="px-3 py-2 font-medium">{label}</th>)}</tr>
            </thead>
            <tbody>{(result.risk_table ?? []).filter((row: any) =>
              row.mode === 'switch_3' && row.target_pips === 1000 && !row.pyramiding
            ).map((row: any) => (
              <tr key={row.scenario_id} className="border-t border-slate-800">
                <td className="px-3 py-2 text-slate-200">{row.recovery_variant} depth {row.recovery_depth}</td>
                <td className="px-3 py-2 text-slate-300">{row.target_pips}</td>
                <td className="px-3 py-2 text-slate-300">{row.pyramiding ? 'on' : 'off'}</td>
                <td className="px-3 py-2 text-slate-300">{row.trade_chains}</td>
                <td className="px-3 py-2 text-cyan-200">{R(row.expectancy_r, 3)}</td>
                <td className="px-3 py-2 text-red-300">{R(row.worst_chain_loss_r, 3)}</td>
                <td className="px-3 py-2 text-slate-300">{R(row.chain_loss_p95_r, 3)} / {R(row.chain_loss_p99_r, 3)}</td>
                <td className="px-3 py-2 text-slate-300">{R(row.max_drawdown_r, 3)}</td>
                <td className="px-3 py-2 text-slate-300">{row.maximum_concurrent_recovery_orders}</td>
              </tr>
            ))}</tbody>
          </table>
        </div>
      </details>

      <details className="rounded-lg border border-slate-700 px-3 py-2">
        <summary className="cursor-pointer select-none text-xs font-semibold uppercase tracking-wider text-slate-400">
          Pyramiding on/off expectancy and tail-risk comparison
        </summary>
        <div className="mt-3 overflow-x-auto">
          <table className="w-full min-w-[980px] text-xs">
            <thead className="bg-slate-900 text-left text-slate-400">
              <tr>{['Mode', 'Recovery', 'Chains off/on', 'Expectancy off/on (R)', 'Change (R)', 'Worst chain loss off/on (R)', 'Max drawdown off/on (R)']
                .map(label => <th key={label} className="px-3 py-2 font-medium">{label}</th>)}</tr>
            </thead>
            <tbody>{(result.comparative_tables?.pyramiding_comparison ?? []).filter((row: any) =>
              row.target_pips === 1000 && row.recovery_variant === 'none' && row.recovery_depth === 0
            ).map((row: any) => (
              <tr key={row.mode} className="border-t border-slate-800">
                <td className="px-3 py-2 text-slate-200">{row.mode}</td>
                <td className="px-3 py-2 text-slate-300">{row.recovery_variant} depth {row.recovery_depth}</td>
                <td className="px-3 py-2 text-slate-300">{row.trade_chains_off} / {row.trade_chains_on}</td>
                <td className="px-3 py-2 text-cyan-200">{R(row.expectancy_off_r, 3)} / {R(row.expectancy_on_r, 3)}</td>
                <td className="px-3 py-2 text-slate-300">{R(row.expectancy_difference_on_minus_off_r, 3)}</td>
                <td className="px-3 py-2 text-red-300">{R(row.worst_chain_loss_off_r, 3)} / {R(row.worst_chain_loss_on_r, 3)}</td>
                <td className="px-3 py-2 text-slate-300">{R(row.max_drawdown_off_r, 3)} / {R(row.max_drawdown_on_r, 3)}</td>
              </tr>
            ))}</tbody>
          </table>
        </div>
      </details>

      {[
        ...detailSections,
        ['All six category rows (all mode/target/recovery/pyramid scenarios)', result.by_level_type],
        ['All flag-group results', result.by_flag],
        ['All scenario risk statistics', result.risk_table],
        ['Equity curve data and persisted chart datasets', charts],
      ].map(([title, value]) => (
        <details key={title} className="rounded-lg border border-slate-700 px-3 py-2">
          <summary className="cursor-pointer select-none text-xs font-semibold uppercase tracking-wider text-slate-400">{title}</summary>
          <div className="pt-3"><PrettyValue v={value} /></div>
        </details>
      ))}
    </div>
  )
}

/* ── condition-tree editor (whitelisted DSL; no code entry) ─────────────────── */

const LEAF_OPS = ['gt', 'gte', 'lt', 'lte', 'eq', 'crosses_above', 'crosses_below', 'within']
const OP_LABEL: Record<string, string> = {
  and: 'AND', or: 'OR', not: 'NOT', gt: '>', gte: '≥', lt: '<', lte: '≤', eq: '=',
  crosses_above: 'crosses above', crosses_below: 'crosses below', within: 'within',
}
const LEAF_SLOTS: Record<string, string[]> = {
  gt: ['left', 'right'], gte: ['left', 'right'], lt: ['left', 'right'], lte: ['left', 'right'], eq: ['left', 'right'],
  crosses_above: ['a', 'b'], crosses_below: ['a', 'b'], within: ['a', 'lo', 'hi'],
}

function OperandEditor({ operand, onChange, seriesNames }: {
  operand: any; onChange: (o: any) => void; seriesNames: string[]
}) {
  const isConst = operand && 'const' in operand
  return (
    <div className="inline-flex items-center gap-1">
      <select
        className="bg-slate-900 border border-slate-700 rounded px-1.5 py-1 text-[11px] text-slate-200"
        value={isConst ? 'const' : 'series'}
        onChange={e => onChange(e.target.value === 'const' ? { const: 0 } : { series: seriesNames[0] ?? 'close' })}
      >
        <option value="const">constant</option>
        <option value="series">series</option>
      </select>
      {isConst
        ? <input type="number" step="any" value={operand.const}
            onChange={e => onChange({ const: Number(e.target.value) })}
            className="w-24 bg-slate-900 border border-slate-700 rounded px-1.5 py-1 text-[11px] text-cyan-200" />
        : <select value={operand?.series ?? ''} onChange={e => onChange({ series: e.target.value })}
            className="bg-slate-900 border border-slate-700 rounded px-1.5 py-1 text-[11px] text-cyan-200 max-w-[11rem]">
            {seriesNames.map(s => <option key={s} value={s}>{s}</option>)}
          </select>}
    </div>
  )
}

function ConditionEditor({ node, onChange, seriesNames, depth = 0 }: {
  node: any; onChange: (n: any) => void; seriesNames: string[]; depth?: number
}) {
  if (!node || typeof node !== 'object' || !node.op) {
    return <div className="text-red-300 text-xs">invalid condition node</div>
  }
  const op: string = node.op

  if (op === 'and' || op === 'or') {
    const children: any[] = node.children ?? []
    const setChild = (i: number, c: any) => {
      const next = clone(children); next[i] = c; onChange({ ...node, children: next })
    }
    const addChild = (template: any) => onChange({ ...node, children: [...children, clone(template)] })
    const removeChild = (i: number) => onChange({ ...node, children: children.filter((_: any, j: number) => j !== i) })
    return (
      <div className={`border ${depth % 2 ? 'border-slate-700' : 'border-slate-600'} rounded-lg p-2.5 space-y-2 bg-slate-900/60`}>
        <div className="flex items-center gap-2">
          <span className="text-[11px] font-bold text-amber-300">{OP_LABEL[op]}</span>
          <span className="text-[10px] text-slate-500">{children.length} {children.length === 1 ? 'child' : 'children'} (needs ≥ 2)</span>
        </div>
        {children.map((c: any, i: number) => (
          <div key={i} className="flex items-start gap-2">
            <button onClick={() => removeChild(i)} className="mt-1 text-slate-500 hover:text-red-400" title="remove">
              <Trash2 className="w-3.5 h-3.5" />
            </button>
            <div className="flex-1"><ConditionEditor node={c} onChange={(n: any) => setChild(i, n)} seriesNames={seriesNames} depth={depth + 1} /></div>
          </div>
        ))}
        <div className="flex gap-2 text-[11px]">
          <button onClick={() => addChild({ op: 'gt', left: { series: 'close' }, right: { const: 0 } })}
            className="px-2 py-0.5 rounded border border-slate-600 hover:border-cyan-500 text-slate-300">+ rule</button>
          {depth < 3 && <button onClick={() => addChild({ op: 'and', children: [] })}
            className="px-2 py-0.5 rounded border border-slate-600 hover:border-amber-500 text-slate-300">+ AND group</button>}
          {depth < 3 && <button onClick={() => addChild({ op: 'or', children: [] })}
            className="px-2 py-0.5 rounded border border-slate-600 hover:border-amber-500 text-slate-300">+ OR group</button>}
          {depth < 3 && <button onClick={() => addChild({ op: 'not', child: { op: 'gt', left: { series: 'close' }, right: { const: 0 } } })}
            className="px-2 py-0.5 rounded border border-slate-600 hover:border-amber-500 text-slate-300">+ NOT</button>}
        </div>
      </div>
    )
  }

  if (op === 'not') {
    return (
      <div className="border border-slate-600 rounded-lg p-2.5 space-y-2 bg-slate-900/60">
        <span className="text-[11px] font-bold text-amber-300">NOT</span>
        <div className="flex items-start gap-2">
          <button onClick={() => onChange({ op: 'gt', left: { series: 'close' }, right: { const: 0 } })}
            className="mt-1 text-slate-500 hover:text-red-400 text-[11px]" title="unwrap NOT">✕</button>
          <div className="flex-1"><ConditionEditor node={node.child} onChange={(c: any) => onChange({ ...node, child: c })} seriesNames={seriesNames} depth={depth + 1} /></div>
        </div>
      </div>
    )
  }

  // leaf
  if (!LEAF_OPS.includes(op)) return <div className="text-red-300 text-xs">unknown op {op}</div>
  const slots = LEAF_SLOTS[op]
  const setSlot = (slot: string, o: any) => onChange({ ...node, [slot]: o })
  return (
    <div className="inline-flex items-center gap-1.5 flex-wrap">
      <select value={op} onChange={e => {
        const nop = e.target.value
        if (!LEAF_OPS.includes(nop)) return
        const next: any = { op: nop }
        for (const s of LEAF_SLOTS[nop]) next[s] = node[s] ?? (s === 'left' || s === 'a' ? { series: 'close' } : { const: 0 })
        // carry over left→a where possible
        onChange(next)
      }} className="bg-slate-900 border border-slate-700 rounded px-1.5 py-1 text-[11px] text-amber-200">
        {LEAF_OPS.map(o => <option key={o} value={o}>{OP_LABEL[o]}</option>)}
      </select>
      {slots.map((s, i) => (
        <React.Fragment key={s}>
          {i > 0 && <span className="text-slate-500 text-[11px]">{s === 'hi' ? 'and' : s === 'lo' ? '·' : '…'}</span>}
          <OperandEditor operand={node[s]} onChange={(o: any) => setSlot(s, o)} seriesNames={seriesNames} />
        </React.Fragment>
      ))}
    </div>
  )
}

/** Readable one-line-ish summary of a condition tree (pre-run display). */
function describeCond(node: any, depth = 0): string {
  if (!node || !node.op) return '<invalid>'
  const pad = '  '.repeat(depth)
  if (node.op === 'and' || node.op === 'or')
    return [`${pad}${OP_LABEL[node.op]} of:`, ...(node.children ?? []).map((c: any) => describeCond(c, depth + 1))].join('\n')
  if (node.op === 'not') return `${pad}NOT (${describeCond(node.child, 0).trim()})`
  const txt = (o: any) => (o?.const !== undefined && o?.const !== null ? String(o.const) : o?.series ?? '<none>')
  if (LEAF_OPS.includes(node.op))
    return node.op === 'within'
      ? `${pad}${txt(node.a)} within [${txt(node.lo)}, ${txt(node.hi)}]`
      : `${pad}${txt(node.left ?? node.a)} ${OP_LABEL[node.op]} ${txt(node.right ?? node.b)}`
  return `${pad}<${node.op}>`
}

/* ── list editor used by int_list / float_list schema params ────────────────── */

function ListEditor({ value, onChange, allowTokens }: {
  value: (string | number)[]; onChange: (v: any[]) => void; allowTokens?: boolean
}) {
  const [draft, setDraft] = useState(value.map(String).join(', '))
  const [bad, setBad] = useState(false)
  useEffect(() => { setDraft(value.map(String).join(', ')); setBad(false) }, [JSON.stringify(value)])
  const commit = (text: string) => {
    setDraft(text)
    const toks = text.split(',').map(t => t.trim()).filter(Boolean)
    if (toks.length === 0) { onChange([]); setBad(false); return }
    const out: any[] = []
    let ok = true
    for (const t of toks) {
      if (allowTokens && t.toLowerCase() === 'eod') { out.push('eod'); continue }
      const n = Number(t)
      if (isFinite(n)) out.push(Number.isInteger(n) ? parseInt(t, 10) : n)
      else ok = false
    }
    setBad(!ok)
    if (ok) onChange(out)
  }
  return (
    <div>
      <input value={draft} onChange={e => commit(e.target.value)}
        className="w-full bg-slate-900 border border-slate-700 rounded-lg px-3 py-2 text-sm text-slate-200 focus:outline-none focus:border-cyan-500" />
      {bad && <p className="text-[11px] text-amber-400 mt-1">Numbers{allowTokens ? ' and “eod”' : ''} separated by commas.</p>}
    </div>
  )
}

function CostScenariosEditor({ value, onChange }: { value: Record<string, number>; onChange: (v: Record<string, number>) => void }) {
  const entries = Object.entries(value ?? {})
  const setK = (oldK: string, newK: string) => {
    const next: Record<string, number> = {}
    for (const [k, v] of entries) next[k === oldK ? newK : k] = v
    onChange(next)
  }
  return (
    <div className="space-y-1.5">
      {entries.map(([k, v]) => (
        <div key={k} className="flex items-center gap-2">
          <input value={k} onChange={e => setK(k, e.target.value)}
            className="w-40 bg-slate-900 border border-slate-700 rounded px-2 py-1.5 text-xs text-slate-200" />
          <input type="number" step="any" value={v} onChange={e => onChange({ ...value, [k]: Number(e.target.value) })}
            className="w-32 bg-slate-900 border border-slate-700 rounded px-2 py-1.5 text-xs text-cyan-200" />
          <button onClick={() => { const n = { ...value }; delete n[k]; onChange(n) }}
            className="text-slate-500 hover:text-red-400"><Trash2 className="w-3.5 h-3.5" /></button>
        </div>
      ))}
      <button onClick={() => onChange({ ...value, [`scenario_${entries.length + 1}`]: 0 })}
        className="text-[11px] px-2 py-1 rounded border border-slate-600 hover:border-cyan-500 text-slate-300">+ scenario</button>
      <p className="text-[11px] text-slate-500">Spread per scenario in the dataset's price units (index points for Germany 40). Round-trip = (spread/2 + slippage) × 2, applied in R.</p>
    </div>
  )
}

function StopEditor({ value, onChange, seriesNames }: { value: any; onChange: (v: any) => void; seriesNames: string[] }) {
  const s = value ?? {}
  const set = (patch: any) => onChange({ ...s, ...patch })
  const inp = 'bg-slate-900 border border-slate-700 rounded px-2 py-1.5 text-xs text-slate-200 w-24'
  const lbl = 'text-[11px] text-slate-400'
  return (
    <div className="flex flex-wrap gap-x-4 gap-y-2 items-end">
      <div><span className={`${lbl} block mb-1`}>mode</span>
        <select value={s.mode ?? 'structure'} onChange={e => set({ mode: e.target.value })}
          className="bg-slate-900 border border-slate-700 rounded px-2 py-1.5 text-xs text-slate-200">
          <option value="structure">structural (drive low)</option>
          <option value="atr">ATR-scaled</option>
          <option value="none">none (fixed R distance)</option>
        </select></div>
      {s.mode === 'structure' && (
        <div><span className={`${lbl} block mb-1`}>structure series</span>
          <select value={s.structure_series ?? 'window_low'} onChange={e => set({ structure_series: e.target.value })}
            className="bg-slate-900 border border-slate-700 rounded px-2 py-1.5 text-xs text-slate-200 max-w-[12rem]">
            {seriesNames.map(n => <option key={n} value={n}>{n}</option>)}
          </select></div>)}
      <div><span className={`${lbl} block mb-1`}>buffer mode</span>
        <select value={s.buffer_mode ?? 'atr'} onChange={e => set({ buffer_mode: e.target.value })}
          className="bg-slate-900 border border-slate-700 rounded px-2 py-1.5 text-xs text-slate-200">
          <option value="atr">ATR ×</option><option value="pts">points</option>
        </select></div>
      <div><span className={`${lbl} block mb-1`}>buffer</span>
        <input type="number" step="any" value={s.buffer_atr ?? 0.25} onChange={e => set({ buffer_atr: Number(e.target.value) })} className={inp} /></div>
      <div><span className={`${lbl} block mb-1`}>ATR n</span>
        <input type="number" value={s.atr_n ?? 14} onChange={e => set({ atr_n: parseInt(e.target.value, 10) || 14 })} className={inp} /></div>
      <div><span className={`${lbl} block mb-1`}>ATR mult</span>
        <input type="number" step="any" value={s.atr_mult ?? 1.0} onChange={e => set({ atr_mult: Number(e.target.value) })} className={inp} /></div>
      <div><span className={`${lbl} block mb-1`}>1R distance (pts)</span>
        <input type="number" step="any" value={s.r_distance_pts ?? 10.0} onChange={e => set({ r_distance_pts: Number(e.target.value) })} className={inp} /></div>
    </div>
  )
}

function BootstrapEditor({ value, onChange }: { value: any; onChange: (v: any) => void }) {
  const b = value ?? {}
  const set = (patch: any) => onChange({ ...b, ...patch })
  const inp = 'bg-slate-900 border border-slate-700 rounded px-2 py-1.5 text-xs text-slate-200 w-24'
  return (
    <div className="flex flex-wrap gap-x-4 items-center">
      <label className="flex items-center gap-1.5 text-xs text-slate-300">
        <input type="checkbox" checked={!!b.enabled} onChange={e => set({ enabled: e.target.checked })} /> enabled
      </label>
      <div><span className="text-[11px] text-slate-400 block">n_boot</span>
        <input type="number" value={b.n_boot ?? 2000} onChange={e => set({ n_boot: parseInt(e.target.value, 10) || 2000 })} className={inp} /></div>
      <div><span className="text-[11px] text-slate-400 block">block</span>
        <input type="number" value={b.block ?? 10} onChange={e => set({ block: parseInt(e.target.value, 10) || 10 })} className={inp} /></div>
      <div><span className="text-[11px] text-slate-400 block">seed</span>
        <input type="number" value={b.seed ?? 4321} onChange={e => set({ seed: parseInt(e.target.value, 10) || 4321 })} className={inp} /></div>
    </div>
  )
}

/** Indicator usage table for the custom_condition family: {name: params}. */
function UsageEditor({ value, onChange, indicatorDocs }: {
  value: Record<string, any>; onChange: (v: Record<string, any>) => void; indicatorDocs: IndicatorDoc[]
}) {
  const entries = Object.entries(value ?? {})
  const defaultsFor = (name: string) => {
    const doc = indicatorDocs.find(d => d.name === name)
    const out: any = {}
    for (const [k, spec] of Object.entries(doc?.params ?? {})) out[k] = spec.default
    return out
  }
  const setEntry = (oldName: string, newName: string, params: any) => {
    const next: Record<string, any> = {}
    for (const [k, v] of entries) next[k === oldName ? newName : k] = v
    next[newName] = params
    onChange(next)
  }
  return (
    <div className="space-y-2">
      {entries.map(([name, params]) => {
        const indName = (params as any)?.__indicator ?? name.split(/_/)[0]
        // find which library indicator this entry maps to: try exact, then prefix
        const doc = indicatorDocs.find(d => d.name === name) ?? indicatorDocs.find(d => d.name === indName)
        return (
          <div key={name} className="border border-slate-700 rounded-lg p-2.5 bg-slate-900/60 space-y-1.5">
            <div className="flex items-center gap-2 flex-wrap">
              <input value={name} onChange={e => setEntry(name, e.target.value || 'ind', params)}
                className="w-36 bg-slate-900 border border-slate-700 rounded px-2 py-1 text-xs text-cyan-200" title="series name (referenced by conditions)" />
              <select value={doc?.name ?? ''} onChange={e => {
                const nd = e.target.value
                const next = { __indicator: nd, ...defaultsFor(nd) }
                setEntry(name, name, next)
              }} className="bg-slate-900 border border-slate-700 rounded px-2 py-1 text-xs text-slate-200 max-w-[13rem]">
                <option value="" disabled>indicator…</option>
                {indicatorDocs.map(d => <option key={d.name} value={d.name}>{d.name}</option>)}
              </select>
              <button onClick={() => { const n = { ...value }; delete n[name]; onChange(n) }}
                className="text-slate-500 hover:text-red-400"><Trash2 className="w-3.5 h-3.5" /></button>
            </div>
            {doc && Object.entries(doc.params).map(([pk, spec]) => (
              <div key={pk} className="flex items-center gap-2 text-[11px]">
                <span className="text-slate-500 w-24">{pk}</span>
                <input type="number" step="any" value={(params as any)?.[pk] ?? spec.default}
                  onChange={e => setEntry(name, name, { ...(params as any), [pk]: Number.isInteger(spec.default) ? (parseInt(e.target.value, 10) || spec.default) : Number(e.target.value) })}
                  className="w-24 bg-slate-900 border border-slate-700 rounded px-2 py-1 text-cyan-200" />
                <span className="text-slate-600">{spec.type}</span>
              </div>
            ))}
          </div>
        )
      })}
      <button onClick={() => {
        const base = 1 + entries.length
        const n = `sma_${base}`
        onChange({ ...value, [n]: { __indicator: 'sma', n: 20 } })
      }} className="text-[11px] px-2 py-1 rounded border border-slate-600 hover:border-cyan-500 text-slate-300">+ indicator</button>
    </div>
  )
}

/* ── multi-select dropdown (checkbox options inside the dropdown itself) ────── */

function MultiSelectDropdown({ options, selected, onChange, placeholder }: {
  options: { value: string; label: string }[]
  selected: string[]
  onChange: (next: string[]) => void
  placeholder: string
}) {
  const [open, setOpen] = useState(false)
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!open) return
    const onDoc = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false)
    }
    document.addEventListener('mousedown', onDoc)
    return () => document.removeEventListener('mousedown', onDoc)
  }, [open])
  const summary = selected.length === 0
    ? placeholder
    : selected.length === 1
      ? options.find(o => o.value === selected[0])?.label ?? selected[0]
      : `${selected.length} selected`
  return (
    <div ref={ref} className="relative">
      <button type="button"
        className="bg-slate-900 border border-slate-700 rounded-lg px-3 py-2 text-sm text-slate-200 w-full focus:outline-none focus:border-cyan-500 flex items-center justify-between gap-2 text-left"
        onClick={() => setOpen(o => !o)}>
        <span className="truncate">{summary}</span>
        <ChevronDown className="w-4 h-4 shrink-0 text-slate-400" />
      </button>
      {open && (
        <div className="absolute z-40 mt-1 w-full max-h-72 overflow-y-auto bg-slate-900 border border-slate-700 rounded-lg p-1.5 shadow-2xl">
          {options.map(o => (
            <label key={o.value}
              className="flex items-start gap-2 text-xs text-slate-300 px-2 py-1.5 rounded hover:bg-slate-800 cursor-pointer">
              <input type="checkbox" className="mt-0.5 shrink-0"
                checked={selected.includes(o.value)}
                onChange={e => onChange(e.target.checked
                  ? [...selected, o.value]
                  : selected.filter(x => x !== o.value))} />
              <span>{o.label}</span>
            </label>
          ))}
        </div>
      )}
    </div>
  )
}

/* ── main component ─────────────────────────────────────────────────────────── */

export default function LabBuilder() {
  const [datasets, setDatasets] = useState<DatasetDesc[]>([])
  const [datasetIds, setDatasetIds] = useState<string[]>([])
  const [families, setFamilies] = useState<FamilyInfo[]>([])
  const [familyKeys, setFamilyKeys] = useState<string[]>([])
  const [memberKeys, setMemberKeys] = useState<string[]>([])
  const [schema, setSchema] = useState<FamilySchema | null>(null)
  const [config, setConfig] = useState<any>(null)
  const [indicatorDocs, setIndicatorDocs] = useState<IndicatorDoc[]>([])
  const [rawSeries, setRawSeries] = useState<string[]>(['open', 'high', 'low', 'close'])
  const [templates, setTemplates] = useState<TemplateInfo[]>([])
  const [tplId, setTplId] = useState('')
  const [tplName, setTplName] = useState('')
  const [tplDesc, setTplDesc] = useState('')
  const [validation, setValidation] = useState<Validation | null>(null)
  const [validating, setValidating] = useState(false)
  const [runs, setRuns] = useState<RunInfo[]>([])
  const [selected, setSelected] = useState<RunInfo | null>(null)
  const [report, setReport] = useState<string | null>(null)
  const [reportRunId, setReportRunId] = useState<string | null>(null)
  const [reportLoading, setReportLoading] = useState(false)
  const [reportActionMessage, setReportActionMessage] = useState<string | null>(null)
  const [reportActionError, setReportActionError] = useState<string | null>(null)
  const [showReport, setShowReport] = useState(false)
  const [notice, setNotice] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [starting, setStarting] = useState(false)
  const [compareIds, setCompareIds] = useState<string[]>([])
  const pollRef = useRef<ReturnType<typeof setInterval> | null>(null)

  /* primary dataset/family (first selection) drive the config editor and the
     compatibility display; the full selections drive batch runs */
  const datasetId = datasetIds[0] ?? ''
  const familyKey = familyKeys[0] ?? ''

  const inputCls = 'bg-slate-900 border border-slate-700 rounded-lg px-3 py-2 text-sm text-slate-200 w-full focus:outline-none focus:border-cyan-500'
  const labelCls = 'block text-xs font-semibold text-slate-400 uppercase tracking-wider mb-1.5'

  const fetchDatasets = useCallback(async () => {
    try {
      const data = await api.get('/api/research-lab/datasets') as any
      setDatasets(data.datasets || [])
    } catch (err) { setError(err instanceof Error ? err.message : 'Failed to load datasets') }
  }, [])

  const fetchRuns = useCallback(async () => {
    try {
      const data = await api.get('/api/research-lab/runs') as any
      setRuns(data.runs || [])
      return data.runs as RunInfo[]
    } catch (err) { setError(err instanceof Error ? err.message : 'Failed to load lab runs'); return [] }
  }, [])

  /* initial load: datasets, lab families, indicators, templates; pick defaults */
  useEffect(() => {
    window.setTimeout(async () => {
      await Promise.all([
        (async () => {
          try {
            const data = await api.get('/api/research-lab/families') as any
            const lab = (data.families || []).filter((f: FamilyInfo) => f.engine === 'lab')
            setFamilies(lab)
            if (lab.length) setFamilyKeys([lab[0].key])   // triggers schema load effect
          } catch (err) { setError(err instanceof Error ? err.message : 'Failed to load families') }
        })(),
        (async () => {
          try {
            const data = await api.get('/api/research-lab/indicators') as any
            setIndicatorDocs(data.indicators || [])
            const raw = data.raw_series
            setRawSeries(Array.isArray(raw)
              ? raw
              : raw && typeof raw === 'object'
                ? Object.keys(raw)
                : ['open', 'high', 'low', 'close'])
          } catch { /* indicator reference is optional */ }
        })(),
        (async () => {
          try {
            const data = await api.get('/api/research-lab/templates') as any
            setTemplates(data.templates || [])
          } catch { /* templates optional */ }
        })(),
        fetchDatasets(),
        fetchRuns(),
      ])
    }, 0)
    return () => { if (pollRef.current) clearInterval(pollRef.current) }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  /* family → schema (+ default config) */
  useEffect(() => {
    if (!familyKey) return
    let alive = true
    api.get(`/api/research-lab/families/${familyKey}/schema`).then((s: any) => {
      if (!alive) return
      setSchema(s)
      setConfig({ ...(clone(s.default_config) ?? {}), name: '' })
      setValidation(null)
    }).catch((err: any) => setError(err instanceof Error ? err.message : 'Failed to load schema'))
    return () => { alive = false }
  }, [familyKey])

  /* poll while a lab run is in progress */
  const startPolling = useCallback(() => {
    if (pollRef.current) return
    pollRef.current = setInterval(async () => {
      const fresh = await fetchRuns()
      const active = fresh.find(r => r.status === 'running')
      if (!active && pollRef.current) {
        clearInterval(pollRef.current); pollRef.current = null
        const done = fresh.find(r => r.status === 'done')
        if (done) {
          try {
            const full = await api.get(`/api/research-lab/runs/${done.run_id}?full=true`) as any
            setSelected(full)
          } catch (err) {
            setSelected(done)
            setError(err instanceof Error
              ? `Run completed, but its results could not be loaded: ${err.message}`
              : 'Run completed, but its results could not be loaded.')
          }
          setNotice(`Run ${done.run_id} finished in ${done.duration_s ?? '?'}s.`)
        } else { setNotice(null) }
      }
    }, 2500)
  }, [fetchRuns])

  useEffect(() => {
    if (runs.some(r => r.status === 'running')) startPolling()
  }, [runs, startPolling])

  /* errors and notices pop up as toasts and leave the page after 3 seconds */
  useEffect(() => {
    if (!error) return
    const t = setTimeout(() => setError(null), 3000)
    return () => clearTimeout(t)
  }, [error])

  useEffect(() => {
    if (!notice) return
    const t = setTimeout(() => setNotice(null), 3000)
    return () => clearTimeout(t)
  }, [notice])

  const dataset = datasets.find(d => d.dataset_id === datasetId) ?? null
  const seriesNames = useMemo(() => {
    const usageKeys = config?.usage && typeof config.usage === 'object' ? Object.keys(config.usage) : []
    return [...new Set([...rawSeries, ...usageKeys])]
  }, [config, rawSeries])

  /* dataset/family compatibility headline (server-side validate has the final word) */
  const compatNotes: string[] = useMemo(() => {
    const notes: string[] = []
    if (dataset && schema) {
      if (schema.timeframe_class === 'intraday' && dataset.timeframe > 3600)
        notes.push('Dataset is coarser than intraday — intraday session logic will be limited.')
      if (schema.max_timeframe_sec && dataset.timeframe > schema.max_timeframe_sec)
        notes.push(`This family needs bars at or below ${Math.round(schema.max_timeframe_sec / 60)} min; the selected dataset is ${dataset.timeframe_label}.`)
      if (schema.requires_volume && dataset.has_volume === false)
        notes.push('This family requires volume, which the dataset does not appear to carry (bid/ask-only price file).')
      if ((dataset.row_count ?? 0) < 2000)
        notes.push('Very few bars — a run will likely be rejected; import more history in the Data tab.')
      for (const w of dataset.warnings ?? []) notes.push(w)
    }
    return notes
  }, [dataset, schema])

  /* portfolio_multi: build the run config from the selected member families
     (each member starts from its family/template default config) */
  const buildPortfolioConfig = async (): Promise<any> => {
    if (memberKeys.length < 2) {
      throw new Error('Select at least two portfolio member strategies (drive-reversal, custom-condition, mean-reversion, Level Limit, Liquidity Breakouts v3).')
    }
    const members = await Promise.all(memberKeys.map(async k => {
      const s = await api.get(`/api/research-lab/families/${k}/schema`) as any
      return { ...(clone(s.default_config) ?? {}), family: k, name: config?.name ?? '' }
    }))
    return { ...config, members }
  }

  const doValidate = async () => {
    if (!datasetId || !config) return
    setValidating(true); setError(null)
    try {
      const cfg = config.family === 'portfolio_multi' ? await buildPortfolioConfig() : config
      const out = await api.post('/api/research-lab/validate', { dataset_id: datasetId, config: cfg }) as Validation
      setValidation(out)
    } catch (err) {
      setValidation({ ready: false, errors: [err instanceof Error ? err.message : 'validation failed'], warnings: [], blockers: [], summary: [] })
    } finally { setValidating(false) }
  }

  const startRun = async () => {
    setError(null); setNotice(null); setShowReport(false); setReport(null)
    if (!datasetId) { setError('Pick a dataset first (upload one in the Data tab if the list is empty).'); return }
    if (!config) return
    setStarting(true)
    const ids = datasetIds
    const isPortfolio = config?.family === 'portfolio_multi'
    const batch = ids.length > 1 || (familyKeys.length > 1 && !isPortfolio)
    try {
      // multi-family batch: extra families run with their own default config
      // (parameter sets differ between families); the edited config applies to
      // the primary family (first selection)
      let configs: any[] | null = null
      let runConfig: any = config
      if (isPortfolio) {
        runConfig = await buildPortfolioConfig()
      } else if (familyKeys.length > 1) {
        const extras = await Promise.all(familyKeys.slice(1)
          .map(async k => {
            const s = await api.get(`/api/research-lab/families/${k}/schema`) as any
            return { ...(clone(s.default_config) ?? {}), name: config?.name ?? '' }
          }))
        configs = [config, ...extras]
      }
      const payload = configs
        ? { dataset_ids: ids, configs }
        : batch ? { dataset_ids: ids, config: runConfig } : { dataset_id: ids[0], config: runConfig }
      const resp = await api.post('/api/research-lab/runs', payload) as any
      const startedRuns: any[] = resp.runs ?? [resp]
      const rejected: any[] = resp.rejected ?? []
      const rejTxt = rejected.length
        ? ` — ${rejected.length} run(s) REJECTED: ` +
          rejected.map((r: any) => `${r.name ?? r.dataset_id}${r.family ? `/${r.family}` : ''}: ${(r.reason ?? '')}${r.blockers?.length ? ` (${r.blockers.join('; ')})` : ''}`).join(' | ')
        : ''
      setNotice(`${configs
        ? `${startedRuns.length} batch runs across ${configs.length} strategy famil${configs.length === 1 ? 'y' : 'ies'}`
        : batch ? `${startedRuns.length} batch runs` : `Run ${startedRuns[0]?.run_id}`} started` +
        ` on ${startedRuns.map((r: any) => r.dataset_name).join(', ') || '?'}${rejTxt}` +
        ` — this page updates itself; runs execute one at a time.`)
      await fetchRuns(); startPolling()
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err)
      // 409 duplicate: backend returns a JSON detail object; client stringifies it
      try {
        const parsed = JSON.parse(msg)
        if (parsed?.existing_run_id) {
          setNotice(`This exact configuration already ran successfully — open run ${parsed.existing_run_id} from the history below instead of re-running it.`)
          await fetchRuns(); return
        }
        if (parsed?.rejected) {
          setError(`${parsed.message ?? 'No selected dataset is usable'}\n` +
            parsed.rejected.map((r: any) => `${r.name ?? r.dataset_id}: ${r.reason ?? ''}`).join('\n'))
          return
        }
      } catch { /* not the duplicate shape */ }
      setError(msg)
    } finally { setStarting(false) }
  }

  const selectRun = async (r: RunInfo) => {
    setSelected(r); setReport(null); setReportRunId(null); setShowReport(false)
    setReportActionMessage(null); setReportActionError(null)
    try {
      const full = await api.get(`/api/research-lab/runs/${r.run_id}?full=true`) as any
      setSelected(full)
    } catch { /* keep the light status row */ }
  }

  const loadRunReport = async (runId: string): Promise<string | null> => {
    if (reportRunId === runId && report !== null) return report
    setReportLoading(true)
    setReportActionError(null)
    try {
      const data = await api.get(`/api/research-lab/runs/${runId}/report`) as any
      if (typeof data.report_md !== 'string') throw new Error('The run did not return a Markdown report.')
      setReport(data.report_md)
      setReportRunId(runId)
      return data.report_md
    } catch (err) {
      setReportActionError(`Unable to load report for ${runId}: ${err instanceof Error ? err.message : 'Unknown error'}`)
      return null
    } finally {
      setReportLoading(false)
    }
  }

  const toggleReport = async () => {
    const shouldShow = !showReport
    setShowReport(shouldShow)
    if (shouldShow && selected) await loadRunReport(selected.run_id)
  }

  const copyRunReport = async () => {
    if (!selected) return
    setReportActionMessage(null); setReportActionError(null)
    const markdown = await loadRunReport(selected.run_id)
    if (markdown === null) return
    try {
      await navigator.clipboard.writeText(markdown)
      setReportActionMessage(`Report for ${selected.run_id} copied to clipboard.`)
    } catch (err) {
      setReportActionError(`Could not copy the report to the clipboard: ${err instanceof Error ? err.message : 'Clipboard access was denied'}. Use Download report instead.`)
    }
  }

  const downloadRunReport = async () => {
    if (!selected) return
    setReportActionMessage(null); setReportActionError(null)
    const markdown = await loadRunReport(selected.run_id)
    if (markdown === null) return
    const blob = new Blob([markdown], { type: 'text/markdown;charset=utf-8' })
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = `${selected.run_id}-report.md`
    document.body.appendChild(link)
    link.click()
    link.remove()
    window.setTimeout(() => URL.revokeObjectURL(url), 0)
    setReportActionMessage(`Report for ${selected.run_id} downloaded.`)
  }

  const loadTemplate = () => {
    const tpl = templates.find(t => t.id === tplId)
    if (!tpl) return
    // the "multi strategy" template is a combined portfolio: it switches to the
    // portfolio_multi family with the currently ticked families as members
    if (tpl.name.trim().toLowerCase() === 'multi strategy') {
      const ticked = Array.from(new Set(familyKeys.filter(k => k !== 'portfolio_multi')))
      const members = ticked.filter(k => PORTFOLIO_MEMBER_FAMILIES.includes(k))
      const excluded = ticked.filter(k => !PORTFOLIO_MEMBER_FAMILIES.includes(k))
      if (members.length < 2) {
        setError('The "multi strategy" template builds a combined portfolio: tick at least two combinable strategy families above first (drive-reversal, custom-condition, mean-reversion, Level Limit, Liquidity Breakouts v3).')
        return
      }
      setFamilyKeys(['portfolio_multi'])
      setMemberKeys(members)
      // family-schema effect resets config; re-apply the experiment name after it
      window.setTimeout(() => setConfig((c: any) => ({ ...(c ?? {}), name: tpl.name })), 150)
      setValidation(null)
      setNotice(`Loaded template "${tpl.name}" — combined portfolio of ${members.length} selected strategies.`
        + (excluded.length ? ` Excluded (no execution model / not combinable): ${excluded.join(', ')}.` : ''))
      return
    }
    setFamilyKeys([tpl.config.family])
    setMemberKeys([])
    // family-schema effect resets config; this timeout re-applies the template after it
    window.setTimeout(() => setConfig({ ...clone(tpl.config), name: tpl.config.name ?? tpl.name }), 150)
    setValidation(null)
    setNotice(`Loaded template "${tpl.name}".`)
  }

  const saveTemplate = async () => {
    if (!config || !tplName) { setError('Give the template a name first.'); return }
    try {
      await api.post('/api/research-lab/templates', { name: tplName, description: tplDesc, config })
      const data = await api.get('/api/research-lab/templates') as any
      setTemplates(data.templates || [])
      setNotice(`Template “${tplName}” saved — reloadable from the template dropdown at any time.`)
    } catch (err) { setError(err instanceof Error ? err.message : 'Failed to save template') }
  }

  const deleteTemplate = async (t: TemplateInfo) => {
    if (t.seed) return
    try {
      await api.delete(`/api/research-lab/templates/${t.id}`)
      setTemplates(prev => prev.filter(x => x.id !== t.id))
    } catch (err) { setError(err instanceof Error ? err.message : 'Failed to delete template') }
  }

  /* ── schema-driven parameter rendering ──────────────────────────────────── */

  const updateParam = (name: string, value: any) => setConfig((c: any) => ({ ...c, [name]: value }))

  const renderParam = (p: SchemaParam, value: any) => {
    const set = (v: any) => updateParam(p.name, v)
    switch (p.type) {
      case 'bool':
        return (
          <label className="flex items-center gap-2 text-xs text-slate-300 cursor-pointer">
            <input type="checkbox" className="mt-0.5" checked={!!(value ?? p.default)} onChange={e => set(e.target.checked)} />
            <span>{value ? 'enabled' : 'disabled'}</span>
          </label>
        )
      case 'select':
        return (
          <select className={inputCls} value={value ?? p.default} onChange={e => set(e.target.value)}>
            {(p.options ?? []).map(o => <option key={o.value} value={o.value}>{o.label}</option>)}
          </select>
        )
      case 'int':
        return <input type="number" className={inputCls} value={value ?? p.default}
          min={p.min} max={p.max}
          onChange={e => set(parseInt(e.target.value, 10) || (p.default ?? 0))} />
      case 'float':
        return <input type="number" step="any" className={inputCls} value={value ?? p.default}
          onChange={e => set(e.target.value === '' ? p.default : Number(e.target.value))} />
      case 'int_list':
        return <ListEditor value={Array.isArray(value) ? value : (p.default ?? [])} onChange={set} allowTokens />
      case 'float_list':
        return <ListEditor value={Array.isArray(value) ? value : (p.default ?? [])} onChange={set} />
      case 'frac_pair': {
        const arr = Array.isArray(value) && value.length === 2 ? value : (p.default ?? [0.5, 0.25])
        return (
          <div className="flex gap-2">
            <input type="number" step="0.05" min="0.1" max="0.9" className={inputCls} value={arr[0]}
              onChange={e => set([Number(e.target.value), arr[1]])} />
            <input type="number" step="0.05" min="0.1" max="0.9" className={inputCls} value={arr[1]}
              onChange={e => set([arr[0], Number(e.target.value)])} />
          </div>
        )
      }
      case 'multi_select': {
        const arr: string[] = Array.isArray(value) ? value : (p.default ?? [])
        return (
          <div className="flex flex-col gap-1.5">
            {(p.options ?? []).map(o => (
              <label key={o.value} className="flex items-start gap-2 text-xs text-slate-300">
                <input type="checkbox" className="mt-0.5" checked={arr.includes(o.value)}
                  onChange={e => set(e.target.checked ? [...arr, o.value] : arr.filter(x => x !== o.value))} />
                <span>{o.label}</span>
              </label>
            ))}
          </div>
        )
      }
      case 'stop':
        return <StopEditor value={value} onChange={set} seriesNames={seriesNames} />
      case 'cost_scenarios':
        return <CostScenariosEditor value={value ?? {}} onChange={set} />
      case 'bootstrap':
        return <BootstrapEditor value={value} onChange={set} />
      case 'usage':
        return <UsageEditor value={value ?? {}} onChange={set} indicatorDocs={indicatorDocs} />
      case 'condition':
        return (
          <div className="space-y-2">
            <ConditionEditor node={value ?? { op: 'gt', left: { series: 'close' }, right: { const: 0 } }}
              onChange={set} seriesNames={seriesNames} />
            <pre className="text-[11px] text-slate-400 whitespace-pre-wrap bg-slate-900/70 border border-slate-800 rounded-lg p-2">{describeCond(value)}</pre>
          </div>
        )
      default:
        return <input className={inputCls} value={typeof value === 'string' ? value : JSON.stringify(value ?? '')} onChange={e => set(e.target.value)} />
    }
  }

  const groups = useMemo(() => {
    const g: Record<string, SchemaParam[]> = {}
    for (const p of schema?.params_schema ?? []) (g[p.group ?? 'Other'] ??= []).push(p)
    return g
  }, [schema])

  const groupOrder = ['Drive', 'Signal', 'Exits & risk', 'Costs', 'Statistics']
  const primaryGroups = groupOrder.slice(0, 2)
  const advancedGroups = groupOrder.slice(2)
  const orderedGroups = [...Object.keys(groups)].sort((a, b) => {
    const ia = primaryGroups.indexOf(a), ib = primaryGroups.indexOf(b)
    if (ia !== -1 || ib !== -1) return (ia === -1 ? 99 : ia) - (ib === -1 ? 99 : ib)
    return 0
  })

  const labRuns = runs  // /api/research-lab/runs only returns lab runs already
  const readyChip = !validation ? null : validation.ready
    ? <span className={`${chipCls} text-emerald-300 bg-emerald-900/30 border-emerald-700`}><CheckCircle2 className="w-3.5 h-3.5" /> Ready to run</span>
    : <span className={`${chipCls} text-red-300 bg-red-900/30 border-red-700`}><XCircle className="w-3.5 h-3.5" /> Not ready</span>
  const running = runs.some(r => r.status === 'running')

  const compareRows = labRuns.filter(r => compareIds.includes(r.run_id))

  return (
    <div className="space-y-6">
      {(notice || error) && (
        <div className="fixed top-6 left-1/2 -translate-x-1/2 z-50 w-[90vw] max-w-2xl flex flex-col gap-2">
          {error && (
            <div className="bg-red-950 border border-red-600 text-red-200 rounded-lg px-4 py-3 text-sm shadow-2xl whitespace-pre-wrap max-h-[60vh] overflow-y-auto">
              {error}
            </div>
          )}
          {notice && (
            <div className="bg-emerald-950 border border-emerald-600 text-emerald-200 rounded-lg px-4 py-3 text-sm shadow-2xl whitespace-pre-wrap max-h-[60vh] overflow-y-auto">
              {notice}
            </div>
          )}
        </div>
      )}

      {/* ── 1. dataset + family + templates ─────────────────────────────── */}
      <div className="bg-slate-800 border border-slate-700 rounded-xl p-5 space-y-4">
        <h2 className="text-sm font-bold text-slate-300 uppercase tracking-wider flex items-center gap-2">
          <Beaker className="w-4 h-4 text-cyan-400" /> General research laboratory
          <span className="text-[10px] font-normal normal-case text-slate-500">— any dataset, any lab family; metadata-driven, research only</span>
        </h2>
        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          <div>
            <label className={labelCls}>Dataset (any imported dataset; multi-select for batch)</label>
            <MultiSelectDropdown
              placeholder="— select datasets —"
              options={datasets.map(d => ({
                value: d.dataset_id,
                label: `${d.name} · ${d.symbol} · ${d.timeframe_label} · ${(d.row_count ?? 0).toLocaleString()} bars`,
              }))}
              selected={datasetIds}
              onChange={next => { setDatasetIds(next); setValidation(null) }} />
            <p className="text-[11px] text-slate-500 mt-1">
              Each selected dataset runs INDEPENDENTLY (own series, spec, costs, fingerprint); incompatible
              datasets are rejected with an explicit reason — different instruments are never merged.
            </p>
          </div>
          <div>
            <label className={labelCls}>Strategy family (multi-select for batch)</label>
            <MultiSelectDropdown
              placeholder="— select a strategy family —"
              options={families.map(f => ({ value: f.key, label: f.label }))}
              selected={familyKeys}
              onChange={next => { setFamilyKeys(next); if (next[0] !== 'portfolio_multi') setMemberKeys([]) }} />
            <p className="text-[11px] text-slate-500 mt-1">
              Each selected family runs INDEPENDENTLY with its own default configuration
              (parameter sets differ between families, so the edited config applies only to the
              first selected family); incompatible family/dataset combinations are rejected with
              an explicit reason. Selecting "Multi-Strategy Portfolio" combines the member
              strategies below into ONE portfolio instead.
            </p>
          </div>
          <div>
            <label className={labelCls}>Experiment name</label>
            <input className={inputCls} value={config?.name ?? ''} placeholder="e.g. GER40 downward-drive reversal"
              onChange={e => updateParam('name', e.target.value)} />
          </div>
        </div>

        {familyKey === 'portfolio_multi' && (
          <div>
            <label className={labelCls}>Portfolio members (select 2+ — combined into one portfolio)</label>
            <MultiSelectDropdown
              placeholder="— select member strategies —"
              options={families.filter(f => f.key !== 'portfolio_multi' &&
                ['drive_reversal', 'custom_condition', 'mean_reversion',
                 'level_limit_gold', 'gold_liquidity_trading_v3'].includes(f.key))
                .map(f => ({ value: f.key, label: f.label }))}
              selected={memberKeys}
              onChange={next => setMemberKeys(next)} />
            <p className="text-[11px] text-slate-500 mt-1">
              Every selected strategy's signals are generated and evaluated on the selected dataset,
              then executed together with the shared risk controls configured below (risk per trade,
              max concurrent positions, total exposure). Each executed trade keeps its originating
              strategy; duplicate and conflicting signals are skipped but preserved for analysis.
              Gold engine members (Level Limit, Liquidity Breakouts v3) require the connected
              MT5 XAUUSD M1 dataset and run their own engines — expect a long run.
            </p>
          </div>
        )}

        {dataset && (
          <div className="bg-slate-900/60 border border-slate-700 rounded-lg p-3 text-xs text-slate-400 space-y-1">
            <div className="flex flex-wrap gap-x-6 gap-y-1">
              <span><b className="text-slate-200">{dataset.name}</b></span>
              <span>provider: <b className="text-slate-200">{dataset.provider}</b></span>
              <span>symbol: <b className="text-slate-200">{dataset.symbol}</b>{dataset.feed_symbol ? ` (${dataset.feed_symbol})` : ''}</span>
              <span>timeframe: <b className="text-slate-200">{dataset.timeframe_label}</b></span>
              <span>price type: <b className="text-slate-200">{dataset.price_type}</b></span>
              <span>bars: <b className="text-slate-200">{(dataset.row_count ?? 0).toLocaleString()}</b></span>
              {dataset.span_days != null && <span>span: <b className="text-slate-200">{dataset.span_days} days</b></span>}
              {dataset.currency && <span>currency: <b className="text-slate-200">{dataset.currency}</b></span>}
              <span>volume: <b className="text-slate-200">{dataset.has_volume ? 'present' : 'absent'}</b></span>
            </div>
            {(dataset.warnings ?? []).map((w: string, i: number) => (
              <p key={i} className="flex items-start gap-1.5 text-amber-400/90"><AlertTriangle className="w-3.5 h-3.5 mt-0.5 shrink-0" />{w}</p>
            ))}
            {compatNotes.filter(n => !(dataset.warnings ?? []).includes(n)).map((n, i) => (
              <p key={i} className="flex items-start gap-1.5 text-amber-400/90"><AlertTriangle className="w-3.5 h-3.5 mt-0.5 shrink-0" />{n}</p>
            ))}
          </div>
        )}

        <div className="flex flex-wrap items-end gap-3">
          <div>
            <label className={labelCls}>Load template</label>
            <select className={`${inputCls} w-72`} value={tplId} onChange={e => setTplId(e.target.value)}>
              <option value="">—</option>
              {templates.map(t => <option key={t.id} value={t.id}>{t.name}{t.seed ? ' (seed)' : ''}</option>)}
            </select>
          </div>
          <button onClick={loadTemplate} disabled={!tplId}
            className="flex items-center gap-2 px-3 py-2 rounded-lg border border-slate-600 hover:border-cyan-500 text-slate-300 text-sm disabled:opacity-40">
            <FlaskConical className="w-4 h-4" /> Load
          </button>
          {templates.find(t => t.id === tplId) && !templates.find(t => t.id === tplId)!.seed && (
            <button onClick={() => deleteTemplate(templates.find(t => t.id === tplId)!)}
              className="flex items-center gap-2 px-3 py-2 rounded-lg border border-slate-600 hover:border-red-500 text-red-300 text-sm">
              <Trash2 className="w-4 h-4" /> Delete template
            </button>
          )}
          <div className="flex-1" />
          <div>
            <label className={labelCls}>Save current config as template</label>
            <div className="flex gap-2">
              <input className={`${inputCls} w-56`} placeholder="template name" value={tplName} onChange={e => setTplName(e.target.value)} />
              <input className={`${inputCls} w-64`} placeholder="description (optional)" value={tplDesc} onChange={e => setTplDesc(e.target.value)} />
              <button onClick={saveTemplate} className="flex items-center gap-2 px-3 py-2 rounded-lg border border-slate-600 hover:border-cyan-500 text-slate-300 text-sm whitespace-nowrap">
                <Save className="w-4 h-4" /> Save
              </button>
            </div>
          </div>
        </div>
      </div>

      {/* ── 2. experiment configuration (progressive disclosure) ─────────── */}
      {schema && config && (
        <div className="bg-slate-800 border border-slate-700 rounded-xl p-5 space-y-4">
          <h2 className="text-sm font-bold text-slate-300 uppercase tracking-wider flex items-center gap-2">
            <Play className="w-4 h-4" /> Configure experiment — {schema.label}
          </h2>
          <p className="text-xs text-slate-400 -mt-2">{schema.description}</p>
          {orderedGroups.map(g => {
            const advanced = !primaryGroups.includes(g)
            const body = (
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4 pt-3">
                {(groups[g] ?? []).map(p => {
                  const pvalue = config[p.name]
                  const editor = renderParam(p, pvalue)
                  if (!editor) return null
                  const wrapCls = p.type === 'condition' || p.type === 'stop' || p.type === 'bootstrap' || p.type === 'cost_scenarios' || p.type === 'usage'
                    ? 'md:col-span-2' : ''
                  return (
                    <div key={p.name} className={wrapCls}>
                      <label className={labelCls}>{p.label ?? p.name}</label>
                      {editor}
                      {p.help && <p className="text-[11px] text-slate-500 mt-1">{p.help}</p>}
                    </div>
                  )
                })}
              </div>
            )
            return advanced ? (
              <details key={g} className="border border-slate-700 rounded-lg px-3 py-2">
                <summary className="text-xs font-semibold text-slate-400 uppercase tracking-wider cursor-pointer select-none">
                  {g} — advanced
                </summary>
                {body}
              </details>
            ) : (
              <div key={g}>
                <h3 className="text-xs font-semibold text-slate-400 uppercase tracking-wider">{g}</h3>
                {body}
              </div>
            )
          })}
        </div>
      )}

      {/* ── 3. validate + run ────────────────────────────────────────────── */}
      <div className="bg-slate-800 border border-slate-700 rounded-xl p-5 space-y-3">
        <div className="flex flex-wrap items-center gap-3">
          <button onClick={doValidate} disabled={!datasetId || !config || validating}
            className="flex items-center gap-2 px-4 py-2 rounded-lg border border-slate-600 hover:border-cyan-500 text-slate-200 text-sm disabled:opacity-40">
            {validating ? <Loader2 className="w-4 h-4 animate-spin" /> : <CheckCircle2 className="w-4 h-4" />} Validate configuration
          </button>
          <button onClick={startRun} disabled={!datasetId || !config || starting || running}
            className="flex items-center gap-2 px-4 py-2 rounded-lg bg-cyan-600 hover:bg-cyan-500 text-white text-sm font-semibold disabled:opacity-40">
            {starting ? <Loader2 className="w-4 h-4 animate-spin" /> : <Play className="w-4 h-4" />} Run experiment
          </button>
          {running && <span className="flex items-center gap-2 text-amber-300 text-sm"><Loader2 className="w-4 h-4 animate-spin" /> a lab run is in progress…</span>}
          {readyChip}
        </div>
        {validation && (
          <div className="bg-slate-900/70 border border-slate-700 rounded-lg p-3 text-xs space-y-2">
            <div className="flex flex-wrap gap-2">
              {validation.blockers.map((b, i) => <span key={i} className={`${chipCls} text-red-300 bg-red-900/30 border-red-700`}>blocker: {b}</span>)}
              {validation.errors.map((e, i) => <span key={i} className={`${chipCls} text-red-300 bg-red-900/30 border-red-700`}>error: {e}</span>)}
              {validation.warnings.map((w, i) => <span key={i} className={`${chipCls} text-amber-300 bg-amber-900/30 border-amber-700`}>warning: {w}</span>)}
            </div>
            {validation.summary.length > 0 && (
              <ul className="list-disc pl-5 text-slate-400 space-y-0.5">
                {validation.summary.map((s, i) => <li key={i}>{s}</li>)}
              </ul>
            )}
          </div>
        )}
      </div>

      {/* ── 4. run history + comparison ──────────────────────────────────── */}
      <div className="bg-slate-800 border border-slate-700 rounded-xl p-5 space-y-3">
        <div className="flex items-center justify-between gap-3 flex-wrap">
          <h2 className="text-sm font-bold text-slate-300 uppercase tracking-wider flex items-center gap-2">
            <RefreshCw className="w-4 h-4" /> Lab run history
            <span className="text-[10px] font-normal normal-case text-slate-500">— tick runs to compare them side by side; every run keeps an immutable config snapshot</span>
          </h2>
          <button onClick={() => { void fetchRuns(); void fetchDatasets() }}
            className="flex items-center gap-2 px-3 py-1.5 rounded-lg border border-slate-700 hover:border-slate-500 text-slate-300 text-xs">
            <RefreshCw className="w-3.5 h-3.5" /> Refresh
          </button>
        </div>
        {labRuns.length === 0
          ? <p className="text-slate-500 text-sm">No lab runs yet — configure and run your first experiment above, or load a seed template.</p>
          : (
            <div className="overflow-x-auto">
              <table className="w-full text-xs">
                <thead>
                  <tr className="text-slate-500 border-b border-slate-700 text-left">
                    <th className="py-2 pr-2 font-medium">cmp</th>
                    <th className="py-2 pr-2 font-medium">run</th>
                    <th className="py-2 pr-2 font-medium">family</th>
                    <th className="py-2 pr-2 font-medium">dataset</th>
                    <th className="py-2 pr-2 font-medium">created</th>
                    <th className="py-2 pr-2 font-medium">status</th>
                    <th className="py-2 pr-2 font-medium">det.</th>
                    <th className="py-2 pr-2 font-medium">verdict</th>
                  </tr>
                </thead>
                <tbody>
                  {labRuns.map(r => {
                    const stCls = r.status === 'done' ? 'text-emerald-300' : r.status === 'failed' ? 'text-red-300' : 'text-amber-300'
                    return (
                      <tr key={r.run_id} className="border-b border-slate-800 hover:bg-slate-700/30 cursor-pointer"
                          onClick={() => { void selectRun(r) }}>
                        <td className="py-2 pr-2" onClick={e => e.stopPropagation()}>
                          <input type="checkbox" checked={compareIds.includes(r.run_id)}
                            onChange={e => setCompareIds(prev => e.target.checked ? [...prev, r.run_id] : prev.filter(x => x !== r.run_id))} />
                        </td>
                        <td className="py-2 pr-2 font-mono text-[11px] text-cyan-300">{r.run_id}</td>
                        <td className="py-2 pr-2 text-slate-300">{(r.family_label ?? r.family ?? '').replace('Lab — ', '')}</td>
                        <td className="py-2 pr-2 text-slate-400">{r.dataset_name}</td>
                        <td className="py-2 pr-2 text-slate-400">{r.created_at?.slice(0, 19).replace('T', ' ')}</td>
                        <td className={`py-2 pr-2 ${stCls}`}>{r.status}{r.stage ? ` — ${r.stage}` : ''}</td>
                        <td className="py-2 pr-2 text-slate-400">{r.deterministic === true ? '✓' : r.deterministic === false ? '✗' : '—'}</td>
                        <td className="py-2 pr-2">{r.status === 'done' ? <VerdictChip verdict={r.verdict} /> : r.error ? <span className="text-red-300 text-[11px]" title={r.error}>{r.error.slice(0, 60)}</span> : '—'}</td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          )}

        {compareRows.length >= 2 && (
          <div className="pt-2">
            <h3 className="text-xs font-bold text-slate-400 uppercase tracking-wider mb-2">Run comparison ({compareRows.length} runs)</h3>
            <div className="overflow-x-auto">
              <table className="w-full text-xs">
                <thead>
                  <tr className="text-slate-500 border-b border-slate-700 text-left">
                    <th className="py-2 pr-2 font-medium">run</th>
                    <th className="py-2 pr-2 font-medium">family / variants</th>
                    <th className="py-2 pr-2 font-medium">dataset</th>
                    <th className="py-2 pr-2 font-medium">events</th>
                    <th className="py-2 pr-2 font-medium">OOS exp (R)</th>
                    <th className="py-2 pr-2 font-medium">OOS PF</th>
                    <th className="py-2 pr-2 font-medium">evidence</th>
                    <th className="py-2 pr-2 font-medium">verdict</th>
                  </tr>
                </thead>
                <tbody>
                  {compareRows.map(r => {
                    const ev = (r.comparison_table ?? []).reduce((acc: number, row: any) => Math.max(acc, row.independent_events_all ?? 0), 0)
                    const best = (r.comparison_table ?? []).find((row: any) => row.oos_expectancy_R !== null) ?? {}
                    return (
                      <tr key={r.run_id} className="border-b border-slate-800">
                        <td className="py-2 pr-2 font-mono text-[11px] text-cyan-300">{r.run_id.slice(0, 28)}</td>
                        <td className="py-2 pr-2 text-slate-300">
                          {(r.family_label ?? '').replace('Lab — ', '')}
                          <span className="text-slate-500"> · {(r.comparison_table ?? []).length} variants</span>
                        </td>
                        <td className="py-2 pr-2 text-slate-400">{r.dataset_name}</td>
                        <td className="py-2 pr-2 text-slate-300">{ev || '—'}</td>
                        <td className="py-2 pr-2 text-cyan-200">{R(best.oos_expectancy_R, 3)}</td>
                        <td className="py-2 pr-2 text-slate-300">{R(best.oos_pf, 3)}</td>
                        <td className="py-2 pr-2 text-slate-400">{best.evidence_quality ?? '—'}</td>
                        <td className="py-2 pr-2"><VerdictChip verdict={r.verdict} /></td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
            <p className="text-[11px] text-slate-500 mt-1.5">
              Rows show the headline variant per run; events are INDEPENDENT event dates (overlapping parameter variants read the same observations — never summed).
              Do not rank by profit factor alone: read OOS expectancy, drawdown, cost sensitivity and the verdict together.
            </p>
          </div>
        )}
      </div>

      {/* ── 5. selected run detail ───────────────────────────────────────── */}
      {selected && (() => {
        const res = (selected as any).results
        const table = res?.comparison_table ?? selected.comparison_table ?? []
        const isLiquidityStudy = selected.family === 'gold_liquidity_comparison'
          || res?.meta?.family === 'gold_liquidity_comparison'
        const isGoldLiquidityTradingV3 = selected.family === 'gold_liquidity_trading_v3'
          || res?.meta?.family === 'gold_liquidity_trading_v3'
        return (
          <div className="bg-slate-800 border border-slate-700 rounded-xl p-5 space-y-4">
            <div className="flex items-start justify-between gap-4 flex-wrap">
              <div>
                <h2 className="text-sm font-bold text-slate-300 uppercase tracking-wider flex items-center gap-2">
                  <FileText className="w-4 h-4" /> {res?.meta?.experiment_name ?? selected.family_label ?? 'Run'} · {selected.run_id}
                </h2>
                <p className="text-xs text-slate-400 mt-1">
                  dataset <b className="text-slate-200">{selected.dataset_name}</b> ({selected.symbol})
                  · {selected.duration_s != null ? `${selected.duration_s}s` : selected.status}
                  {selected.config_fingerprint && <> · config <span className="font-mono text-[10px] text-slate-400">{String(selected.config_fingerprint).slice(0, 12)}…</span></>}
                  {res?.dataset?.fingerprint && <> · data <span className="font-mono text-[10px] text-slate-400">{String(res.dataset.fingerprint).slice(0, 12)}…</span></>}
                  {res?.rerun_verification?.deterministic != null && (
                    <> · determinism: <b className={res.rerun_verification.deterministic ? 'text-emerald-300' : 'text-red-300'}>
                      {res.rerun_verification.deterministic ? 'verified (full second pass identical)' : 'FAILED'}</b></>
                  )}
                </p>
              </div>
              <div className="flex gap-2 flex-wrap">
                <VerdictChip verdict={selected.verdict} />
                <button onClick={toggleReport} disabled={reportLoading}
                  className="flex items-center gap-2 px-3 py-1.5 rounded-lg border border-slate-600 hover:border-cyan-500 text-slate-300 text-xs">
                  <FileText className="w-3.5 h-3.5" /> {reportLoading ? 'Loading report…' : showReport ? 'Hide report' : 'View report'}
                </button>
                <button onClick={copyRunReport} disabled={reportLoading}
                  className="flex items-center gap-2 px-3 py-1.5 rounded-lg border border-slate-600 hover:border-cyan-500 text-slate-300 text-xs disabled:opacity-50">
                  <Copy className="w-3.5 h-3.5" /> Copy report
                </button>
                <button onClick={downloadRunReport} disabled={reportLoading}
                  className="flex items-center gap-2 px-3 py-1.5 rounded-lg border border-slate-600 hover:border-cyan-500 text-slate-300 text-xs disabled:opacity-50">
                  <Download className="w-3.5 h-3.5" /> Download report
                </button>
                <a href={`/api/research-lab/runs/${selected.run_id}?full=true`} target="_blank" rel="noreferrer"
                  className="flex items-center gap-2 px-3 py-1.5 rounded-lg border border-slate-600 hover:border-cyan-500 text-slate-300 text-xs">
                  <Info className="w-3.5 h-3.5" /> Raw JSON
                </a>
                {(isLiquidityStudy || isGoldLiquidityTradingV3) && res?.event_records?.api && (
                  <a href={`${res.event_records.api}?offset=0&limit=1000`} target="_blank" rel="noreferrer"
                    className="flex items-center gap-2 px-3 py-1.5 rounded-lg border border-slate-600 hover:border-cyan-500 text-slate-300 text-xs">
                    <Info className="w-3.5 h-3.5" /> Trade legs ({Number(res.event_records.count).toLocaleString()})
                  </a>
                )}
                {isGoldLiquidityTradingV3 && res?.event_records?.api && (
                  <a href={`${res.event_records.api}/file`}
                    className="flex items-center gap-2 px-3 py-1.5 rounded-lg border border-slate-600 hover:border-cyan-500 text-slate-300 text-xs">
                    <Download className="w-3.5 h-3.5" /> Download trade legs (.gz)
                  </a>
                )}
                {isGoldLiquidityTradingV3 && res?.signal_records?.api && (
                  <a href={`${res.signal_records.api}?offset=0&limit=1000`} target="_blank" rel="noreferrer"
                    className="flex items-center gap-2 px-3 py-1.5 rounded-lg border border-slate-600 hover:border-cyan-500 text-slate-300 text-xs">
                    <Info className="w-3.5 h-3.5" /> Breakout events ({Number(res.signal_records.count).toLocaleString()})
                  </a>
                )}
              </div>
            </div>
            {reportActionMessage && <p role="status" className="text-xs text-emerald-300">{reportActionMessage}</p>}
            {reportActionError && <p role="alert" className="text-xs text-red-300">{reportActionError}</p>}

            {selected.status === 'failed' && (
              <div className="bg-red-900/30 border border-red-700 text-red-300 rounded-lg px-4 py-3 text-sm whitespace-pre-wrap">
                {selected.error}
              </div>
            )}
            {selected.status === 'running' && (
              <div className="flex items-center gap-2 text-amber-300 text-sm">
                <Loader2 className="w-4 h-4 animate-spin" /> {selected.stage ?? 'running…'}
              </div>
            )}

            {selected.verdict?.rationale && (
              <p className="text-xs text-slate-400 border-l-2 border-slate-600 pl-3">{selected.verdict.rationale}</p>
            )}

            {isLiquidityStudy && res?.categories && (
              <LiquidityStudyResults result={res} run={selected} />
            )}

            {isGoldLiquidityTradingV3 && res?.by_level_type && (
              <GoldLiquidityTradingV3Results result={res} run={selected} />
            )}

            {!isLiquidityStudy && !isGoldLiquidityTradingV3 && table.length > 0 && (
              <div className="overflow-x-auto">
                <table className="w-full text-xs">
                  <thead>
                    <tr className="text-slate-500 border-b border-slate-700 text-left">
                      <th className="py-2 pr-2 font-medium">experiment</th>
                      <th className="py-2 pr-2 font-medium">mult</th>
                      <th className="py-2 pr-2 font-medium">events (all)</th>
                      <th className="py-2 pr-2 font-medium">events (OOS)</th>
                      <th className="py-2 pr-2 font-medium">OOS exp (R)</th>
                      <th className="py-2 pr-2 font-medium">OOS PF</th>
                      <th className="py-2 pr-2 font-medium">OOS maxDD</th>
                      <th className="py-2 pr-2 font-medium">OOS p</th>
                      <th className="py-2 pr-2 font-medium">cost Δ (R)</th>
                      <th className="py-2 pr-2 font-medium">evidence</th>
                    </tr>
                  </thead>
                  <tbody>
                    {table.map((row: any, i: number) => (
                      <tr key={row.key ?? i} className="border-b border-slate-800">
                        <td className="py-2 pr-2 text-slate-200">{row.experiment}</td>
                        <td className="py-2 pr-2 text-slate-400">{row.multiplier != null ? `×${row.multiplier}` : '—'}</td>
                        <td className="py-2 pr-2 text-slate-300">{row.independent_events_all ?? '—'}</td>
                        <td className="py-2 pr-2 text-slate-300">{row.independent_events_oos ?? '—'}</td>
                        <td className={`py-2 pr-2 ${row.oos_expectancy_R > 0 ? 'text-emerald-300' : 'text-red-300'}`}>{R(row.oos_expectancy_R, 3)}</td>
                        <td className="py-2 pr-2 text-slate-300">{R(row.oos_pf, 3)}</td>
                        <td className="py-2 pr-2 text-slate-300">{R(row.oos_max_dd_R, 2)}</td>
                        <td className="py-2 pr-2 text-slate-400">{R(row.oos_p, 4)}</td>
                        <td className="py-2 pr-2 text-slate-400">{R(row.cost_sensitivity_R, 3)}</td>
                        <td className="py-2 pr-2 text-slate-400">{row.evidence_quality ?? '—'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}

            {res?.zones_summary && (
              <details className="border border-slate-700 rounded-lg px-3 py-2">
                <summary className="text-xs font-semibold text-slate-400 uppercase tracking-wider cursor-pointer select-none">
                  zones detected ({res.zones_summary.total} on {res.zones_summary.zone_timeframe},
                  entries on {res.zones_summary.entry_timeframe})
                </summary>
                <div className="pt-3"><PrettyValue v={res.zones_summary} /></div>
              </details>
            )}

            {showReport && (
              <div className="bg-slate-900/70 border border-slate-700 rounded-lg p-5">
                {report && reportRunId === selected.run_id
                  ? <MiniMarkdown markdown={report} />
                  : <p className="text-slate-500 text-sm flex items-center gap-2"><Loader2 className="w-4 h-4 animate-spin" /> Loading report…</p>}
              </div>
            )}

            {!isLiquidityStudy && res?.answers && (
              <details className="border border-slate-700 rounded-lg px-3 py-2">
                <summary className="text-xs font-semibold text-slate-400 uppercase tracking-wider cursor-pointer select-none">study answers (per-variant detail)</summary>
                <div className="pt-3 space-y-3">
                  {Object.entries(res.answers as Record<string, any>).map(([k, v]) => (
                    <details key={k} className="bg-slate-900/60 rounded-lg px-3 py-2">
                      <summary className="text-xs text-slate-300 cursor-pointer">{k.replace(/_/g, ' ')}</summary>
                      <div className="pt-2"><PrettyValue v={v} /></div>
                    </details>
                  ))}
                </div>
              </details>
            )}

            {!isLiquidityStudy && res?.methodology && (
              <details className="border border-slate-700 rounded-lg px-3 py-2">
                <summary className="text-xs font-semibold text-slate-400 uppercase tracking-wider cursor-pointer select-none">methodology + OOS exposure</summary>
                <div className="pt-3"><PrettyValue v={res.methodology} /></div>
              </details>
            )}
          </div>
        )
      })()}

      {/* ── 6. indicator reference ───────────────────────────────────────── */}
      {indicatorDocs.length > 0 && (
        <details className="bg-slate-800 border border-slate-700 rounded-xl px-5 py-3">
          <summary className="text-sm font-bold text-slate-300 uppercase tracking-wider cursor-pointer select-none flex items-center gap-2">
            <Info className="w-4 h-4" /> Indicator & condition library ({indicatorDocs.length} causal indicators)
          </summary>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-x-6 gap-y-1.5 pt-3 text-xs text-slate-400">
            {indicatorDocs.map(d => (
              <p key={d.name}>
                <b className="text-slate-200 font-mono">{d.name}</b>
                {Object.keys(d.params ?? {}).length > 0 && <span className="text-slate-500"> ({Object.keys(d.params).join(', ')})</span>}
                {' — '}{d.doc}
              </p>
            ))}
            <p className="md:col-span-2 text-slate-500">Raw price series usable in conditions: {rawSeries.join(', ')}. All series have causal timestamps; decisions read completed bars and orders enter at the next bar's open — no same-bar future information anywhere in the engine.</p>
          </div>
        </details>
      )}
    </div>
  )
}
