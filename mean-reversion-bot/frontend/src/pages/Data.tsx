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

const TF_SECONDS: Record<string, number> = {
  M1: 60, M2: 120, M3: 180, M5: 300, M10: 600, M15: 900, M30: 1800,
  H1: 3600, H2: 7200, H3: 10800, H4: 14400, H6: 21600, H8: 28800,
  H12: 43200, D1: 86400,
}

/** Label for a bar spacing in seconds, e.g. 900 → 'M15'. */
function secondsToTf(seconds: number): string {
  const exact = Object.entries(TF_SECONDS).find(([, s]) => s === seconds)
  if (exact) return exact[0]
  if (seconds % 86400 === 0 && seconds >= 86400) return `D${seconds / 86400}`
  if (seconds % 3600 === 0) return `H${seconds / 3600}`
  return `M${Math.round(seconds / 60)}`
}

function median(nums: number[]): number {
  const sorted = [...nums].sort((a, b) => a - b)
  const mid = Math.floor(sorted.length / 2)
  return sorted.length % 2 ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) / 2
}

/** Best-effort timestamp parser mirroring the backend: epoch (s or ms) or ISO with a space. */
function parseTimestamp(value: string | undefined): number | null {
  if (!value) return null
  const text = value.trim()
  if (!text) return null
  if (/^\d+$/.test(text)) {
    const n = Number(text)
    return n > 1e12 ? Math.floor(n / 1000) : n // ms epoch → seconds
  }
  const ms = Date.parse(text.includes('T') ? text : text.replace(' ', 'T').replace(/(\d\d:\d\d)$/, '$1:00'))
  if (Number.isNaN(ms)) return null
  return Math.floor(ms / 1000)
}

interface DetectedMeta {
  symbol: string
  timeframe: string
  symbolFrom: 'csv column' | 'filename' | null
  timeframeFrom: 'bar spacing' | null
}

/**
 * Detect symbol + candle timeframe from a CSV file: the symbol from a dedicated
 * column (MT5/TradingView exports) or the filename (e.g. GER40_M15_2024.csv),
 * the timeframe from the median spacing between the first timestamps.
 */
