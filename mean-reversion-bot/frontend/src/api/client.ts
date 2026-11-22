/**
 * api/client.ts
 * ─────────────────────────────────────────────────────────────────────────────
 * Typed API client for all backend endpoints.
 * Import individual functions — they handle auth headers and error throwing.
 *
 * Usage:
 *   import { fetchTrades, fetchRisk, fetchBotStatus } from '@/api/client'
 *   const { trades } = await fetchTrades({ symbol: 'R_75', page: 1 })
 * ─────────────────────────────────────────────────────────────────────────────
 */

const viteEnv = (import.meta as any).env
// Production is deployed as one Vercel project: its /api rewrites point to
// the backend bundled with this frontend. Do not let a stale VITE_API_URL
// override that same-deployment API and send research requests to old code.
const BASE = viteEnv?.PROD ? '' : (viteEnv?.VITE_API_URL ?? '')
let accessKey = ''
export function setApiCredential(value: string) { accessKey = value }
export function authHeaders(): Record<string, string> {
  return accessKey ? { Authorization: `Bearer ${accessKey}` } : {}
}
export async function downloadFile(path: string, filename: string) {
  const res = await fetch(`${BASE}${path}`, { headers: authHeaders() })
  if (!res.ok) throw new Error(`Download failed (${res.status})`)
  const url = URL.createObjectURL(await res.blob())
  const link = document.createElement('a')
  link.href = url; link.download = filename; link.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

// ── Exported API Client Object ────────────────────────────────────────────────
// post/put bodies: plain objects are JSON.stringify'd; string/Blob bodies are
// passed through unchanged (used for pre-gzipped payloads).
const passThroughBody = (body: any): string | Blob =>
  typeof body === 'string' || body instanceof Blob ? body : JSON.stringify(body)

export const api = {
  get: (path: string) => apiFetch(path),
  post: (path: string, body: any, extraHeaders?: Record<string, string>) => apiFetch(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...extraHeaders },
    body: passThroughBody(body)
  }),
  put: (path: string, body: any, extraHeaders?: Record<string, string>) => apiFetch(path, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json', ...extraHeaders },
    body: passThroughBody(body)
  }),
  delete: (path: string) => apiFetch(path, { method: 'DELETE' })
}

// ── Types ─────────────────────────────────────────────────────────────────────

export interface Trade {
  trade_id:        string
  contract_id:     number | null
  symbol:          string
  timeframe:       string
  direction:       'buy' | 'sell'
  contract_type:   string
  status:          'pending' | 'open' | 'closed' | 'cancelled'
  entry_price:     number
  exit_price:      number | null
  stop_loss:       number
  take_profit:     number
  stake:           number
  pnl:             number | null
  pnl_pct:         number | null
  confluence_score: number
  reason_code:     string
  close_reason:    string | null
  opened_at:       string
  closed_at:       string | null
  // Full detail fields
  breakdown?:      Record<string, number>
  z_score?:        number | null
  rsi_value?:      number | null
  hurst_value?:    number | null
  lsl_wick_ratio?: number | null
}

export interface TradeStats {
  total_trades:    number
  winning_trades:  number
  losing_trades:   number
  win_rate:        number
  total_pnl:       number
  profit_factor:   number
  avg_rr:          number
  sharpe_ratio?:   number
  close_reasons:   Record<string, number>
}

export interface Signal {
  id:           number
  symbol:       string
  timeframe:    string
  direction:    'buy' | 'sell' | null
  score:        number
  fired:        boolean
  reason:       string
  evaluated_at: string
  eval_ms:      number | null
  indicators: {
    z_score:     number | null
    rsi:         number | null
    bb_position: string | null
    vwap_dev:    number | null
    stoch_k:     number | null
    hurst:       number | null
    lsl_grab:    boolean
    bos_choch:   boolean
    order_block: boolean
    is_scaling?: boolean
    order_index?: number
    breakdown?: Record<string, number>
  }
}

export interface ScannerRow {
  symbol: string
  timeframe: string
  direction: string | null
  score: number
  fired: boolean
  reason: string
  z_score: number | null
  hurst: number | null
  regime: string
  evaluated_at: string
  age_seconds: number
}

export async function fetchScanner(limit = 100): Promise<{ count: number; scanner: ScannerRow[] }> {
  return apiFetch(`/api/signals/scanner?limit=${limit}`)
}

export interface PaperTrade {
  id: string; signal_id: string | null; symbol: string; timeframe: string;
  direction: 'buy' | 'sell'; entry_price: number; stop_loss: number;
  take_profit: number; exit_price: number | null; quantity: number; pnl: number | null;
  score: number; regime: string; reason: string; status: 'open' | 'closed';
  approval_status: 'not_requested' | 'pending' | 'approved' | 'rejected';
  created_at: string; closed_at: string | null;
}

export async function fetchPaperTrades(): Promise<{ count: number; trades: PaperTrade[] }> {
  return api.get('/api/paper-trades') as Promise<{ count: number; trades: PaperTrade[] }>
}

export interface BotStatus {
  bot_running: boolean
  circuit_breaker: {
    state:        string
    last_trigger: string | null
    triggered_at: string | null
  }
  equity: {
    balance:     number | null
    daily_pnl:   number | null
    open_trades: number
  }
  timestamp: string
}

