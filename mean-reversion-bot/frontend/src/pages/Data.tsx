/**
 * pages/Data.tsx
 * ─────────────────────────────────────────────────────────────────────────────
 * CSV Data Library: upload historical OHLCV CSV/Excel files, store them in the
 * backend (merged into the candles table) and manage the dataset inventory.
 * Datasets can then be selected as a data source in the Strategy Lab (Backtest).
 * ─────────────────────────────────────────────────────────────────────────────
 */

import React, { useCallback, useEffect, useState } from 'react'
import { Database, Upload, Trash2, RefreshCw } from 'lucide-react'
import { api } from '../api/client'

const TIMEFRAMES = ['M1', 'M5', 'M15', 'M30', 'H1', 'H2', 'H4', 'H6', 'D1']

function tfLabel(seconds: number): string {
  if (seconds % 86400 === 0) return `D1 (${seconds / 86400}d)`
  if (seconds % 3600 === 0) return `H${seconds / 3600}`
  return `M${seconds / 60}`
}

function fmtRange(first: string, last: string): string {
  const opts: Intl.DateTimeFormatOptions = { year: 'numeric', month: 'short', day: '2-digit', hour: '2-digit', minute: '2-digit' }
  return `${new Date(first).toLocaleString(undefined, opts)} → ${new Date(last).toLocaleString(undefined, { ...opts, timeZoneName: 'short' })}`
}

interface Dataset {
  id: string
  name: string
  symbol: string
  timeframe: number
  row_count: number
  duplicate_rows: number
  first_ts: string
  last_ts: string
  source_filename: string
  notes: string
  created_by_role: string
  created_at: string
}