function detectFromCsv(text: string, filename: string): DetectedMeta | null {
  const lines: string[] = []
  for (const line of text.split('\n').slice(0, 300)) {
    if (line.trim()) lines.push(line.trim())
  }
  if (lines.length < 3) return null

  const delimiter = [',', ';', '\t'].reduce((best, d) =>
    lines[0].split(d).length > lines[0].split(best).length ? d : best, ',')
  const header = lines[0].split(delimiter).map(h => h.trim().toLowerCase())
  const idx = (names: string[]) => header.findIndex(h => names.includes(h))
  const tsIdx = idx(['timestamp', 'time', 'date', 'datetime', 'ts'])

  const result: DetectedMeta = { symbol: '', timeframe: '', symbolFrom: null, timeframeFrom: null }

  // Symbol from a dedicated column (MT5/TradingView exports include one)
  const symIdx = idx(['symbol', 'instrument', 'ticker', 'security', 'pair'])
  if (symIdx >= 0) {
    const values = new Set<string>()
    for (const line of lines.slice(1, 50)) {
      const value = line.split(delimiter)[symIdx]?.trim()
      if (value) values.add(value)
    }
    if (values.size === 1 && values.values().next().value) {
      result.symbol = values.values().next().value!
      result.symbolFrom = 'csv column'
    }
  }

  // Symbol from the filename: GER40_M15_2024.csv → GER40, EURUSD60.csv → EURUSD60
  if (!result.symbol) {
    const stem = filename.replace(/\.[^.]+$/, '')
    const isNoise = (t: string) =>
      /^M[1-9]\d{0,2}$|^H[1-9]\d?$|^D1?$|^W1?$|^MN1?$/i.test(t) || /^(19|20)\d{2}$/.test(t) || !t
    for (const token of stem.split(/[^A-Za-z0-9]+/)) {
      if (isNoise(token) || /^\d{4,14}$/.test(token) || /^\d+$/.test(token)) continue
      if (/^[A-Za-z]{2,10}\d{0,3}$/.test(token)) {
        result.symbol = token.toUpperCase()
        result.symbolFrom = 'filename'
        break
      }
    }
  }

  // Timeframe from the spacing between the first parsed timestamps
  if (tsIdx >= 0) {
    const stamps: number[] = []
    for (const line of lines.slice(1, 200)) {
      const ts = parseTimestamp(line.split(delimiter)[tsIdx])
      if (ts !== null) stamps.push(ts)
    }
    stamps.sort((a, b) => a - b)
    const gaps = stamps.slice(1).map((ts, i) => ts - stamps[i]).filter(g => g > 0)
    if (gaps.length >= 3) {
      const seconds = Math.max(60, Math.round(median(gaps) / 60) * 60)
      result.timeframe = secondsToTf(seconds)
      result.timeframeFrom = 'bar spacing'
    }
  }

  if (!result.symbol && !result.timeframe) return null
  return result
}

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
  const [timeframe, setTimeframe] = useState('auto')
  const [notes, setNotes] = useState('')
  const [filename, setFilename] = useState('')
  const [csvContent, setCsvContent] = useState('')
  const [detected, setDetected] = useState<DetectedMeta | null>(null)
  // Multi-file queue: every selected file becomes its own dataset
  const [selected, setSelected] = useState<File[]>([])
  const [progress, setProgress] = useState('')
  const [queueResults, setQueueResults] = useState<{ name: string; ok: boolean; message: string }[]>([])

  const fetchDatasets = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const data = await api.get('/api/csv-data/datasets?limit=200') as any
      setDatasets(data.datasets || [])
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Failed to load datasets'
      setError(/failed to fetch|networkerror|load failed/i.test(msg)
        ? `${msg} — the backend is not reachable. Start it on port 8000 (and make sure it has been restarted since the CSV Data feature was added), then refresh.`
        : msg)
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    window.setTimeout(() => void fetchDatasets(), 0)
  }, [fetchDatasets])

  const readAsDataUrl = (file: File) =>
    new Promise<string>((resolve, reject) => {
      const reader = new FileReader()
      reader.onload = () => resolve(String(reader.result))
      reader.onerror = () => reject(reader.error ?? new Error('Could not read the file'))
      reader.readAsDataURL(file)
    })

  /** Binary files (Parquet) travel as an explicit-MIME base64 data URL. */
  const readAsBase64DataUrl = (file: File, mime: string) =>
    new Promise<string>((resolve, reject) => {
      const reader = new FileReader()
      reader.onload = () => {
        try {
          const bytes = new Uint8Array(reader.result as ArrayBuffer)
          let bin = ''
          const chunk = 0x8000
          for (let i = 0; i < bytes.length; i += chunk) {
            bin += String.fromCharCode(...bytes.subarray(i, i + chunk))
          }
          resolve(`data:${mime};base64,${btoa(bin)}`)
        } catch (err) {
          reject(err instanceof Error ? err : new Error('Could not encode the file'))
        }
      }
      reader.onerror = () => reject(reader.error ?? new Error('Could not read the file'))
      reader.readAsArrayBuffer(file)
    })

  const clearSelection = () => {
    setCsvContent(''); setFilename(''); setDetected(null)
    setSelected([]); setQueueResults([])
  }

  /** Single-file selection: load into the form with client-side detection. */
  const loadSingle = async (file: File) => {
    setFilename(file.name)
    if (!name) setName(file.name.replace(/\.[^.]+$/, '').slice(0, 128))
    setNotice(null)
    setError(null)
    if (/\.csv$/i.test(file.name)) {
      const text = await file.text()
      setCsvContent(text)
      const meta = detectFromCsv(text, file.name)
      setDetected(meta)
      if (meta?.symbol) {
        setSymbol(meta.symbol.slice(0, 32))
        if (!name) setName(`${meta.symbol}${meta.timeframe ? ` ${meta.timeframe}` : ''} ${file.name.replace(/\.[^.]+$/, '')}`.slice(0, 128))
      }
      if (meta?.timeframe) setTimeframe(meta.timeframe)
    } else if (/\.parquet$|\.pq$/i.test(file.name)) {
      // Parquet: send as a base64 data URL — parsed server-side with the same
      // OHLC pipeline (no client-side column/timeframe detection).
      setDetected(null)
      setCsvContent(await readAsBase64DataUrl(file, 'application/vnd.apache.parquet'))
    } else {
      // Excel workbook: send as base64 data URL — the backend parses it and
      // auto-detects symbol/timeframe server-side (no client-side detection).
      setDetected(null)
      setCsvContent(await readAsDataUrl(file))
    }
  }

  const onFile = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const files = Array.from(e.target.files || [])
    if (!files.length) return
    setNotice(null)
    setError(null)
    setQueueResults([])
    if (files.length === 1) {
      setProgress('')
      setSelected([files[0]])
      void loadSingle(files[0])
    } else {
      // Multi-file queue: each file is imported as its own dataset with
      // per-file symbol/timeframe auto-detection; the Name field only applies
      // to a single selection.
      clearSelection()
      setSelected(files)
      setFilename('')
      setName('')
    }
    e.target.value = ''
  }

  /** One queued file → upload payload (per-file name from its stem). */
  const fileToPayload = async (file: File): Promise<{ name: string; filename: string; csv_content: string }> => {
    const stem = file.name.replace(/\.[^.]+$/, '').slice(0, 128)
    if (/\.csv$/i.test(file.name)) {
      return { name: stem, filename: file.name, csv_content: await file.text() }
    }
    if (/\.parquet$|\.pq$/i.test(file.name)) {
      return { name: stem, filename: file.name, csv_content: await readAsBase64DataUrl(file, 'application/vnd.apache.parquet') }
    }
    return { name: stem, filename: file.name, csv_content: await readAsDataUrl(file) }
  }

  // Large uploads (full M1 histories) are gzipped whole-body; the backend
  // decodes Content-Encoding: gzip transparently before parsing.
  const gzipBytes = async (text: string): Promise<Uint8Array | null> => {
    if (typeof CompressionStream === 'undefined') return null
    const stream = new Blob([text]).stream().pipeThrough(new CompressionStream('gzip'))
    return new Uint8Array(await new Response(stream).arrayBuffer())
  }

  /** POST one payload; returns a human summary of the import. */
  const postDataset = async (body: Record<string, unknown>): Promise<string> => {
    const payload = JSON.stringify(body)
    let res: any
    if (payload.length > 2_000_000) {
      const gz = await gzipBytes(payload)
      res = gz
        ? await api.post('/api/csv-data/datasets', new Blob([gz as BlobPart], { type: 'application/json' }), { 'Content-Encoding': 'gzip' })
        : await api.post('/api/csv-data/datasets', JSON.parse(payload))
    } else {
      res = await api.post('/api/csv-data/datasets', JSON.parse(payload))
    }
    const d = res.dataset
    const auto: string[] = []
    if (res.detected?.symbol) auto.push(`symbol ${d.symbol} (auto-detected)`)
    if (res.detected?.timeframe) auto.push(`timeframe ${tfLabel(d.timeframe)} (auto-detected)`)
    return `${res.candles_upserted} candles for ${d.symbol} ${tfLabel(d.timeframe)} (${d.row_count} rows${d.duplicate_rows ? `, ${d.duplicate_rows} duplicates skipped` : ''})${auto.length ? ` — ${auto.join(', ')}` : ''}`
  }

  const upload = async () => {
    if (selected.length === 0) {
      setError('Choose a data file first (CSV, Excel or Parquet).')
      return
    }
    setUploading(true)
    setError(null)
    setNotice(null)
    setQueueResults([])
    const results: { name: string; ok: boolean; message: string }[] = []
    try {
      for (let i = 0; i < selected.length; i++) {
        const file = selected[i]
        setProgress(selected.length > 1 ? `Uploading ${i + 1} of ${selected.length}: ${file.name}` : `Uploading ${file.name}`)
        try {
          const per = await fileToPayload(file)
          if (per.csv_content.length > 90_000_000) {
            results.push({ name: file.name, ok: false, message: `too large (decoded ${Math.round(per.csv_content.length / 1e6)} MB) — split it, e.g. by month or year; candles of parts merge` })
            continue
          }
          const summary = await postDataset({
            // With several files selected each one keeps its own filename-based
            // name; the manual Name field applies only to a single selection.
            name: (selected.length === 1 && name.trim()) || per.name || 'Untitled dataset',
            symbol: symbol.trim(),
            timeframe,
            notes,
            filename: per.filename,
            csv_content: per.csv_content,
          })
          results.push({ name: file.name, ok: true, message: summary })
        } catch (err) {
          const msg = err instanceof Error ? err.message : 'upload failed'
          results.push({
            name: file.name, ok: false,
            message: /failed to fetch|networkerror|load failed/i.test(msg)
              ? `${msg} — backend not reachable on port 8000 (restart it if it was updated recently)`
              : msg,
          })
        }
      }
      setQueueResults(results)
      const ok = results.filter(r => r.ok)
      const failed = results.filter(r => !r.ok)
      if (selected.length === 1) {
        if (ok.length) setNotice(`Imported "${ok[0].name}": ${ok[0].message}.`)
        else setError(failed[0]?.message || 'Upload failed')
      } else {
        setNotice(`Imported ${ok.length} of ${selected.length} files${failed.length ? `; ${failed.length} failed` : ''} — details below the form.`)
        if (failed.length) setError('Some files were rejected — check the per-file results below.')
      }
      if (ok.length) await fetchDatasets()
      if (ok.length) { clearSelection(); setName(''); setNotes('') }
    } finally {
      setProgress('')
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
      const msg = err instanceof Error ? err.message : 'Delete failed'
      setError(/failed to fetch|networkerror|load failed/i.test(msg)
        ? `${msg} — the backend is not reachable. Make sure it is running (port 8000) and refreshed to the latest code.`
        : msg)
    }
  }

  const inputCls = 'bg-slate-900 border border-slate-700 rounded-lg px-3 py-2 text-sm text-slate-200 w-full focus:outline-none focus:border-cyan-500'
  const labelCls = 'block text-xs font-semibold text-slate-400 uppercase tracking-wider mb-1.5'
  const timeframeOptions = Array.from(new Set([...TIMEFRAMES, ...(detected?.timeframe ? [detected.timeframe] : [])]))

  return (
    <div className="p-6 space-y-6 max-w-7xl mx-auto">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold text-white flex items-center gap-2">
            <Database className="text-cyan-400" />
            CSV Data Library
          </h1>
          <p className="text-slate-400 text-sm mt-1">
            Upload historical OHLCV files (CSV, Excel or Parquet). Rows are merged into the
            backend candle store, so backtests and research can run on your data.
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
            <label className={labelCls}>CSV / Excel / Parquet files</label>
            <input type="file" accept=".csv,.xlsx,.xls,.parquet,.pq" multiple className={inputCls} onChange={onFile} />
            <p className="text-[11px] text-slate-500 mt-1.5">
              Hold Ctrl/Cmd (or Shift-click) to select many files at once. Header with
              timestamp/time, open, high, low, close (volume optional). Parquet needs the same
              named columns; symbol is auto-detected from each filename — every file imports as
              its own dataset.
            </p>
          </div>
          <div>
            <label className={labelCls}>Name</label>
            <input className={inputCls} value={name} onChange={e => setName(e.target.value)}
              placeholder="Defaults to filename (single selection)" maxLength={128} />
          </div>
          <div>
            <label className={labelCls}>Symbol (exact, used by backtests)</label>
            <input className={inputCls} value={symbol} onChange={e => setSymbol(e.target.value)}
              placeholder="Auto-detected from the file — or type it"
              maxLength={32} />
            <p className="text-[11px] mt-1.5 text-slate-500">
              {selected.length > 1 && symbol.trim()
                ? <span className="text-amber-400 font-semibold">⚠ A batch upload is selected and this symbol will be applied to ALL {selected.length} files — different instruments in one batch overwrite each other&apos;s candles. Leave it empty to auto-detect from each filename, or upload one instrument per batch.</span>
                : detected?.symbol
                  ? <span className="text-cyan-400">✓ {detected.symbol} detected from the CSV {detected.symbolFrom === 'filename' ? 'filename' : 'symbol column'}</span>
                  : selected.length > 1
                    ? 'Empty = auto-detect from each filename. Files whose symbol cannot be detected are rejected, not guessed — name them like EURUSD_2021-11.parquet.'
                    : 'Leave empty to auto-detect from the file.'}
            </p>
          </div>
          <div>
            <label className={labelCls}>Candle timeframe</label>
            <select className={inputCls} value={timeframe} onChange={e => setTimeframe(e.target.value)}>
              <option value="auto">Auto-detect from bar spacing</option>
              {timeframeOptions.map(tf => <option key={tf} value={tf}>{tf}</option>)}
            </select>
            <p className="text-[11px] mt-1.5 text-slate-500">
              {detected?.timeframe
                ? <span className="text-cyan-400">✓ {detected.timeframe} detected from bar spacing</span>
                : 'Auto-detect derives it from the time between candles.'}
            </p>
          </div>
        </div>
        {detected && (detected.symbol || detected.timeframe) && (
          <div className="mt-3 flex flex-wrap items-center gap-2 text-xs">
            <span className="text-slate-400">Detected from {filename || 'file'}:</span>
            {detected.symbol && <span className="px-2 py-0.5 rounded-full bg-cyan-900/40 border border-cyan-700 text-cyan-300">Symbol: {detected.symbol} <span className="text-cyan-500/70">({detected.symbolFrom})</span></span>}
            {detected.timeframe && <span className="px-2 py-0.5 rounded-full bg-cyan-900/40 border border-cyan-700 text-cyan-300">Timeframe: {detected.timeframe} <span className="text-cyan-500/70">({detected.timeframeFrom})</span></span>}
            <button type="button" onClick={() => { setSymbol(''); setTimeframe('auto'); setDetected(null) }}
              className="text-slate-500 hover:text-slate-300 underline">reset to auto</button>
          </div>
        )}
        <div className="mt-4">
          <label className={labelCls}>Notes (optional)</label>
          <input className={inputCls} value={notes} onChange={e => setNotes(e.target.value)}
            placeholder="Source, broker, timezone, known gaps…" maxLength={2000} />
        </div>
        {selected.length > 1 && (
          <div className="mt-3">
            <span className="text-xs text-slate-400">{selected.length} files selected:</span>
            <div className="mt-1.5 flex flex-wrap gap-1.5">
              {selected.map(f => (
                <span key={f.name + f.size} className="px-2 py-0.5 rounded-full bg-slate-900 border border-slate-700 text-slate-300 text-[11px] font-mono">
                  {f.name} <span className="text-slate-500">({Math.max(1, Math.round(f.size / 1024))} KB)</span>
                </span>
              ))}
            </div>
          </div>
        )}
        {queueResults.length > 0 && (
          <div className="mt-3 rounded-lg border border-slate-700 overflow-hidden">
            {queueResults.map(r => (
              <div key={r.name} className={`flex items-start gap-2 px-3 py-2 text-xs ${r.ok ? 'bg-emerald-900/20' : 'bg-red-900/20'}`}>
                <span className={r.ok ? 'text-emerald-400' : 'text-red-400'}>{r.ok ? '✓' : '✗'}</span>
                <span className="font-mono text-slate-300 shrink-0">{r.name}</span>
                <span className={r.ok ? 'text-emerald-300/80' : 'text-red-300/90'}>{r.message}</span>
              </div>
            ))}
          </div>
        )}
        <div className="mt-4 flex items-center gap-3">
          <button onClick={upload} disabled={uploading || selected.length === 0}
            className={`flex items-center gap-2 px-5 py-2.5 rounded-lg font-semibold transition-all ${
              uploading || selected.length === 0
                ? 'bg-slate-700 text-slate-500 cursor-not-allowed'
                : 'bg-cyan-500 hover:bg-cyan-400 text-slate-900 shadow-lg shadow-cyan-500/20'}`}>
            <Upload className="w-4 h-4" /> {uploading ? (progress || 'Importing…') : selected.length > 1 ? `Import ${selected.length} files` : 'Import into backend'}
          </button>
          {selected.length === 1 && filename && <span className="text-slate-400 text-sm">{filename} loaded, ready to import.</span>}
          {selected.length > 1 && !uploading && <span className="text-slate-400 text-sm">Each file imports as its own dataset (symbol/timeframe auto-detected per file).</span>}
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