export interface RiskDashboard {
  current_balance:      number | null
  daily_pnl:            number | null
  daily_drawdown_pct:   number
  equity_curve: Array<{ ts: string; balance: number; daily_pnl: number | null }>
  circuit_breaker_history: Array<{
    event_type: string; severity: string; message: string; ts: string
  }>
}

export interface EquityPoint { ts: string; balance: number; open_equity: number | null }

// ── Core fetch helper ─────────────────────────────────────────────────────────

async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const res   = await fetch(`${BASE}${path}`, {
    ...init,
    headers: {
      'Content-Type': 'application/json',
      ...authHeaders(),
      ...init?.headers,
    },
  })
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }))
    if (res.status === 401) {
      throw new Error('This API is still requiring an access key. Restart the local backend or redeploy the updated API, then refresh this page.')
    }
    const detail = err.detail
    const legacySchema = (value: unknown) => /(?:research_scope|market_impact_ticks_per_lot|special_hours)[\s\S]*extra inputs are not permitted/i.test(typeof value === 'string' ? value : JSON.stringify(value))
    const schemaUpgradeMessage = 'The research API connected to this page is outdated. It rejected the selected research settings, so no analysis was saved. Update or restart that backend, then retry.'
    if (Array.isArray(detail)) {
      if (legacySchema(detail)) throw new Error(schemaUpgradeMessage)
      const messages = detail.map((issue: any) => {
        const loc = Array.isArray(issue.loc) ? issue.loc.filter((part: any) => part !== 'body').join(' · ') : ''
        const message = String(issue.msg || 'Invalid value').replace(/^Value error,\s*/i, '')
        return loc ? `${loc}: ${message}` : message
      })
      throw new Error(messages.join('\n'))
    }
    if (legacySchema(detail)) throw new Error(schemaUpgradeMessage)
    throw new Error(typeof detail === 'string' ? detail : JSON.stringify(detail || `HTTP ${res.status}`))
  }
  return res.json() as Promise<T>
}

// ── Trades ────────────────────────────────────────────────────────────────────

export async function fetchTrades(params?: {
  symbol?:    string
  direction?: string
  status?:    string
  page?:      number
  page_size?: number
  min_score?: number
}): Promise<{ total: number; page: number; pages: number; trades: Trade[] }> {
  const q = new URLSearchParams()
  if (params?.symbol)    q.set('symbol',    params.symbol)
  if (params?.direction) q.set('direction', params.direction)
  if (params?.status)    q.set('status',    params.status)
  if (params?.page)      q.set('page',      String(params.page))
  if (params?.page_size) q.set('page_size', String(params.page_size))
  if (params?.min_score) q.set('min_score', String(params.min_score))
  return apiFetch(`/api/trades?${q}`)
}

export async function fetchTrade(tradeId: string): Promise<Trade> {
  return apiFetch(`/api/trades/${tradeId}`)
}

export async function fetchTradeStats(params?: {
  symbol?: string
}): Promise<{ stats: TradeStats }> {
  const q = new URLSearchParams()
  if (params?.symbol) q.set('symbol', params.symbol)
  return apiFetch(`/api/trades/stats?${q}`)
}

// ── Signals ───────────────────────────────────────────────────────────────────

export async function fetchSignals(params?: {
  symbol?:    string
  fired?:     boolean
  min_score?: number
  limit?:     number
}): Promise<{ count: number; signals: Signal[] }> {
  const q = new URLSearchParams()
  if (params?.symbol    != null) q.set('symbol',    params.symbol)
  if (params?.fired     != null) q.set('fired',     String(params.fired))
  if (params?.min_score != null) q.set('min_score', String(params.min_score))
  if (params?.limit     != null) q.set('limit',     String(params.limit))
  return apiFetch(`/api/signals?${q}`)
}

// ── Bot Control ───────────────────────────────────────────────────────────────

export async function fetchBotStatus(): Promise<BotStatus> {
  return apiFetch('/api/bot/status')
}

export async function startBot(): Promise<{ status: string }> {
  return apiFetch('/api/bot/start', { method: 'POST' })
}

export async function stopBot(): Promise<{ status: string }> {
  return apiFetch('/api/bot/stop', { method: 'POST' })
}

export async function resetCircuitBreaker(): Promise<{ status: string }> {
  return apiFetch('/api/bot/circuit-breaker/reset', { method: 'POST' })
}

export async function fetchBotPerformance(): Promise<{
  stats: {
    total_trades: number
    win_rate: number
    total_pnl: number
    avg_win: number
    avg_loss: number
    profit_factor: number
    sharpe_ratio: number
    max_drawdown_pct: number
  },
  recent_trades: Array<{
    trade_id: string
    symbol: string
    pnl: number
    closed_at: string
  }>
}> {
  return apiFetch('/api/bot/performance')
}

// ── Risk ──────────────────────────────────────────────────────────────────────

export async function fetchRisk(): Promise<RiskDashboard> {
  return apiFetch('/api/risk')
}

export async function fetchEquityCurve(limit = 200): Promise<{
  count: number; points: EquityPoint[]
}> {
  return apiFetch(`/api/risk/equity?limit=${limit}`)
}

// ── Health ────────────────────────────────────────────────────────────────────

export async function fetchHealth(): Promise<{
  status: string; version: string; database: string; redis: string
}> {
  return apiFetch('/health')
}