export default function Data() {
  const [datasets, setDatasets] = useState<Dataset[]>([])
  const [loading, setLoading] = useState(false)
  const [uploading, setUploading] = useState(false)
  const [notice, setNotice] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)

  // Upload form state
  const [name, setName] = useState('')
  const [symbol, setSymbol] = useState('')
  const [timeframe, setTimeframe] = useState('M5')
  const [notes, setNotes] = useState('')
  const [filename, setFilename] = useState('')
  const [csvContent, setCsvContent] = useState('')

  const fetchDatasets = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const data = await api.get('/api/csv-data/datasets?limit=200') as any
      setDatasets(data.datasets || [])
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load datasets')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    window.setTimeout(() => void fetchDatasets(), 0)
  }, [fetchDatasets])

  const onFile = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    if (!file) return
    setFilename(file.name)
    if (!name) setName(file.name.replace(/\.[^.]+$/, '').slice(0, 128))
    setCsvContent(await file.text())
  }

  const upload = async () => {
    if (!csvContent || !symbol.trim()) {
      setError('Choose a CSV file and enter the symbol it belongs to.')
      return
    }
    setUploading(true)
    setError(null)
    setNotice(null)
    try {
      const res = await api.post('/api/csv-data/datasets', {
        name: name.trim() || filename || 'Untitled dataset',
        symbol: symbol.trim(),
        timeframe,
        notes,
        filename,
        csv_content: csvContent,
      }) as any
      const d = res.dataset
      setNotice(`Imported "${d.name}": ${res.candles_upserted} candles for ${d.symbol} ${tfLabel(d.timeframe)} (${d.row_count} rows${d.duplicate_rows ? `, ${d.duplicate_rows} duplicates skipped` : ''}).`)
      setCsvContent(''); setFilename(''); setName(''); setNotes('')
      await fetchDatasets()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Upload failed')
    } finally {
      setUploading(false)
    }
  }

  const remove = async (d: Dataset) => {
    const purge = window.confirm(
      `Delete dataset "${d.name}"?\n\nOK = remove only the inventory entry (candles stay in the database).\n` +
      `The next prompt offers to also purge the ${d.row_count} ingested candles for ${d.symbol} ${tfLabel(d.timeframe)}.`)
    if (!purge) return
    let ingested = false
    if (window.confirm(`ALSO delete the ${d.row_count} candles this dataset put into the candles table (${d.symbol} ${tfLabel(d.timeframe)}, ${fmtRange(d.first_ts, d.last_ts)})?\nThis removes candles from ANY source inside that time range.`)) {
      ingested = true
    }
    setError(null)
    try {
      const res = await api.delete(`/api/csv-data/datasets/${d.id}?ingested=${ingested}`) as any
      setNotice(ingested
        ? `Deleted "${d.name}" and purged ${res.candles_deleted} candles.`
        : `Deleted "${d.name}" (candles kept in the database).`)
      await fetchDatasets()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Delete failed')
    }
  }

  const inputCls = 'bg-slate-900 border border-slate-700 rounded-lg px-3 py-2 text-sm text-slate-200 w-full focus:outline-none focus:border-cyan-500'
  const labelCls = 'block text-xs font-semibold text-slate-400 uppercase tracking-wider mb-1.5'

  return (
    <div className="p-6 space-y-6 max-w-7xl mx-auto">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold text-white flex items-center gap-2">
            <Database className="text-cyan-400" />
            CSV Data Library
          </h1>
          <p className="text-slate-400 text-sm mt-1">
            Upload historical OHLCV files (CSV or Excel). Rows are merged into the backend candle
            store, so backtests and research can run on your data.
          </p>
        </div>
        <button onClick={fetchDatasets} disabled={loading}
          className="flex items-center gap-2 px-3 py-2 rounded-lg border border-slate-700 hover:border-slate-500 text-slate-300 text-sm">
          <RefreshCw className={`w-4 h-4 ${loading ? 'animate-spin' : ''}`} /> Refresh
        </button>
      </div>

      {notice && <div className="bg-emerald-900/30 border border-emerald-700 text-emerald-300 rounded-lg px-4 py-3 text-sm">{notice}</div>}
      {error && <div className="bg-red-900/30 border border-red-700 text-red-300 rounded-lg px-4 py-3 text-sm">{error}</div>}

      {/* Upload form */}
      <div className="bg-slate-800 border border-slate-700 rounded-xl p-5 shadow-sm">
        <h2 className="text-sm font-bold text-slate-300 uppercase tracking-wider mb-4 flex items-center gap-2">
          <Upload className="w-4 h-4" /> Upload a dataset
        </h2>
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4">
          <div>
            <label className={labelCls}>CSV / Excel file</label>
            <input type="file" accept=".csv,.xlsx,.xls" className={inputCls} onChange={onFile} />
            <p className="text-[11px] text-slate-500 mt-1.5">
              Header with timestamp/time, open, high, low, close (volume optional).
            </p>
          </div>
          <div>
            <label className={labelCls}>Name</label>
            <input className={inputCls} value={name} onChange={e => setName(e.target.value)}
              placeholder="Defaults to filename" maxLength={128} />
          </div>
          <div>
            <label className={labelCls}>Symbol (exact, used by backtests)</label>
            <input className={inputCls} value={symbol} onChange={e => setSymbol(e.target.value)}
              placeholder="e.g. GER40 or Germany 40" maxLength={32} />
          </div>
          <div>
            <label className={labelCls}>Candle timeframe</label>
            <select className={inputCls} value={timeframe} onChange={e => setTimeframe(e.target.value)}>
              {TIMEFRAMES.map(tf => <option key={tf} value={tf}>{tf}</option>)}
            </select>
          </div>
        </div>
        <div className="mt-4">
          <label className={labelCls}>Notes (optional)</label>
          <input className={inputCls} value={notes} onChange={e => setNotes(e.target.value)}
            placeholder="Source, broker, timezone, known gaps…" maxLength={2000} />
        </div>
        <div className="mt-4 flex items-center gap-3">
          <button onClick={upload} disabled={uploading || !csvContent}
            className={`flex items-center gap-2 px-5 py-2.5 rounded-lg font-semibold transition-all ${
              uploading || !csvContent
                ? 'bg-slate-700 text-slate-500 cursor-not-allowed'
                : 'bg-cyan-500 hover:bg-cyan-400 text-slate-900 shadow-lg shadow-cyan-500/20'}`}>
            <Upload className="w-4 h-4" /> {uploading ? 'Importing…' : 'Import into backend'}
          </button>
          {filename && <span className="text-slate-400 text-sm">{filename} loaded, ready to import.</span>}
        </div>
      </div>

      {/* Dataset list */}
      <div className="bg-slate-800 border border-slate-700 rounded-xl p-5 shadow-sm">
        <h2 className="text-sm font-bold text-slate-300 uppercase tracking-wider mb-4">
          Datasets ({datasets.length})
        </h2>
        {datasets.length === 0 ? (
          <p className="text-slate-500 text-sm">No datasets uploaded yet.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm text-left">
              <thead>
                <tr className="text-slate-400 border-b border-slate-700">
                  <th className="py-2 pr-4">Name</th>
                  <th className="py-2 pr-4">Symbol</th>
                  <th className="py-2 pr-4">TF</th>
                  <th className="py-2 pr-4">Rows</th>
                  <th className="py-2 pr-4">Range</th>
                  <th className="py-2 pr-4">Uploaded</th>
                  <th className="py-2 pr-4"></th>
                </tr>
              </thead>
              <tbody>
                {datasets.map(d => (
                  <tr key={d.id} className="border-b border-slate-800 text-slate-300">
                    <td className="py-2.5 pr-4">
                      <div className="font-medium text-slate-100">{d.name}</div>
                      {d.notes && <div className="text-[11px] text-slate-500 max-w-xs truncate">{d.notes}</div>}
                    </td>
                    <td className="py-2.5 pr-4 font-mono text-xs">{d.symbol}</td>
                    <td className="py-2.5 pr-4">{tfLabel(d.timeframe)}</td>
                    <td className="py-2.5 pr-4">
                      {d.row_count.toLocaleString()}
                      {d.duplicate_rows > 0 && <span className="text-[11px] text-amber-400 ml-1">(+{d.duplicate_rows} dupes skipped)</span>}
                    </td>
                    <td className="py-2.5 pr-4 text-xs text-slate-400">{fmtRange(d.first_ts, d.last_ts)}</td>
                    <td className="py-2.5 pr-4 text-xs text-slate-400">
                      {d.created_at ? new Date(d.created_at).toLocaleString() : '—'}
                      {d.created_by_role && <span className="text-slate-500"> by {d.created_by_role}</span>}
                    </td>
                    <td className="py-2.5 pr-4 text-right">
                      <button onClick={() => remove(d)} title="Delete dataset"
                        className="text-slate-500 hover:text-red-400 transition-colors">
                        <Trash2 className="w-4 h-4" />
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  )
}
