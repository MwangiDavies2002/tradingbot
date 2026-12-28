import React, { useCallback, useEffect, useMemo, useState } from 'react'
import { Beaker, CheckCircle2, FileText, Info, Loader2, RefreshCw } from 'lucide-react'
import { api } from '../../api/client'
import MiniMarkdown from '../MiniMarkdown'

function money(value: any): string {
  if (value === null || value === undefined || !isFinite(Number(value))) return '—'
  const number = Number(value)
  return number < 0 ? `-$${Math.abs(number).toFixed(2)}` : `$${number.toFixed(2)}`
}

function number(value: any, digits = 2): string {
  if (value === null || value === undefined || !isFinite(Number(value))) return '—'
  return Number(value).toFixed(digits)
}

function riskKey(row: any): string {
  return `${row.risk_mode}:${row.risk_value}`
}

/** Saved XAUUSD master-rerun results, loaded whenever Experiments Lab opens. */
export default function MasterRerunPanel() {
  const [data, setData] = useState<any>(null)
  const [error, setError] = useState<string | null>(null)
  const [selectedRisk, setSelectedRisk] = useState('percent:0.05')
  const [showReport, setShowReport] = useState(false)
  const [report, setReport] = useState<string | null>(null)
  const [reportLoading, setReportLoading] = useState(false)

  const load = useCallback(async () => {
    setError(null)
    try {
      const payload = await api.get('/api/research-lab/master-rerun') as any
      setData(payload)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load master rerun results')
    }
  }, [])

  useEffect(() => { void load() }, [load])

  useEffect(() => {
    if (!data?.available || !Array.isArray(data.headline) || !data.headline.length) return
    if (!data.headline.some((row: any) => riskKey(row) === selectedRisk)) {
      const preferred = data.headline.find((row: any) => riskKey(row) === 'percent:0.05')
      setSelectedRisk(riskKey(preferred ?? data.headline[0]))
    }
  }, [data, selectedRisk])

  const selectedRows = useMemo(() => {
    if (!data?.available || !Array.isArray(data.rows)) return []
    return data.rows.filter((row: any) => `${row.risk_mode}:${row.risk_mode === 'percent' ? row.risk_percentage : row.fixed_risk_usd}` === selectedRisk)
  }, [data, selectedRisk])

  const toggleReport = async () => {
    const next = !showReport
    setShowReport(next)
    if (!next || report !== null || !data?.report_url) return
    setReportLoading(true)
    try {
      const payload = await api.get(data.report_url) as any
      setReport(payload.report_md ?? null)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load the full report')
    } finally {
      setReportLoading(false)
    }
  }

  const inputCls = 'bg-slate-900 border border-slate-700 rounded-lg px-3 py-2 text-sm text-slate-200 focus:outline-none focus:border-cyan-500'

  return (
    <section className="bg-slate-800 border border-cyan-800/70 rounded-xl p-5 space-y-5" aria-label="XAUUSD master rerun results">
      <div className="flex items-start justify-between gap-4 flex-wrap">
        <div>
          <h2 className="text-lg font-bold text-white flex items-center gap-2">
            <Beaker className="w-5 h-5 text-cyan-400" /> XAUUSD Short Experiments 003–007
          </h2>
          <p className="text-sm text-slate-400 mt-1">
            $50 starting-balance account rerun — saved results load automatically; no rerun required.
          </p>
        </div>
        <button onClick={() => { void load() }} className="flex items-center gap-2 px-3 py-2 rounded-lg border border-slate-700 hover:border-slate-500 text-slate-300 text-sm">
          <RefreshCw className="w-4 h-4" /> Refresh
        </button>
      </div>

      {error && <div role="alert" className="bg-red-900/30 border border-red-700 text-red-300 rounded-lg px-4 py-3 text-sm">{error}</div>}
      {!data && !error && <div className="flex items-center gap-2 text-slate-400 text-sm"><Loader2 className="w-4 h-4 animate-spin" /> Loading saved results…</div>}
      {data && !data.available && <div className="bg-amber-900/30 border border-amber-700 text-amber-200 rounded-lg px-4 py-3 text-sm">{data.message}</div>}

      {data?.available && (
        <>
          <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
            {[
              ['Variants', data.variant_count?.toLocaleString()],
              ['Account scenarios', data.scenario_count?.toLocaleString()],
              ['Starting balance', money(data.starting_balance_usd)],
              ['Reproducibility', data.reproducibility === 'verified' ? 'verified' : data.reproducibility],
            ].map(([label, value]) => (
              <div key={label} className="bg-slate-900/70 border border-slate-700 rounded-lg p-3">
                <div className="text-[10px] uppercase tracking-wider text-slate-500">{label}</div>
                <div className="mt-1 text-sm font-semibold text-cyan-200 flex items-center gap-1.5">
                  {label === 'Reproducibility' && data.reproducibility === 'verified' && <CheckCircle2 className="w-4 h-4 text-emerald-400" />}
                  {value}
                </div>
              </div>
            ))}
          </div>

          <div className="flex items-start gap-2 text-xs text-amber-300/90 bg-amber-950/30 border border-amber-800/60 rounded-lg px-3 py-2">
            <Info className="w-4 h-4 mt-0.5 shrink-0" />
            <span>{data.note} {data.source_verification?.partial ? ' Source replay is partial: Experiment 003’s full grid was not regenerated.' : ''}</span>
          </div>

          <div>
            <h3 className="text-sm font-bold text-slate-300 uppercase tracking-wider mb-2">Headline by risk scenario</h3>
            <div className="overflow-x-auto">
              <table className="w-full text-xs text-left">
                <thead><tr className="text-slate-400 border-b border-slate-700">
                  <th className="py-2 pr-3">Risk</th><th className="py-2 pr-3">Variants</th><th className="py-2 pr-3">With executions</th>
                  <th className="py-2 pr-3">Best final with executions</th><th className="py-2 pr-3">Worst final</th><th className="py-2 pr-3">Depleted / halted</th>
                </tr></thead>
                <tbody>
                  {data.headline.map((row: any) => (
                    <tr key={riskKey(row)} className={`border-b border-slate-800 cursor-pointer ${selectedRisk === riskKey(row) ? 'bg-cyan-950/30' : 'hover:bg-slate-700/30'}`} onClick={() => setSelectedRisk(riskKey(row))}>
                      <td className="py-2 pr-3 font-semibold text-cyan-200">{row.risk_label}</td>
                      <td className="py-2 pr-3 text-slate-300">{row.variants}</td>
                      <td className="py-2 pr-3 text-slate-300">{row.with_executions}</td>
                      <td className="py-2 pr-3 text-slate-200">{money(row.best_final_with_executions)}</td>
                      <td className="py-2 pr-3 text-slate-300">{money(row.worst_final)}</td>
                      <td className="py-2 pr-3 text-slate-300">{row.depleted_or_halted}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>

          <div>
            <div className="flex items-center justify-between gap-3 flex-wrap mb-2">
              <h3 className="text-sm font-bold text-slate-300 uppercase tracking-wider">Variant results</h3>
              <select aria-label="Risk scenario" className={inputCls} value={selectedRisk} onChange={event => setSelectedRisk(event.target.value)}>
                {data.headline.map((row: any) => <option key={riskKey(row)} value={riskKey(row)}>{row.risk_label} — {row.risk_mode === 'percent' ? 'percentage risk' : 'fixed-dollar risk'}</option>)}
              </select>
            </div>
            <p className="text-[11px] text-slate-500 mb-2">Baseline view: 1× costs, no winner removal, stored broker snapshot. Select a headline row or use the menu to change risk.</p>
            <div className="overflow-x-auto max-h-[32rem]">
              <table className="w-full min-w-[900px] text-xs text-left">
                <thead className="sticky top-0 bg-slate-800"><tr className="text-slate-400 border-b border-slate-700">
                  <th className="py-2 pr-3">Strategy</th><th className="py-2 pr-3">Final</th><th className="py-2 pr-3">Net P/L</th>
                  <th className="py-2 pr-3">Return %</th><th className="py-2 pr-3">Max DD %</th><th className="py-2 pr-3">Executed</th>
                  <th className="py-2 pr-3">Untradeable</th><th className="py-2 pr-3">Account status</th>
                </tr></thead>
                <tbody>
                  {selectedRows.map((row: any) => (
                    <tr key={`${row.experiment}-${row.variant}`} className="border-b border-slate-800 hover:bg-slate-700/30">
                      <td className="py-2 pr-3 text-slate-200">Exp{String(row.experiment).padStart(3, '0')} {row.variant}</td>
                      <td className="py-2 pr-3 text-cyan-200">{money(row.final_balance)}</td>
                      <td className={`py-2 pr-3 ${Number(row.net_profit_loss) < 0 ? 'text-red-300' : 'text-emerald-300'}`}>{money(row.net_profit_loss)}</td>
                      <td className="py-2 pr-3 text-slate-300">{number(row.return_pct)}%</td>
                      <td className="py-2 pr-3 text-slate-300">{number(row.max_drawdown_pct)}%</td>
                      <td className="py-2 pr-3 text-slate-300">{Number(row.executed_trade_count).toLocaleString()} / {Number(row.source_trade_count).toLocaleString()}</td>
                      <td className="py-2 pr-3 text-slate-300">{Number(row.untradeable_signals).toLocaleString()}</td>
                      <td className="py-2 pr-3 text-slate-300">{row.account_status}{row.blow_ups ? ' · blow-up' : ''}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {selectedRows.length === 0 && <p className="text-slate-500 text-sm py-3">No saved rows for this scenario.</p>}
            </div>
          </div>

          <div className="flex flex-wrap gap-3">
            <button onClick={() => { void toggleReport() }} className="flex items-center gap-2 px-4 py-2 rounded-lg border border-slate-600 hover:border-cyan-500 text-slate-300 text-sm">
              {reportLoading ? <Loader2 className="w-4 h-4 animate-spin" /> : <FileText className="w-4 h-4" />}
              {showReport ? 'Hide full report' : 'View full report'}
            </button>
            <a href={data.results_url} target="_blank" rel="noreferrer" className="flex items-center gap-2 px-4 py-2 rounded-lg border border-slate-600 hover:border-cyan-500 text-slate-300 text-sm">
              <Info className="w-4 h-4" /> Open raw results JSON
            </a>
          </div>
          {showReport && <div className="bg-slate-900/70 border border-slate-700 rounded-lg p-4 max-h-[36rem] overflow-y-auto">
            {report ? <MiniMarkdown markdown={report} /> : <p className="text-slate-500 text-sm">{reportLoading ? 'Loading report…' : 'Report unavailable.'}</p>}
          </div>}
        </>
      )}
    </section>
  )
}
