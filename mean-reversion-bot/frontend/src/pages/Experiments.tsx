/**
 * pages/Experiments.tsx
 * ─────────────────────────────────────────────────────────────────────────────
 * Experiments Lab — self-service research page.
 * ─────────────────────────────────────────────────────────────────────────────
 * Straty-selectable research lab. Three predeclared families run from here
 * against any M1 dataset imported in the CSV Data Library:
 *   • orb                — the five predeclared Opening-Range-Breakout
 *                          experiments (S1..S5) from
 *                          backend/tests/ger40_orb_research.py
 *   • tsm                — Time-Series Momentum, Chan Chapter 6
 *                          (backend/tests/ger40_time_series_momentum.py)
 *   • intraday_momentum  — Intraday / News-Driven Momentum
 *                          (backend/tests/ger40_intraday_momentum.py)
 *
 * Each family gets its own frozen design, head-to-head comparison, cost
 * sensitivity, cohort splits and full report.
 *
 * Everything is runnable from this page: pick a family → pick a dataset →
 * Run → read results. Research only — nothing here trades.
 * ─────────────────────────────────────────────────────────────────────────────
 */
import React, { useCallback, useEffect, useRef, useState } from 'react'
import { Beaker, Play, RefreshCw, FileText, XCircle, CheckCircle2, Loader2, Info } from 'lucide-react'
import { api } from '../api/client'
import MiniMarkdown from '../components/MiniMarkdown'
import LabBuilder from '../components/lab/LabBuilder'
import MasterRerunPanel from '../components/lab/MasterRerunPanel'

interface ComparisonRow {
  experiment: string
  independent_events_all: number | null
  independent_events_oos: number | null
  oos_expectancy_R: number | null
  oos_pf: number | null
  oos_max_dd_R: number | null
  cost_sensitivity_R: number | null
  all_expectancy_R: number | null
  evidence_quality: string
  // family-specific optional enrichments (rendered in the notes cell)
  lookback?: number | null
  holding?: number | null
  accounting?: string | null
  oos_p?: number | null
  oos_mean_pts?: number | null
}
type FamilyKey = 'orb' | 'tsm' | 'intraday_momentum'

const FAMILY_OPTIONS: { key: FamilyKey; label: string; blurb: string }[] = [
  {
    key: 'orb',
    label: 'Opening-Range Breakout (S1–S5)',
    blurb: 'The five predeclared ORB experiments: baseline, liquidity-sweep, VWAP, value-area and exhaustion variants.',
  },
  {
    key: 'tsm',
    label: 'Time-Series Momentum (Chan ch.6)',
    blurb: 'Do past 5–250-day GER40 returns predict future 1–60-day returns? Correlation matrix + frozen B1..B7 strategy + risk normalization.',
  },
  {
    key: 'intraday_momentum',
    label: 'Intraday / News-Driven Momentum',
    blurb: 'Do unusually strong intraday moves continue? Morning drives + 15-min ignitions over 30/60/120-min and EOD horizons; scheduled-news proxy split.',
  },
]

const FAMILY_WHAT_RUNS: Record<FamilyKey, string[]> = {
  orb: [
    'S1 ORB baseline (control)',
    'S2 liquidity sweep continuation / reversal',
    'S3 VWAP rejection continuation / reversal',
    'S4 volume-profile continuation / reversal',
    'S5 volatility exhaustion momentum / reversal',
  ],
  tsm: [
    'A: 7 lookbacks × 6 horizons correlation matrix (non-overlapping + rolling)',
    'B: B1..B7 single-position strategies',
    'B: B1..B7 staggered-cohort strategies (Chan-style)',
    'C: risk normalization (equal / inverse-vol / capped)',
    'Diagnostics: Hurst, variance ratio, block-bootstrap',
  ],
  intraday_momentum: [
    'IM_A: 09:45 morning-drive continuation (4 horizons)',
    'IM_B: 15-min ignition grid 10:00–16:30 (4 horizons)',
    'Volatility-expansion measurement',
    'Scheduled-news proxy split (14:00–16:30 Berlin)',
    'Threshold sensitivity (descriptive only)',
  ],
}

