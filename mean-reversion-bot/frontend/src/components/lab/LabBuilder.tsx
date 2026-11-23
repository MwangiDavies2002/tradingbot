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
import { Beaker, Play, RefreshCw, FileText, XCircle, CheckCircle2, Loader2, Info, Trash2, Save, FlaskConical, AlertTriangle } from 'lucide-react'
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

/* ── main component ─────────────────────────────────────────────────────────── */

export default function LabBuilder() {
  const [datasets, setDatasets] = useState<DatasetDesc[]>([])
  const [datasetId, setDatasetId] = useState('')
  const [batchIds, setBatchIds] = useState<string[]>([])
  const [families, setFamilies] = useState<FamilyInfo[]>([])
  const [familyKey, setFamilyKey] = useState('')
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
  const [showReport, setShowReport] = useState(false)
  const [notice, setNotice] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [starting, setStarting] = useState(false)
  const [compareIds, setCompareIds] = useState<string[]>([])
  const pollRef = useRef<ReturnType<typeof setInterval> | null>(null)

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
            if (lab.length) setFamilyKey(lab[0].key)   // triggers schema load effect
          } catch (err) { setError(err instanceof Error ? err.message : 'Failed to load families') }
        })(),
        (async () => {
          try {
            const data = await api.get('/api/research-lab/indicators') as any
            setIndicatorDocs(data.indicators || [])
            setRawSeries(data.raw_series || ['open', 'high', 'low', 'close'])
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
          setSelected(done)
          setNotice(`Run ${done.run_id} finished in ${done.duration_s ?? '?'}s.`)
        } else { setNotice(null) }
      }
    }, 2500)
  }, [fetchRuns])

  useEffect(() => {
    if (runs.some(r => r.status === 'running')) startPolling()
  }, [runs, startPolling])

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

  const doValidate = async () => {
    if (!datasetId || !config) return
    setValidating(true); setError(null)
    try {
      const out = await api.post('/api/research-lab/validate', { dataset_id: datasetId, config }) as Validation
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
    const ids = Array.from(new Set([datasetId, ...batchIds]))
    const batch = ids.length > 1
    try {
      const payload = batch ? { dataset_ids: ids, config } : { dataset_id: datasetId, config }
      const resp = await api.post('/api/research-lab/runs', payload) as any
      const startedRuns: any[] = resp.runs ?? [resp]
      const rejected: any[] = resp.rejected ?? []
      const rejTxt = rejected.length
        ? ` — ${rejected.length} dataset(s) REJECTED: ` +
          rejected.map((r: any) => `${r.name ?? r.dataset_id}: ${(r.reason ?? '')}${r.blockers?.length ? ` (${r.blockers.join('; ')})` : ''}`).join(' | ')
        : ''
      setNotice(`${batch ? `${startedRuns.length} batch runs` : `Run ${startedRuns[0]?.run_id}`} started` +
        ` on ${startedRuns.map((r: any) => r.dataset_name).join(', ') || '?'}${rejTxt}` +
        ` — this page updates itself; runs execute one dataset at a time.`)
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
    setSelected(r); setReport(null); setShowReport(false)
    try {
      const full = await api.get(`/api/research-lab/runs/${r.run_id}?full=true`) as any
      setSelected(full)
    } catch { /* keep the light status row */ }
  }

  const toggleReport = async () => {
    setShowReport(v => !v)
    if (!report && selected) {
      try {
        const data = await api.get(`/api/research-lab/runs/${selected.run_id}/report`) as any
        setReport(data.report_md)
      } catch { setReport(null) }
    }
  }

  const loadTemplate = () => {
    const tpl = templates.find(t => t.id === tplId)
    if (!tpl) return
    setFamilyKey(tpl.config.family)
    // family-schema effect resets config; this timeout re-applies the template after it
    window.setTimeout(() => setConfig({ ...clone(tpl.config), name: tpl.config.name ?? tpl.name }), 150)
    setValidation(null)
    setNotice(`Loaded template “${tpl.name}”.`)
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
      {notice && <div className="bg-emerald-900/30 border border-emerald-700 text-emerald-300 rounded-lg px-4 py-3 text-sm">{notice}</div>}
      {error && <div className="bg-red-900/30 border border-red-700 text-red-300 rounded-lg px-4 py-3 text-sm whitespace-pre-wrap">{error}</div>}

      {/* ── 1. dataset + family + templates ─────────────────────────────── */}
      <div className="bg-slate-800 border border-slate-700 rounded-xl p-5 space-y-4">
        <h2 className="text-sm font-bold text-slate-300 uppercase tracking-wider flex items-center gap-2">
          <Beaker className="w-4 h-4 text-cyan-400" /> General research laboratory
          <span className="text-[10px] font-normal normal-case text-slate-500">— any dataset, any lab family; metadata-driven, research only</span>
        </h2>
        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          <div>
            <label className={labelCls}>Dataset (any imported dataset)</label>
            <select className={inputCls} value={datasetId} onChange={e => { setDatasetId(e.target.value); setValidation(null) }}>
              <option value="">— select a dataset —</option>
              {datasets.map(d => (
                <option key={d.dataset_id} value={d.dataset_id}>
                  {d.name} · {d.symbol} · {d.timeframe_label} · {(d.row_count ?? 0).toLocaleString()} bars
                </option>
              ))}
            </select>
            {datasets.length > 1 && (
              <div className="mt-2">
                <label className={labelCls}>Batch: additional datasets (same config, one run per dataset)</label>
                <div className="flex flex-col gap-1.5 max-h-40 overflow-y-auto border border-slate-700 rounded-lg p-2">
                  {datasets.filter(d => d.dataset_id !== datasetId).map(d => (
                    <label key={d.dataset_id} className="flex items-center gap-2 text-xs text-slate-300">
                      <input type="checkbox" className="mt-0.5"
                        checked={batchIds.includes(d.dataset_id)}
                        onChange={e => setBatchIds(prev => e.target.checked
                          ? [...prev, d.dataset_id]
                          : prev.filter(x => x !== d.dataset_id))} />
                      <span>{d.name} · {d.symbol} · {d.timeframe_label}</span>
                    </label>
                  ))}
                </div>
                <p className="text-[11px] text-slate-500 mt-1">
                  Each selected dataset runs INDEPENDENTLY (own series, spec, costs, fingerprint); incompatible
                  datasets are rejected with an explicit reason — different instruments are never merged.
                </p>
              </div>
            )}
          </div>
          <div>
            <label className={labelCls}>Strategy family</label>
            <select className={inputCls} value={familyKey} onChange={e => setFamilyKey(e.target.value)}>
              {families.map(f => <option key={f.key} value={f.key}>{f.label}</option>)}
            </select>
          </div>
          <div>
            <label className={labelCls}>Experiment name</label>
            <input className={inputCls} value={config?.name ?? ''} placeholder="e.g. GER40 downward-drive reversal"
              onChange={e => updateParam('name', e.target.value)} />
          </div>
        </div>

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
        return (
          <div className="bg-slate-800 border border-slate-700 rounded-xl p-5 space-y-4">
            <div className="flex items-start justify-between gap-4 flex-wrap">
              <div>
                <h2 className="text-sm font-bold text-slate-300 uppercase tracking-wider flex items-center gap-2">
                  <FileText className="w-4 h-4" /> Run {selected.run_id}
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
                <button onClick={toggleReport}
                  className="flex items-center gap-2 px-3 py-1.5 rounded-lg border border-slate-600 hover:border-cyan-500 text-slate-300 text-xs">
                  <FileText className="w-3.5 h-3.5" /> {showReport ? 'Hide report' : 'View report'}
                </button>
                <a href={`/api/research-lab/runs/${selected.run_id}?full=true`} target="_blank" rel="noreferrer"
                  className="flex items-center gap-2 px-3 py-1.5 rounded-lg border border-slate-600 hover:border-cyan-500 text-slate-300 text-xs">
                  <Info className="w-3.5 h-3.5" /> Raw JSON
                </a>
              </div>
            </div>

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

            {table.length > 0 && (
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
                {report
                  ? <MiniMarkdown markdown={report} />
                  : <p className="text-slate-500 text-sm flex items-center gap-2"><Loader2 className="w-4 h-4 animate-spin" /> Loading report…</p>}
              </div>
            )}

            {res?.answers && (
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

            {res?.methodology && (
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