const VERDICT_STYLES: Record<string, { cls: string; icon: React.ReactNode }> = {
  promising: { cls: 'text-emerald-300 bg-emerald-900/30 border-emerald-700', icon: <CheckCircle2 className="w-4 h-4" /> },
  interesting_statistical_signal: { cls: 'text-amber-300 bg-amber-900/30 border-amber-700', icon: <Info className="w-4 h-4" /> },
  no_meaningful_evidence: { cls: 'text-red-300 bg-red-900/30 border-red-700', icon: <XCircle className="w-4 h-4" /> },
  inconclusive: { cls: 'text-slate-300 bg-slate-800/60 border-slate-600', icon: <Info className="w-4 h-4" /> },
}
interface RunRow {
  run_id: string
  status: string
  stage?: string | null
  is_baseline?: boolean
  family?: FamilyKey
  family_label?: string
  verdict?: { outcome?: string; rationale?: string } | null
  symbol?: string
  dataset_name?: string
  dataset?: any
  m1_unique_bars?: number
  m1_span?: string[]
  m1_duplicate_timestamps_removed?: number
  created_at?: string
  duration_s?: number | null
  deterministic?: boolean | null
  comparison_table?: ComparisonRow[]
  answers?: Record<string, any>
  error?: string
}

const EXPERIMENT_NOTES: Record<string, string> = {
  S1_baseline: 'S1 — ORB baseline (control): first M1 close beyond the buffered 09:00–09:15 Berlin opening range.',
  S2_liquidity_continuation: 'S2-A — sweep continuation: breakout continuation filtered by liquidity-sweep context (continuation vs reversal kept separate).',
  S2_liquidity_reversal: 'S2-B — failed-breakout reversal: fade the break after a sweep + rejection.',
  S3_vwap_continuation: 'S3-A — session-VWAP rejection continuation.',
  S3_vwap_reversal: 'S3-B — session-VWAP cross reversal.',
  S3_vwap_or_anchored_continuation: "S3-A' — OR-anchored VWAP rejection continuation.",
  S3_vwap_or_anchored_reversal: "S3-B' — OR-anchored VWAP cross reversal.",
  S4_volume_profile_continuation: 'S4-A — value-area breakout continuation.',
  S4_volume_profile_reversal: 'S4-B — value-area rejection reversal.',
  S5_momentum_continuation: 'S5-A — momentum continuation (non-exhausted).',
  S5_exhaustion_reversal: 'S5-B — volatility-exhaustion reversal.',
}

function R(x: number | null | undefined, digits = 2): string {
  return x === null || x === undefined ? '—' : x.toFixed(digits)
}

function qualityChip(q: string): { label: string; cls: string } {
  if (q.startsWith('consistent POSITIVE')) return { label: 'consistent POSITIVE', cls: 'text-emerald-300 bg-emerald-900/30 border-emerald-700' }
  if (q.startsWith('consistent NEGATIVE')) return { label: 'consistent NEGATIVE', cls: 'text-red-300 bg-red-900/30 border-red-700' }
  if (q.includes('insufficient')) return { label: 'insufficient sample', cls: 'text-amber-300 bg-amber-900/30 border-amber-700' }
  return { label: q, cls: 'text-slate-300 bg-slate-800 border-slate-600' }
}

/** Compact recursive renderer for the momentum families' answer payloads
 *  (nested dicts/arrays of scalars; depth-capped so cards stay readable). */
function PrettyValue({ v, depth = 0 }: { v: any; depth?: number }) {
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
    if (v.length <= 6 && v.every(x => x === null || typeof x !== 'object')) return <span className="text-slate-300">{v.map(x => (x === null ? '—' : String(x))).join(', ')}</span>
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

function answerTitle(k: string): string {
  const m = k.match(/^(\d+)_(.+)$/)
  if (m) return `${m[1]} · ${m[2].replace(/_/g, ' ')}`
  return k.replace(/_/g, ' ')
}

function LegacyStudiesLab() {
  const [datasets, setDatasets] = useState<any[]>([])
  const [runs, setRuns] = useState<RunRow[]>([])
  const [datasetId, setDatasetId] = useState('')
  const [family, setFamily] = useState<FamilyKey>('orb')
  const [determinism, setDeterminism] = useState(true)
  const [selected, setSelected] = useState<RunRow | null>(null)
  const [report, setReport] = useState<string | null>(null)
  const [showReport, setShowReport] = useState(false)
  const [notice, setNotice] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [starting, setStarting] = useState(false)
  const pollRef = useRef<ReturnType<typeof setInterval> | null>(null)

  const fetchDatasets = useCallback(async () => {
    try {
      const data = await api.get('/api/csv-data/datasets?limit=200') as any
      const m1 = (data.datasets || []).filter((d: any) => d.timeframe === 60)
      setDatasets(m1)
      if (!datasetId && m1.length) setDatasetId(m1[0].id)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load datasets')
    }
  }, [])

  const fetchRuns = useCallback(async () => {
    try {
      const data = await api.get('/api/orb-research/runs') as any
      setRuns(data.runs || [])
      return data.runs as RunRow[]
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load runs')
      return []
    }
  }, [])

  useEffect(() => {
    window.setTimeout(() => { void fetchDatasets(); void fetchRuns() }, 0)
    return () => { if (pollRef.current) clearInterval(pollRef.current) }
  }, [])

  // poll while a run is in progress
  const startPolling = useCallback(() => {
    if (pollRef.current) return
    pollRef.current = setInterval(async () => {
      const fresh = await fetchRuns()
      const active = fresh.find(r => r.status === 'running')
      if (!active && pollRef.current) {
        clearInterval(pollRef.current)
        pollRef.current = null
        const done = fresh.find(r => r.status === 'done')
        if (done) {
          setSelected(done)
          setNotice(`Run ${done.run_id} finished in ${done.duration_s ?? '?'}s — results shown below.`)
        } else {
          setNotice(null)
        }
      }
    }, 2500)
  }, [fetchRuns])

  useEffect(() => {
    if (runs.some(r => r.status === 'running')) startPolling()
  }, [runs, startPolling])

  const startRun = async () => {
    setError(null); setNotice(null); setShowReport(false); setReport(null)
    if (!datasetId) { setError('Pick an M1 dataset first (upload one in CSV Data if the list is empty).'); return }
    setStarting(true)
    try {
      const run = await api.post('/api/orb-research/runs', { dataset_id: datasetId, determinism_check: determinism, family }) as any
      const famLabel = FAMILY_OPTIONS.find(f => f.key === family)?.label ?? family
      setNotice(`Run ${run.run_id} started — ${famLabel} on ${run.m1_unique_bars?.toLocaleString()} M1 candles. This takes 2–5 minutes depending on the family; this page updates itself.`)
      await fetchRuns()
      startPolling()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to start the run')
    } finally {
      setStarting(false)
    }
  }

  const toggleReport = async (run: RunRow) => {
    setShowReport(v => !v)
    if (!report) {
      try {
        const fam = run.family || 'orb'
        const data = await api.get(`/api/orb-research/runs/${run.run_id}/report?family=${fam}`) as any
        setReport(data.report_md)
      } catch {
        setReport(null)
      }
    }
  }

  const selectRun = (r: RunRow) => {
    setSelected(r); setReport(null); setShowReport(false); setError(null); setNotice(null)
  }

  const inputCls = 'bg-slate-900 border border-slate-700 rounded-lg px-3 py-2 text-sm text-slate-200 w-full focus:outline-none focus:border-cyan-500'
  const labelCls = 'block text-xs font-semibold text-slate-400 uppercase tracking-wider mb-1.5'
  const chipCls = 'inline-flex items-center px-2 py-0.5 rounded-full text-[11px] border'

  const activeRun = runs.find(r => r.status === 'running')

  return (
    <div className="p-6 space-y-6 max-w-7xl mx-auto">
      {/* Header */}
      <div className="flex items-start justify-between gap-4 flex-wrap">
        <div>
          <h1 className="text-2xl font-bold text-white flex items-center gap-2">
            <Beaker className="text-cyan-400" /> Experiments Lab
          </h1>
          <p className="text-slate-400 text-sm mt-1 max-w-3xl">
            Three predeclared research families run end-to-end on any M1 dataset you imported in
            <span className="text-slate-300"> CSV Data</span> — Opening-Range Breakout (S1–S5),
            interday Time-Series Momentum (Chan ch.&nbsp;6) and Intraday / News-Driven Momentum.
            Each family keeps its frozen design, costs and statistical machinery for every run, so
            results are comparable. Research only: no orders are placed.
          </p>
        </div>
        <button onClick={() => { void fetchRuns(); void fetchDatasets() }}
          className="flex items-center gap-2 px-3 py-2 rounded-lg border border-slate-700 hover:border-slate-500 text-slate-300 text-sm">
          <RefreshCw className="w-4 h-4" /> Refresh
        </button>
      </div>

      {notice && <div className="bg-emerald-900/30 border border-emerald-700 text-emerald-300 rounded-lg px-4 py-3 text-sm">{notice}</div>}
      {error && <div className="bg-red-900/30 border border-red-700 text-red-300 rounded-lg px-4 py-3 text-sm">{error}</div>}

      {/* Runners */}
      <div className="bg-slate-800 border border-slate-700 rounded-xl p-5">
        <h2 className="text-sm font-bold text-slate-300 uppercase tracking-wider mb-4 flex items-center gap-2">
          <Play className="w-4 h-4" /> Run a strategy experiment
        </h2>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4 mb-4">
          <div>
            <label className={labelCls}>Strategy family to test</label>
            <select className={inputCls} value={family} onChange={e => setFamily(e.target.value as FamilyKey)}
              disabled={!!activeRun || starting}>
              {FAMILY_OPTIONS.map(f => <option key={f.key} value={f.key}>{f.label}</option>)}
            </select>
            <p className="text-[11px] text-slate-500 mt-1.5">{FAMILY_OPTIONS.find(f => f.key === family)?.blurb}</p>
          </div>
          <div className="md:col-span-1">
            <label className={labelCls}>Momentum families: pinned data feed</label>
            <div className="text-xs text-slate-400 bg-slate-900/60 border border-slate-700 rounded-lg px-3 py-2 leading-relaxed">
              Time-Series Momentum and Intraday Momentum accept <b className="text-slate-200">only the Dukascopy
              DEUIDXEUR M1 bid export</b> (no Deriv data, never mixed feeds). The ORB family accepts any M1
              dataset, but must still be the same symbol across compared runs.
            </div>
          </div>
        </div>
        <div className="grid grid-cols-1 md:grid-cols-3 gap-4 items-end">
          <div>
            <label className={labelCls}>M1 dataset to test on</label>
            <select className={inputCls} value={datasetId} onChange={e => setDatasetId(e.target.value)}
              disabled={!!activeRun || starting}>
              {datasets.length === 0 && <option value="">No M1 datasets yet</option>}
              {datasets.map(d => (
                <option key={d.id} value={d.id}>
                  {d.name} — {d.symbol} · {d.row_count.toLocaleString()} bars · {String(d.first_ts).slice(0, 10)} → {String(d.last_ts).slice(0, 10)}
                </option>
              ))}
            </select>
          </div>
          <div className="flex items-center gap-2 pb-1">
            <input id="determinism" type="checkbox" checked={determinism} disabled={!!activeRun || starting}
              onChange={e => setDeterminism(e.target.checked)} className="accent-cyan-500" />
            <label htmlFor="determinism" className="text-sm text-slate-300">Determinism check <span className="text-slate-500 text-xs">(run twice, compare)</span></label>
          </div>
          <button onClick={startRun} disabled={!!activeRun || starting || !datasetId}
            className={`flex items-center justify-center gap-2 px-5 py-2.5 rounded-lg font-semibold transition-all ${
              activeRun || starting || !datasetId
                ? 'bg-slate-700 text-slate-500 cursor-not-allowed'
                : 'bg-cyan-500 hover:bg-cyan-400 text-slate-900 shadow-lg shadow-cyan-500/20'}`}>
            {starting ? <Loader2 className="w-4 h-4 animate-spin" /> : <Play className="w-4 h-4" />}
            {activeRun ? 'Run in progress…' : `Run (${FAMILY_OPTIONS.find(f => f.key === family)?.label.split(' (')[0]})`}
          </button>
        </div>

        {activeRun && (
          <div className="mt-4 bg-slate-900/70 border border-slate-700 rounded-lg px-4 py-3 flex items-center gap-3">
            <Loader2 className="w-4 h-4 text-cyan-400 animate-spin flex-shrink-0" />
            <div className="text-sm text-slate-300">
              <span className="font-semibold text-cyan-300">{activeRun.run_id}</span>{' '}
              <span className="text-slate-500">({activeRun.family_label || family})</span> — {activeRun.stage || 'working…'}
              <div className="text-xs text-slate-500 mt-0.5">
                {activeRun.m1_unique_bars?.toLocaleString()} M1 bars loaded · typically 2–5 minutes total. Nothing else to do — this page updates itself.
              </div>
            </div>
          </div>
        )}

        {/* What runs */}
        <div className="mt-4 grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-2">
          {FAMILY_WHAT_RUNS[family].map(s => (
            <div key={s} className="text-xs text-slate-400 bg-slate-900/60 border border-slate-700 rounded-lg px-3 py-2">{s}</div>
          ))}
        </div>
      </div>

      {/* Run history */}
      <div className="bg-slate-800 border border-slate-700 rounded-xl p-5">
        <h2 className="text-sm font-bold text-slate-300 uppercase tracking-wider mb-4">Runs ({runs.length})</h2>
        {runs.length === 0 ? <p className="text-slate-500 text-sm">No runs yet.</p> : (
          <table className="w-full text-sm text-left">
            <thead>
              <tr className="text-slate-400 border-b border-slate-700">
                <th className="py-2 pr-4">Run</th><th className="py-2 pr-4">Family</th><th className="py-2 pr-4">Data</th><th className="py-2 pr-4">Status</th>
                <th className="py-2 pr-4">Started</th><th className="py-2 pr-4">Took</th><th className="py-2 pr-4">Deterministic</th><th className="py-2 pr-4"></th>
              </tr>
            </thead>
            <tbody>
              {runs.map(r => (
                <tr key={r.run_id} className="border-b border-slate-800 text-slate-300">
                  <td className="py-2.5 pr-4 font-mono text-xs">
                    {r.run_id}
                    {r.is_baseline && <span className={`${chipCls} ml-2 text-slate-400 bg-slate-800 border-slate-600`}>baseline</span>}
                  </td>
                  <td className="py-2.5 pr-4 text-xs text-slate-400">{r.family_label || r.family || 'orb'}</td>
                  <td className="py-2.5 pr-4 text-xs">
                    {r.symbol} {r.m1_unique_bars ? `· ${r.m1_unique_bars.toLocaleString()} bars` : ''}
                    {r.m1_span ? <div className="text-slate-500">{String(r.m1_span[0]).slice(0, 10)} → {String(r.m1_span[1]).slice(0, 10)}</div> : null}
                  </td>
                  <td className="py-2.5 pr-4">
                    {r.status === 'done' && <span className={`${chipCls} text-emerald-300 bg-emerald-900/30 border-emerald-700`}><CheckCircle2 className="w-3 h-3 mr-1" />done</span>}
                    {r.status === 'running' && <span className={`${chipCls} text-cyan-300 bg-cyan-900/30 border-cyan-700`}><Loader2 className="w-3 h-3 mr-1 animate-spin" />running</span>}
                    {r.status === 'failed' && <span className={`${chipCls} text-red-300 bg-red-900/30 border-red-700`}><XCircle className="w-3 h-3 mr-1" />failed</span>}
                  </td>
                  <td className="py-2.5 pr-4 text-xs text-slate-400">{r.created_at ? new Date(r.created_at).toLocaleString() : '—'}</td>
                  <td className="py-2.5 pr-4 text-xs text-slate-400">{r.duration_s ? `${r.duration_s}s` : '—'}</td>
                  <td className="py-2.5 pr-4 text-xs text-slate-400">{r.deterministic == null ? '—' : r.deterministic ? 'yes ✓' : 'NO ✗'}</td>
                  <td className="py-2.5 pr-4 text-right">
                    {r.status !== 'running' &&
                      <button onClick={() => selectRun(r)} className="text-cyan-400 hover:text-cyan-300 text-xs font-semibold">view →</button>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      {/* Selected run results */}
      {selected && selected.comparison_table && (() => {
        const runFamily = (selected.family || 'orb') as FamilyKey
        const verdict = (selected.verdict ?? (selected.answers as any)?.verdict) as { outcome?: string; rationale?: string } | undefined
        const verdictStyle = verdict?.outcome ? (VERDICT_STYLES[verdict.outcome] ?? VERDICT_STYLES.inconclusive) : null
        return (
        <div className="bg-slate-800 border border-slate-700 rounded-xl p-5 space-y-6">
          <div>
            <h2 className="text-sm font-bold text-slate-300 uppercase tracking-wider mb-2">
              Results — {selected.run_id} <span className="text-slate-500 normal-case">({FAMILY_OPTIONS.find(f => f.key === runFamily)?.label ?? runFamily})</span>
            </h2>
            <p className="text-xs text-slate-500 mb-1">
              Data: {selected.dataset_name || selected.dataset?.name || '—'} · {selected.m1_unique_bars?.toLocaleString()} M1 bars
              {selected.m1_span ? ` · ${String(selected.m1_span[0]).slice(0, 10)} → ${String(selected.m1_span[1]).slice(0, 10)}` : ''}
              {selected.dataset?.source_filename ? ` · file: ${selected.dataset.source_filename}` : ''}
            </p>
            {verdict && verdictStyle && (
              <div className={`${verdictStyle.cls} border rounded-lg px-4 py-3 text-sm mt-2 flex items-start gap-2`}>
                <span className="mt-0.5 flex-shrink-0">{verdictStyle.icon}</span>
                <span>
                  <b className="uppercase tracking-wide">{verdict.outcome?.replace(/_/g, ' ')}.</b>{' '}
                  {verdict.rationale || ''}
                </span>
              </div>
            )}
            <details className="mt-2">
              <summary className="text-xs text-cyan-400 cursor-pointer">How to read these numbers</summary>
              <div className="mt-2 space-y-1.5 text-xs text-slate-400">
                <p><b className="text-slate-200">R</b> = reward/risk units: 1R = the risk between entry and stop. Expectancy is the average result per trade in R, <b className="text-slate-200">after modelled costs</b> (half-spread + 1-tick slippage per fill, commission unverified and excluded — true results are at least as bad).</p>
                {runFamily === 'orb' && <p><b className="text-slate-200">OOS</b> = out-of-sample: the last 25% of days the experiments never saw while being designed — the most honest column. n &lt; 10 OOS events is flagged "insufficient".</p>}
                {runFamily === 'tsm' && <p><b className="text-slate-200">TSM</b> rows: lookback/holding in trading days, "accounting" single-position (one position at a time) vs staggered-cohort (daily signal cohorts, exposure capped at one notional). Diminishing independent OOS blocks — treat small n cautiously.</p>}
                {runFamily === 'intraday_momentum' && <p><b className="text-slate-200">Intraday</b> rows: 1R = baseline 60-min sigma × √(horizon/60). Costs apply on entry AND exit. The <b className="text-slate-200">news split is a time-of-day proxy</b> — no historical calendar exists in this repo.</p>}
                <p><b className="text-slate-200">Profit factor</b> = gross profit / gross loss (&gt;1 is winning). <b className="text-slate-200">Max DD</b> = worst peak-to-valley equity drop in R.</p>
                <p><b className="text-slate-200">Evidence quality</b>: "consistent" means dev/validation/OOS agree in sign; "CI spans 0" means we cannot rule out zero edge; "insufficient" = too few trades to say anything.</p>
                <p className="text-amber-400/80">A negative OOS expectancy here means the experiment LOST money after costs on unseen data; none of these families licenses live trading on the strength of a single positive cell.</p>
              </div>
            </details>
          </div>

          {/* Comparison table */}
          <div className="overflow-x-auto">
            <table className="w-full text-sm text-left">
              <thead>
                <tr className="text-slate-400 border-b border-slate-700">
                  <th className="py-2 pr-4">Experiment</th>
                  <th className="py-2 pr-4">Events (all)</th>
                  <th className="py-2 pr-4">Events (OOS)</th>
                  <th className="py-2 pr-4">OOS expectancy R ↓</th>
                  <th className="py-2 pr-4">OOS profit factor</th>
                  <th className="py-2 pr-4">OOS max DD (R)</th>
                  <th className="py-2 pr-4">Cost sensitivity Δ (stress−opt, R)</th>
                  <th className="py-2 pr-4">Evidence quality</th>
                </tr>
              </thead>
              <tbody>
                {selected.comparison_table.map(row => {
                  const q = qualityChip(row.evidence_quality)
                  const exp = row.oos_expectancy_R
                  return (
                    <tr key={row.experiment} className="border-b border-slate-800">
                      <td className="py-2.5 pr-4">
                        <div className="text-slate-100 text-xs font-semibold">{row.experiment}</div>
                        <div className="text-[11px] text-slate-500 max-w-xs">
                          {runFamily === 'orb' && (EXPERIMENT_NOTES[row.experiment] || '')}
                          {runFamily === 'tsm' && row.lookback != null &&
                            `lookback ${row.lookback}d → holding ${row.holding}d · ${row.accounting === 'staggered_cohort' ? 'staggered cohorts' : 'single position'}`}
                          {runFamily === 'intraday_momentum' && row.oos_p != null &&
                            `OOS mean ${R(row.oos_mean_pts, 1)} pts · p = ${R(row.oos_p, 4)} (uncorrected)`}
                        </div>
                      </td>
                      <td className="py-2.5 pr-4 text-slate-300">{row.independent_events_all ?? '—'}</td>
                      <td className="py-2.5 pr-4 text-slate-300">{row.independent_events_oos ?? '—'}</td>
                      <td className={`py-2.5 pr-4 font-semibold ${exp == null ? 'text-slate-500' : exp > 0 ? 'text-emerald-400' : 'text-red-400'}`}>{R(exp, 3)}</td>
                      <td className={`py-2.5 pr-4 ${(row.oos_pf ?? 0) >= 1 ? 'text-emerald-400' : 'text-red-400'}`}>{R(row.oos_pf, 3)}</td>
                      <td className="py-2.5 pr-4 text-slate-300">{R(row.oos_max_dd_R)}</td>
                      <td className="py-2.5 pr-4 text-slate-300">{row.cost_sensitivity_R == null ? '—' : R(row.cost_sensitivity_R, 3)}</td>
                      <td className="py-2.5 pr-4"><span className={`${chipCls} ${q.cls}`}>{q.label}</span></td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>

          {/* Answers block — ORB family (predeclared S1..S5 questions) */}
          {selected.answers && runFamily === 'orb' && (
            <div>
              <h3 className="text-sm font-bold text-slate-300 uppercase tracking-wider mb-2">Headline answers (predeclared questions)</h3>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                <div className="bg-slate-900/60 border border-slate-700 rounded-lg p-3">
                  <div className="text-xs text-cyan-300 font-semibold mb-1">1 · ORB alone (S1), out-of-sample</div>
                  <div className="text-xs text-slate-400">
                    Expectancy {R(selected.answers['1_orb_alone']?.oos_expectancy_R, 3)} R ·
                    profit factor {R(selected.answers['1_orb_alone']?.oos_pf, 3)} ·
                    n = {selected.answers['1_orb_alone']?.oos_n ?? '—'} ·
                    95% CI [{R(selected.answers['1_orb_alone']?.oos_ci?.[0], 3)}, {R(selected.answers['1_orb_alone']?.oos_ci?.[1], 3)}]
                  </div>
                </div>
                <div className="bg-slate-900/60 border border-slate-700 rounded-lg p-3">
                  <div className="text-xs text-cyan-300 font-semibold mb-1">2 · Variants vs S1 baseline (OOS Δ in R)</div>
                  <table className="w-full text-xs text-slate-400">
                    <tbody>
                      {Object.entries(selected.answers['2_delta_vs_baseline_oos_R'] || {}).map(([k, v]: [string, any]) => (
                        <tr key={k}>
                          <td className="py-0.5 pr-2 font-mono text-[11px]">{k}</td>
                          <td className="py-0.5 pr-2">exp {R(v.oos_exp_R, 3)}</td>
                          <td className={`py-0.5 font-semibold ${(v.delta_vs_baseline_R ?? 0) > 0 ? 'text-emerald-400' : (v.delta_vs_baseline_R ?? 0) < 0 ? 'text-red-400' : 'text-slate-400'}`}>
                            Δ {v.delta_vs_baseline_R == null ? '—' : `${v.delta_vs_baseline_R > 0 ? '+' : ''}${v.delta_vs_baseline_R}`}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                <div className="bg-slate-900/60 border border-slate-700 rounded-lg p-3">
                  <div className="text-xs text-cyan-300 font-semibold mb-1">3 · Sign-consistent across cohorts</div>
                  <div className="text-xs text-slate-400">
                    {(selected.answers['3_sign_consistent_across_cohorts']?.positive || []).length > 0 &&
                      <div className="text-emerald-400">positive: {(selected.answers['3_sign_consistent_across_cohorts'].positive).join(', ')}</div>}
                    {(selected.answers['3_sign_consistent_across_cohorts']?.negative || []).length > 0 &&
                      <div className="text-red-400">negative: {(selected.answers['3_sign_consistent_across_cohorts'].negative).join(', ')}</div>}
                    {!(selected.answers['3_sign_consistent_across_cohorts']?.positive || []).length && !(selected.answers['3_sign_consistent_across_cohorts']?.negative || []).length &&
                      <div>none — no experiment is sign-consistent across dev/validation/OOS on this data</div>}
                  </div>
                </div>
                <div className="bg-slate-900/60 border border-slate-700 rounded-lg p-3">
                  <div className="text-xs text-cyan-300 font-semibold mb-1">5 · Most cost-robust</div>
                  <div className="text-xs text-slate-400">
                    {(() => {
                      const m = selected.answers['5_most_cost_robust']?.among_adequate_sample_rows ?? selected.answers['5_most_cost_robust']?.among_all
                      return m
                        ? <>{m.experiment} · stressed−optimistic = {R(m.delta_stressed_minus_optimistic_R, 3)} R · OOS n = {m.oos_events}</>
                        : 'not determinable on this data'
                    })()}
                  </div>
                </div>
                <div className="bg-slate-900/60 border border-slate-700 rounded-lg p-3 md:col-span-2">
                  <div className="text-xs text-cyan-300 font-semibold mb-1">6 · Profit concentration (top-1 / top-3 share of positive gross R)</div>
                  <div className="flex flex-wrap gap-2">
                    {Object.entries(selected.answers['6_concentration_top1_top3'] || {}).map(([k, v]: [string, any]) => (
                      <span key={k} className="chipCls text-slate-300 bg-slate-800 border-slate-600">
                        {k.split('_')[0]}: T1 {v.top1_share == null ? '—' : `${Math.round(v.top1_share * 100)}%`} · T3 {v.top3_share == null ? '—' : `${Math.round(v.top3_share * 100)}%`}
                      </span>
                    ))}
                  </div>
                </div>
              </div>
            </div>
          )}

          {/* Answers block — momentum families (generic predeclared questions) */}
          {selected.answers && runFamily !== 'orb' && (
            <div>
              <h3 className="text-sm font-bold text-slate-300 uppercase tracking-wider mb-2">Headline answers (predeclared questions)</h3>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                {Object.entries(selected.answers).filter(([k]) => k !== 'verdict').map(([k, v]: [string, any]) => (
                  <div key={k} className="bg-slate-900/60 border border-slate-700 rounded-lg p-3">
                    <div className="text-xs text-cyan-300 font-semibold mb-1.5">{answerTitle(k)}</div>
                    <PrettyValue v={v} />
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Full JSON + report */}
          <div className="flex flex-wrap gap-3">
            <button onClick={() => toggleReport(selected)}
              className="flex items-center gap-2 px-4 py-2 rounded-lg border border-slate-600 hover:border-cyan-500 text-slate-300 text-sm">
              <FileText className="w-4 h-4" /> {showReport ? 'Hide full report' : 'View full report (markdown)'}
            </button>
            <a href={`/api/orb-research/runs/${selected.run_id}?full=true&family=${runFamily}`}
               target="_blank" rel="noreferrer"
               className="flex items-center gap-2 px-4 py-2 rounded-lg border border-slate-600 hover:border-cyan-500 text-slate-300 text-sm">
              <Info className="w-4 h-4" /> Open raw results JSON
            </a>
          </div>
          {showReport && (
            <div className="bg-slate-900/70 border border-slate-700 rounded-lg p-5">
              {report
                ? <MiniMarkdown markdown={report} />
                : <p className="text-slate-500 text-sm flex items-center gap-2"><Loader2 className="w-4 h-4 animate-spin" /> Loading report…</p>}
            </div>
          )}
        </div>
        )
      })()}

      {/* Zone / design notes */}
      <div className="bg-slate-800 border border-slate-700 rounded-xl p-5">
        <h2 className="text-sm font-bold text-slate-300 uppercase tracking-wider mb-2 flex items-center gap-2"><Info className="w-4 h-4" /> Frozen designs (identical in every run of each family)</h2>
        <div className="grid grid-cols-1 md:grid-cols-3 gap-x-6 gap-y-1.5 text-xs text-slate-400">
          <p><b className="text-slate-200">ORB:</b> opening range <b className="text-slate-200">09:00–09:15 Europe/Berlin</b>, DST-aware; window to 12:00; EOD 17:30 Berlin.</p>
          <p>Breakout: first M1 close beyond buffered OR boundary (buffer 2 ticks = 0.02 index pts).</p>
          <p>Stop: broken boundary ± 2 ticks (reversals: beyond sweep extreme / rejection wick).</p>
          <p>Targets 1R / 1.5R / 2R — all reported, headline = 1.5R; never picked after the fact.</p>
          <p>Costs: half-spread + 1-tick slippage per fill, entry AND exit; spreads 0 / 2.5 / 8.8 / 12 / 15 pts; commission unverified (excluded, never zero).</p>
          <p>Splits: chronological 50 / 25 / 25 (dev / validation / OOS); max 1 trade/day/variant.</p>
          <p>M5 features (ATR / VWAP anchors) come from M5 resampled deterministically from your M1 file.</p>
          <p>S2–S5 thresholds are predeclared — nothing is optimised; negative results are reported as they are.</p>
          <p><b className="text-slate-200">TSM:</b> lookbacks 5–250 d × horizons 1–60 d, Bonferroni-corrected correlation matrix; frozen selection = max <b className="text-slate-200">validation</b> Sharpe among predeclared B1..B7 (staggered cohorts), OOS read once.</p>
          <p><b className="text-slate-200">TSM cohorts</b>: each daily signal opens its own holding-period cohort; exposure divided across active cohorts so it never exceeds one notional. Signals act at the <b className="text-slate-200">next day's</b> opening observation — never at the decision close.</p>
          <p><b className="text-slate-200">Intraday:</b> IM_A abnormal 09:45 morning drives (≥1.5× trailing 20-day median window return), IM_B 15-min ignitions (≥3× trailing 60-min sigma); horizons +30/+60/+120 min and EOD; significance read once per cell with Bonferroni α = 0.003125.</p>
          <p><b className="text-slate-200">News split caveat:</b> the scheduled-news "attribution" is a 14:00–16:30 Berlin time-of-day proxy — no historical economic calendar exists in this repo. Attach <span className="font-mono">economic_calendar.csv</span> for real attribution.</p>
          <p>Population note: results are for this dataset + symbol only; do not treat as live-system predictions.</p>
        </div>
      </div>
    </div>
  )
}

/* ── mode switch: frozen legacy studies vs the general research lab ─────────── */

type LabMode = 'legacy' | 'general'

export default function Experiments() {
  const [mode, setMode] = useState<LabMode>('general')
  const tabCls = (active: boolean) =>
    `px-4 py-2 rounded-t-lg text-sm border-b-2 transition-colors ${active
      ? 'border-cyan-400 text-cyan-300 font-semibold'
      : 'border-transparent text-slate-400 hover:text-slate-200'}`
  return (
    <div className="p-6 space-y-6 max-w-7xl mx-auto">
      <MasterRerunPanel />
      <div className="flex items-center gap-2 border-b border-slate-700">
        <button className={tabCls(mode === 'legacy')} onClick={() => setMode('legacy')}>
          Frozen legacy studies (ORB · TSM · Intraday)
        </button>
        <button className={tabCls(mode === 'general')} onClick={() => setMode('general')}>
          General research lab (gold study · any dataset/family)
        </button>
      </div>
      {mode === 'general' ? <LabBuilder /> : <LegacyStudiesLab />}
    </div>
  )
}
