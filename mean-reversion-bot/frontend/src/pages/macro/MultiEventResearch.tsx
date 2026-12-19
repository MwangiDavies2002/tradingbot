import React, { useState, useEffect, useMemo } from 'react';
import {
  BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip, Legend, ResponsiveContainer,
  LineChart, Line, ReferenceLine, Cell,
} from 'recharts';

// ── helpers ──────────────────────────────────────────────────────────────────
const fmtUsd = (x: any) => typeof x === 'number' && isFinite(x) ? `$${x.toFixed(2)}` : '—';
const fmtPct = (x: any, d = 1) => typeof x === 'number' && isFinite(x) ? `${(x * 100).toFixed(d)}%` : '—';
const fmtNum = (x: any, d = 2) => typeof x === 'number' && isFinite(x) ? x.toFixed(d) : '—';

const MODEL_NAMES: Record<string, string> = {
  A: 'CPI-only', B: 'FOMC-only', C: 'NFP-only', D: 'Combined CPI+FOMC+NFP',
};

const MODEL_PLAIN: Record<string, string> = {
  A: 'Trades only on inflation surprises: when US CPI comes in hotter than economists expected, the frozen rule sells gold, expecting the dollar and bond yields to rise.',
  B: 'Trades only on Fed decisions: a rate hike is read as bad for gold (sell), a cut as good for gold (buy), a hold as no trade. Surprise magnitude is not testable because no market-implied expectations dataset was available.',
  C: 'Would trade on jobs-report surprises. Historical consensus figures for payrolls were not available from a verifiable source, so this model has no eligible events yet. The pipeline is ready for a reviewed CSV import.',
  D: 'Trades on all CPI and FOMC events combined. It cannot outperform the single-event models by adding events alone — it only pools their signals.',
};

const VARIANT_NAMES: Record<string, string> = {
  at_release: 'Enter immediately at release',
  confirm_15m: 'Wait for silver confirmation (15 min)',
};

function Plain({ children }: { children: React.ReactNode }) {
  return (
    <p className="text-slate-400 text-sm mt-2 border-l-2 border-blue-800 pl-3">
      <span className="text-blue-400 font-semibold uppercase text-[10px] tracking-wider block mb-0.5">In plain English</span>
      {children}
    </p>
  );
}

// ── main page ────────────────────────────────────────────────────────────────
const MultiEventResearch: React.FC = () => {
  const [runs, setRuns] = useState<any[]>([]);
  const [runId, setRunId] = useState<number | null>(null);
  const [summary, setSummary] = useState<any>(null);
  const [events, setEvents] = useState<any[]>([]);
  const [trades, setTrades] = useState<any[]>([]);
  const [loading, setLoading] = useState(false);
  const [running, setRunning] = useState(false);
  const [tab, setTab] = useState('overview');
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    fetch('/api/macro/exp005/runs')
      .then(r => r.json())
      .then(data => {
        if (Array.isArray(data) && data.length > 0) {
          setRuns(data);
          setRunId(data[0].id);
        }
      })
      .catch(() => setError('Could not reach the Experiment 005 API.'));
  }, []);

  useEffect(() => {
    if (runId == null) return;
    setLoading(true);
    Promise.all([
      fetch(`/api/macro/exp005/runs/${runId}/summary`).then(r => r.json()),
      fetch(`/api/macro/exp005/runs/${runId}/events`).then(r => r.json()),
      fetch(`/api/macro/exp005/runs/${runId}/trades`).then(r => r.json()),
    ])
      .then(([s, e, t]) => {
        setSummary(s.summary);
        setEvents(Array.isArray(e) ? e : []);
        setTrades(Array.isArray(t) ? t : []);
        setLoading(false);
      })
      .catch(() => { setError('Failed to load run data.'); setLoading(false); });
  }, [runId]);

  const runExperiment = async () => {
    setRunning(true);
    setError(null);
    try {
      const res = await fetch('/api/macro/exp005/run', { method: 'POST' });
      const data = await res.json();
      if (data.run_id) {
        const rr = await fetch('/api/macro/exp005/runs').then(r => r.json());
        setRuns(rr);
        setRunId(data.run_id);
      }
    } catch (e) {
      setError('Run failed. Check the backend logs.');
    }
    setRunning(false);
  };

  const closed = useMemo(() => trades.filter(t => !t.no_trade), [trades]);

  const equityCurve = useMemo(() => {
    if (!trades.length) return [];
    const base = trades.find(t => t.model === 'A' && t.entry_variant === 'at_release' && t.r_multiple === 1);
    if (!base) return [];
    let cum = 0;
    return trades
      .filter(t => t.model === 'A' && t.entry_variant === 'at_release' && t.r_multiple === 1 && !t.no_trade)
      .map(t => {
        cum += t.net_pnl || 0;
        return { ts: (t.entry_ts || '').slice(0, 10), equity: Math.round(cum * 100) / 100 };
      });
  }, [trades]);

  const accuracyData = useMemo(() => {
    if (!summary) return [];
    return ['A', 'B', 'C', 'D'].map(m => {
      const d = summary.models?.[m]?.variants?.at_release_R1?.directional || {};
      return {
        name: MODEL_NAMES[m],
        accuracy: d.accuracy != null ? +(d.accuracy * 100).toFixed(1) : null,
        ci_low: d.ci95_low != null ? +(d.ci95_low * 100).toFixed(1) : null,
        ci_high: d.ci95_high != null ? +(d.ci95_high * 100).toFixed(1) : null,
        q: d.q_value_bh,
      };
    });
  }, [summary]);

  const pnlData = useMemo(() => {
    if (!summary) return [];
    return ['A', 'B', 'C', 'D'].map(m => {
      const s = summary.models?.[m]?.variants?.at_release_R1?.simulated || {};
      return { name: MODEL_NAMES[m], net_pnl: s.net_pnl ?? 0, trades: s.trades ?? 0 };
    });
  }, [summary]);

  const horizonData = useMemo(() => {
    if (!events.length) return [];
    const fams = ['CPI', 'FOMC'];
    return [5, 15, 30, 60, 240, 1440].map(w => {
      const row: any = { name: w < 60 ? `${w}m` : w < 1440 ? `${w / 60}h` : '24h' };
      for (const f of fams) {
        const rets = events
          .filter(e => e.family === f && e.reaction?.[`return_${w}m`] != null)
          .map(e => e.reaction[`return_${w}m`]);
        row[f] = rets.length ? +(rets.reduce((a: number, b: number) => a + b, 0) / rets.length * 100).toFixed(4) : null;
      }
      return row;
    });
  }, [events]);

  const confirmData = useMemo(() => {
    if (!summary || !events.length) return [];
    // Compare entry variants per model (1:1) — confirmation effect.
    return ['A', 'B', 'D'].map(m => {
      const at = summary.models?.[m]?.variants?.at_release_R1?.simulated || {};
      const cf = summary.models?.[m]?.variants?.confirm_15m_R1?.simulated || {};
      return {
        name: MODEL_NAMES[m],
        'Enter at release': at.net_pnl ?? 0,
        'Wait for confirmation': cf.net_pnl ?? 0,
      };
    });
  }, [summary, events]);

  const renderOverview = () => (
    <div className="space-y-6">
      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        {['A', 'B', 'C'].map(m => {
          const sim = summary?.models?.[m]?.variants?.at_release_R1?.simulated || {};
          const dir = summary?.models?.[m]?.variants?.at_release_R1?.directional || {};
          const counts = summary?.counts?.[{ A: 'CPI', B: 'FOMC', C: 'NFP' }[m] ?? ''] || {};
          return (
            <div key={m} className="bg-slate-800 p-5 rounded-lg border border-slate-700">
              <div className="flex justify-between items-start mb-3">
                <div>
                  <h3 className="text-lg font-bold text-blue-400">{`Model ${m}: ${MODEL_NAMES[m]}`}</h3>
                  <p className="text-slate-500 text-xs mt-1">{MODEL_PLAIN[m]}</p>
                </div>
              </div>
              <div className="grid grid-cols-3 gap-2 text-center">
                <div className="bg-slate-900 p-2 rounded">
                  <span className="block text-[10px] text-slate-500 uppercase">Net P/L (1:1)</span>
                  <span className={`font-bold ${((sim.net_pnl ?? 0) >= 0) ? 'text-green-400' : 'text-red-400'}`}>{fmtUsd(sim.net_pnl)}</span>
                </div>
                <div className="bg-slate-900 p-2 rounded">
                  <span className="block text-[10px] text-slate-500 uppercase">Accuracy</span>
                  <span className="font-bold">{fmtPct(dir.accuracy)}</span>
                </div>
                <div className="bg-slate-900 p-2 rounded">
                  <span className="block text-[10px] text-slate-500 uppercase">Events</span>
                  <span className="font-bold">{counts.scheduled ?? 0}</span>
                </div>
              </div>
            </div>
          );
        })}
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
        <div className="bg-slate-800 p-5 rounded-lg border border-slate-700">
          <h3 className="font-semibold mb-1">Directional Accuracy vs Coin Flip (enter at release, 1:1)</h3>
          <Plain>
            How often each model guessed the direction of gold's next 1-hour move correctly,
            compared with a coin flip (50%). The whiskers are 95% confidence bands: if the band
            straddles 50%, the accuracy is not statistically distinguishable from luck at this
            sample size. q-values are corrected for testing many combinations at once.
          </Plain>
          <ResponsiveContainer width="100%" height={260}>
            <BarChart data={accuracyData}>
              <CartesianGrid strokeDasharray="3 3" stroke="#334155" vertical={false} />
              <XAxis dataKey="name" stroke="#94a3b8" tick={{ fontSize: 11 }} />
              <YAxis domain={[0, 100]} stroke="#94a3b8" unit="%" />
              <Tooltip formatter={(v: any) => `${v}%`} />
              <ReferenceLine y={50} stroke="#f59e0b" strokeDasharray="4 4" label={{ value: 'coin flip', fill: '#f59e0b', fontSize: 10 }} />
              <Bar dataKey="accuracy" name="accuracy %">
                {accuracyData.map((d, i) => <Cell key={i} fill={d.accuracy != null && d.accuracy > 50 ? '#10b981' : '#64748b'} />)}
              </Bar>
            </BarChart>
          </ResponsiveContainer>
          <div className="text-xs text-slate-500 mt-1">
            {accuracyData.map(d => d.q != null ? `${d.name}: q=${d.q}` : null).filter(Boolean).join(' • ')}
          </div>
        </div>

        <div className="bg-slate-800 p-5 rounded-lg border border-slate-700">
          <h3 className="font-semibold mb-1">Hypothetical Net Dollar P/L (enter at release, 1:1, 0.1 lots)</h3>
          <Plain>
            Total simulated profit or loss across all events if you had taken every signal with a
            fixed 0.1-lot position, after spread, commission and slippage. Negative bars mean the
            model would have lost money in total — this includes trading costs, which is why a
            model can guess right more often than not and still lose.
          </Plain>
          <ResponsiveContainer width="100%" height={260}>
            <BarChart data={pnlData}>
              <CartesianGrid strokeDasharray="3 3" stroke="#334155" vertical={false} />
              <XAxis dataKey="name" stroke="#94a3b8" tick={{ fontSize: 11 }} />
              <YAxis stroke="#94a3b8" />
              <Tooltip formatter={(v: any) => fmtUsd(v)} />
              <ReferenceLine y={0} stroke="#64748b" />
              <Bar dataKey="net_pnl" name="net P/L ($)">
                {pnlData.map((d, i) => <Cell key={i} fill={d.net_pnl >= 0 ? '#10b981' : '#ef4444'} />)}
              </Bar>
            </BarChart>
          </ResponsiveContainer>
        </div>
      </div>

      {summary?.counts && (
        <div className="bg-slate-800 p-5 rounded-lg border border-slate-700">
          <h3 className="font-semibold mb-3">Data coverage and exclusions</h3>
          <Plain>
            For each event family: how many scheduled events exist in the dataset, how many had a
            verifiable consensus figure (needed to compute a surprise), how many had gold price
            data, and why the rest were excluded. Excluded events are never silently dropped.
          </Plain>
          <table className="w-full text-left text-sm mt-3">
            <thead>
              <tr className="border-b border-slate-700 text-slate-400 text-xs">
                <th className="pb-2">Event family</th>
                <th className="pb-2">Scheduled</th>
                <th className="pb-2">Surprise-eligible</th>
                <th className="pb-2">With gold price data</th>
                <th className="pb-2">Exclusion reasons</th>
              </tr>
            </thead>
            <tbody>
              {Object.entries(summary.counts).map(([fam, c]: [string, any]) => (
                <tr key={fam} className="border-b border-slate-700/50">
                  <td className="py-2 font-semibold">{fam}</td>
                  <td className="py-2 font-mono">{c.scheduled}</td>
                  <td className="py-2 font-mono">{c.surprise_eligible}</td>
                  <td className="py-2 font-mono">{c.with_market_data}</td>
                  <td className="py-2 text-xs text-slate-400">
                    {Object.entries(c.excluded || {}).map(([k, v]: any) => `${k}: ${v}`).join(', ') || '—'}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {summary?.data?.limitations && (
            <div className="mt-3 text-xs text-slate-400">
              <span className="text-yellow-400 font-semibold block mb-1">Documented limitations</span>
              <ul className="list-disc pl-5 space-y-0.5">
                {summary.data.limitations.map((l: string, i: number) => <li key={i}>{l}</li>)}
              </ul>
            </div>
          )}
        </div>
      )}
    </div>
  );

  const renderEventTab = (fam: string) => {
    const famEvents = events.filter(e => e.family === fam);
    const model = { CPI: 'A', FOMC: 'B', NFP: 'C' }[fam] ?? '';
    const variants = summary?.models?.[model]?.variants || {};
    const banner: Record<string, React.ReactNode> = {
      CPI: (
        <p>
          All {summary?.counts?.CPI?.scheduled ?? 0} scheduled CPI releases were tested with real
          surprise data (actual vs economists' consensus). Rows marked "No signal" had actual
          exactly equal to consensus, so the frozen rule takes no direction.
        </p>
      ),
      FOMC: (
        <p>
          25 Fed decisions were tested. Because no market-implied expectations dataset was
          available, surprise magnitude could NOT be tested — each event is "direction-only":
          the frozen rule sells gold after a rate HIKE, buys after a CUT, and stands aside on a
          HOLD (11 of the 25 meetings, marked "Hold — no trade"). Every row also shows gold's
          actual measured reaction. "Surprise: excluded" below does NOT mean the event was
          skipped — the trade simulation still ran on decision direction.
        </p>
      ),
      NFP: (
        <div>
          <p>
            <strong>Why this tab is empty:</strong> nonfarm-payroll releases need a historical
            consensus figure to compute a surprise, and no verifiable historical consensus source
            was reachable. Per the experiment rules (never substitute actuals for consensus), zero
            NFP events were eligible, so no NFP trades were simulated.
          </p>
          <p className="mt-2">
            <strong>What about earlier tests?</strong> Experiments 001–004 were CPI-only — NFP and
            FOMC were never tested before Experiment 005, so there are no earlier NFP/FOMC results
            anywhere in the system. The pipeline is ready: import a reviewed payroll-consensus CSV
            and re-run to populate this tab.
          </p>
        </div>
      ),
    };
    return (
      <div className="space-y-6">
        <div className="p-4 bg-blue-900/20 border-l-4 border-blue-500 rounded">
          <h3 className="text-sm font-bold text-blue-400 mb-1 uppercase tracking-wider">In plain English — {fam}</h3>
          <div className="text-slate-300 text-sm space-y-1">
            <p>{MODEL_PLAIN[model]}</p>
            <div>{banner[fam]}</div>
          </div>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          {Object.entries(variants).map(([key, v]: [string, any]) => (
            <div key={key} className="bg-slate-800 p-4 rounded-lg border border-slate-700">
              <h4 className="text-sm font-semibold text-slate-300 mb-2">{key.replace('_R', ' • R').replace('at_release', 'At release').replace('confirm_15m', 'Confirmed')}</h4>
              <div className="grid grid-cols-2 gap-2 text-center text-xs">
                <div className="bg-slate-900 p-2 rounded">
                  <span className="block text-[10px] text-slate-500">Trades</span>
                  <span className="font-bold">{v.simulated?.trades ?? 0}</span>
                </div>
                <div className="bg-slate-900 p-2 rounded">
                  <span className="block text-[10px] text-slate-500">Win rate</span>
                  <span className="font-bold">{fmtPct(v.simulated?.win_rate)}</span>
                </div>
                <div className="bg-slate-900 p-2 rounded">
                  <span className="block text-[10px] text-slate-500">Net P/L</span>
                  <span className={`font-bold ${((v.simulated?.net_pnl ?? 0) >= 0) ? 'text-green-400' : 'text-red-400'}`}>{fmtUsd(v.simulated?.net_pnl)}</span>
                </div>
                <div className="bg-slate-900 p-2 rounded">
                  <span className="block text-[10px] text-slate-500">Profit factor</span>
                  <span className="font-bold">{fmtNum(v.simulated?.profit_factor)}</span>
                </div>
              </div>
            </div>
          ))}
        </div>

        {fam !== 'NFP' && (
          <div className="bg-slate-800 p-5 rounded-lg border border-slate-700">
            <h3 className="font-semibold mb-1">Average gold move after each {fam} release</h3>
            <Plain>
              The average percentage move of gold, from the last price before the release to the
              price at each later horizon (5 minutes up to 24 hours). Positive bars mean gold
              drifted up on average after these events; negative bars mean down. The 5-30 minute
              bars come from tick data, so they are genuine 5-30 minute reactions, not hourly
              approximations.
            </Plain>
            <ResponsiveContainer width="100%" height={260}>
              <BarChart data={horizonData}>
                <CartesianGrid strokeDasharray="3 3" stroke="#334155" vertical={false} />
                <XAxis dataKey="name" stroke="#94a3b8" />
                <YAxis stroke="#94a3b8" />
                <Tooltip formatter={(v: any, n: any) => [`${v}%`, n]} />
                <Legend />
                <ReferenceLine y={0} stroke="#64748b" />
                <Bar dataKey="CPI" fill="#3b82f6" />
                <Bar dataKey="FOMC" fill="#a855f7" />
              </BarChart>
            </ResponsiveContainer>
          </div>
        )}

        <div className="bg-slate-800 p-5 rounded-lg border border-slate-700 overflow-x-auto">
          <h3 className="font-semibold mb-3">{fam} event history — inputs, reactions, and simulated outcome</h3>
          <Plain>
            Every event, its actual and consensus figures, the surprise, gold's reaction, and what
            the frozen trading rule did. "Excluded" rows had missing data and were removed before
            any statistics were computed.
          </Plain>
          <table className="w-full text-left text-xs mt-3">
            <thead>
              <tr className="border-b border-slate-700 text-slate-400">
                <th className="pb-2">Date (UTC)</th>
                <th className="pb-2">Component</th>
                <th className="pb-2">Actual</th>
                <th className="pb-2">Consensus</th>
                <th className="pb-2">Surprise</th>
                <th className="pb-2">1h move</th>
                <th className="pb-2">Split</th>
                <th className="pb-2">Status</th>
              </tr>
            </thead>
            <tbody>
              {famEvents.map(e => (
                <tr key={e.id} className="border-b border-slate-700/50">
                  <td className="py-1.5 font-mono">{(e.scheduled_ts || '').slice(0, 16)}</td>
                  <td className="py-1.5">{e.component}</td>
                  <td className="py-1.5 font-mono">{e.actual ?? '—'}</td>
                  <td className="py-1.5 font-mono">{e.consensus ?? '—'}</td>
                  <td className={`py-1.5 font-mono ${(e.surprise ?? 0) > 0 ? 'text-green-400' : (e.surprise ?? 0) < 0 ? 'text-red-400' : ''}`}>{e.surprise != null ? e.surprise.toFixed(2) : '—'}</td>
                  <td className="py-1.5 font-mono">{e.reaction?.return_60m != null ? fmtPct(e.reaction.return_60m, 3) : '—'}</td>
                  <td className="py-1.5 text-slate-500">{e.split || '—'}</td>
                  <td className="py-1.5">
                    {e.eligible
                      ? <span className="text-green-500 uppercase text-[10px] font-bold">Eligible</span>
                      : e.reaction?.ref_price != null
                        ? <span className="text-sky-400 text-[10px]" title={e.exclusion_reason}>Direction-only (no consensus data)</span>
                        : <span className="text-yellow-500 text-[10px]" title={e.exclusion_reason}>Excluded: {e.exclusion_reason}</span>}
                  </td>
                </tr>
              ))}
              {famEvents.length === 0 && (
                <tr><td colSpan={8} className="py-6 text-center text-slate-500 italic">No {fam} events in this run.</td></tr>
              )}
            </tbody>
          </table>
        </div>
      </div>
    );
  };

  const renderCrossAsset = () => (
    <div className="space-y-6">
      <div className="bg-slate-800 p-5 rounded-lg border border-slate-700">
        <h3 className="font-semibold mb-1">Does waiting for silver confirmation help?</h3>
        <Plain>
          Two frozen entry rules compared: buying/selling the moment the news drops, versus
          waiting up to 15 minutes for silver to move in the same direction first (then entering).
          A taller "wait" bar means the confirmation filter made money instead of losing it; a
          shorter bar means it just missed good trades. Silver is the only confirmation instrument
          with minute-level history here; the US 2y/10y yields and the dollar index are daily
          (FRED), so they act as prior-day context, not intraday triggers.
        </Plain>
        <ResponsiveContainer width="100%" height={280}>
          <BarChart data={confirmData}>
            <CartesianGrid strokeDasharray="3 3" stroke="#334155" vertical={false} />
            <XAxis dataKey="name" stroke="#94a3b8" tick={{ fontSize: 11 }} />
            <YAxis stroke="#94a3b8" />
            <Tooltip formatter={(v: any) => fmtUsd(v)} />
            <Legend />
            <ReferenceLine y={0} stroke="#64748b" />
            <Bar dataKey="Enter at release" fill="#ef4444" />
            <Bar dataKey="Wait for confirmation" fill="#10b981" />
          </BarChart>
        </ResponsiveContainer>
      </div>

      <div className="bg-slate-800 p-5 rounded-lg border border-slate-700 overflow-x-auto">
        <h3 className="font-semibold mb-3">Per-event confirmation signals (pre-release, strictly before the release)</h3>
        <Plain>
          What each confirmation market did BEFORE the release: silver over the prior hour
          (minute data), and the US 2-year, 10-year and dollar index over the prior trading day
          (daily data). Positive means the instrument rose. These are the only inputs the
          "confirmation" entry rule is allowed to use — nothing after the release.
        </Plain>
        <table className="w-full text-left text-xs mt-3">
          <thead>
            <tr className="border-b border-slate-700 text-slate-400">
              <th className="pb-2">Date (UTC)</th>
              <th className="pb-2">Family</th>
              <th className="pb-2">Silver -60m</th>
              <th className="pb-2">US2Y prev day</th>
              <th className="pb-2">US10Y prev day</th>
              <th className="pb-2">Dollar idx prev day</th>
            </tr>
          </thead>
          <tbody>
            {events.slice(0, 40).map(e => (
              <tr key={e.id} className="border-b border-slate-700/50">
                <td className="py-1.5 font-mono">{(e.scheduled_ts || '').slice(0, 16)}</td>
                <td className="py-1.5">{e.family}</td>
                <td className="py-1.5 font-mono">{fmtPct(e.confirmation?.pre_silver_60m, 3)}</td>
                <td className="py-1.5 font-mono">{fmtPct(e.confirmation?.pre_us2y_daily, 3)}</td>
                <td className="py-1.5 font-mono">{fmtPct(e.confirmation?.pre_us10y_daily, 3)}</td>
                <td className="py-1.5 font-mono">{fmtPct(e.confirmation?.pre_dxy_daily, 3)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );

  const renderTrading = () => {
    const variantKeys = Object.keys(summary?.models?.A?.variants || {});
    return (
      <div className="space-y-6">
        <div className="bg-slate-800 p-5 rounded-lg border border-slate-700">
          <h3 className="font-semibold mb-1">Model A (CPI) equity curve — enter at release, 1:1, 0.1 lots</h3>
          <Plain>
            Cumulative simulated profit and loss, trade by trade, in date order. A falling line is a
            losing streak; the deepest drop below a previous peak is the maximum drawdown. This is a
            simulation with assumed costs, not executed trading.
          </Plain>
          <ResponsiveContainer width="100%" height={280}>
            <LineChart data={equityCurve}>
              <CartesianGrid strokeDasharray="3 3" stroke="#334155" vertical={false} />
              <XAxis dataKey="ts" stroke="#94a3b8" tick={{ fontSize: 10 }} />
              <YAxis stroke="#94a3b8" />
              <Tooltip formatter={(v: any) => fmtUsd(v)} />
              <ReferenceLine y={0} stroke="#64748b" />
              <Line dataKey="equity" stroke="#3b82f6" dot={false} strokeWidth={2} />
            </LineChart>
          </ResponsiveContainer>
        </div>

        <div className="bg-slate-800 p-5 rounded-lg border border-slate-700 overflow-x-auto">
          <h3 className="font-semibold mb-3">All variants — risk/reward 1:1, 1:2, 1:3 x entry rule</h3>
          <Plain>
            Every frozen combination: how much risk was taken per trade (the stop), how much reward
            was targeted, and when the trade was entered. Wider reward targets win less often but
            win bigger; the "expectancy" column is the average dollar result per trade and is the
            single most honest number on this page.
          </Plain>
          <table className="w-full text-left text-xs mt-3">
            <thead>
              <tr className="border-b border-slate-700 text-slate-400">
                <th className="pb-2">Model</th>
                <th className="pb-2">Variant</th>
                <th className="pb-2">R</th>
                <th className="pb-2">Trades</th>
                <th className="pb-2">Win rate</th>
                <th className="pb-2">Avg win</th>
                <th className="pb-2">Avg loss</th>
                <th className="pb-2">Expectancy</th>
                <th className="pb-2">Profit factor</th>
                <th className="pb-2">Max drawdown</th>
                <th className="pb-2">Net P/L</th>
              </tr>
            </thead>
            <tbody>
              {['A', 'B', 'C', 'D'].flatMap(m =>
                variantKeys.map(k => {
                  const v = summary?.models?.[m]?.variants?.[k];
                  if (!v) return null;
                  const s = v.simulated || {};
                  const [variant, r] = [k.split('_R')[0] ?? '', k.split('_R')[1] ?? ''];
                  return (
                    <tr key={`${m}-${k}`} className="border-b border-slate-700/50">
                      <td className="py-1.5">{m}: {MODEL_NAMES[m]}</td>
                      <td className="py-1.5">{VARIANT_NAMES[variant ?? ''] || variant}</td>
                      <td className="py-1.5 font-mono">{r}</td>
                      <td className="py-1.5 font-mono">{s.trades ?? 0}</td>
                      <td className="py-1.5 font-mono">{fmtPct(s.win_rate)}</td>
                      <td className="py-1.5 font-mono text-green-400">{fmtUsd(s.avg_win)}</td>
                      <td className="py-1.5 font-mono text-red-400">{fmtUsd(s.avg_loss)}</td>
                      <td className={`py-1.5 font-mono font-bold ${((s.expectancy ?? 0) >= 0) ? 'text-green-400' : 'text-red-400'}`}>{fmtUsd(s.expectancy)}</td>
                      <td className="py-1.5 font-mono">{fmtNum(s.profit_factor)}</td>
                      <td className="py-1.5 font-mono text-red-400">{fmtUsd(-(s.max_drawdown ?? 0))}</td>
                      <td className={`py-1.5 font-mono ${((s.net_pnl ?? 0) >= 0) ? 'text-green-400' : 'text-red-400'}`}>{fmtUsd(s.net_pnl)}</td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>

        {summary?.models?.A?.variants?.at_release_R1?.by_split && (
          <div className="bg-slate-800 p-5 rounded-lg border border-slate-700 overflow-x-auto">
            <h3 className="font-semibold mb-3">Chronological split results (Model A, enter at release, 1:1)</h3>
            <Plain>
              The timeline was frozen in advance into three periods: development (where a pattern
              was first looked at), validation, and test (untouched until the end). A real edge
              must survive in the test period. A model that only wins in the development period is
              overfit to the past — this is the single most common way research fools itself.
            </Plain>
            <table className="w-full text-left text-xs mt-3">
              <thead>
                <tr className="border-b border-slate-700 text-slate-400">
                  <th className="pb-2">Split</th>
                  <th className="pb-2">Period</th>
                  <th className="pb-2">Trades</th>
                  <th className="pb-2">Win rate</th>
                  <th className="pb-2">Net P/L</th>
                  <th className="pb-2">Expectancy</th>
                </tr>
              </thead>
              <tbody>
                {Object.entries(summary.models.A.variants.at_release_R1.by_split).map(([sp, v]: [string, any]) => (
                  <tr key={sp} className="border-b border-slate-700/50">
                    <td className="py-1.5 capitalize">{sp}</td>
                    <td className="py-1.5 font-mono text-slate-400">{(summary as any)?.data?.splits?.[sp]?.join(' .. ') || ''}</td>
                    <td className="py-1.5 font-mono">{v.simulated?.trades ?? 0}</td>
                    <td className="py-1.5 font-mono">{fmtPct(v.simulated?.win_rate)}</td>
                    <td className={`py-1.5 font-mono ${((v.simulated?.net_pnl ?? 0) >= 0) ? 'text-green-400' : 'text-red-400'}`}>{fmtUsd(v.simulated?.net_pnl)}</td>
                    <td className={`py-1.5 font-mono ${((v.simulated?.expectancy ?? 0) >= 0) ? 'text-green-400' : 'text-red-400'}`}>{fmtUsd(v.simulated?.expectancy)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {summary?.dollar_scenarios && (
          <div className="bg-slate-800 p-5 rounded-lg border border-slate-700">
            <h3 className="font-semibold mb-3">Dollar-equivalent results (fixed 0.1 lot, model A enter-at-release 1:1 total)</h3>
            <Plain>
              The same simulated result expressed against different starting account sizes. A fixed
              0.1-lot position loses $2.75 in costs every trade regardless of account size, so
              small accounts feel the same percentage pain as large ones at this position size.
              These are hypothetical, not executed results.
            </Plain>
            <div className="grid grid-cols-2 md:grid-cols-4 gap-3 mt-3">
              {Object.entries(summary.dollar_scenarios.A || {}).map(([label, s]: [string, any]) => (
                <div key={label} className="bg-slate-900 p-3 rounded text-center">
                  <span className="block text-[10px] text-slate-500 uppercase">Start {label}</span>
                  <span className={`text-lg font-bold ${((s.return_pct_at_base_lots ?? 0) >= 0) ? 'text-green-400' : 'text-red-400'}`}>
                    {fmtPct(s.return_pct_at_base_lots / 100)}
                  </span>
                </div>
              ))}
            </div>
          </div>
        )}
      </div>
    );
  };

  const renderComparison = () => (
    <div className="space-y-6">
      <div className="bg-slate-800 p-5 rounded-lg border border-slate-700 overflow-x-auto">
        <h3 className="font-semibold mb-3">Model comparison — all directional tests (enter at release, all horizons via accuracy of 60m outcome)</h3>
        <Plain>
          Side-by-side verdicts. "Baseline" is a coin flip. "p" asks: if the model were truly a
          coin flip, how unlikely is this result? "q" is the p-value after accounting for the many
          combinations tested (Benjamini-Hochberg) — only q below 0.05 counts as surviving the
          multiple-comparison correction.
        </Plain>
        <table className="w-full text-left text-xs mt-3">
          <thead>
            <tr className="border-b border-slate-700 text-slate-400">
              <th className="pb-2">Model</th>
              <th className="pb-2">Predictions</th>
              <th className="pb-2">Accuracy</th>
              <th className="pb-2">95% CI</th>
              <th className="pb-2">p</th>
              <th className="pb-2">q (BH)</th>
              <th className="pb-2">Verdict (frozen rubric)</th>
            </tr>
          </thead>
          <tbody>
            {['A', 'B', 'C', 'D'].map(m => {
              const d = summary?.models?.[m]?.variants?.at_release_R1?.directional || {};
              const verdict = classifyModel(m, d, summary);
              return (
                <tr key={m} className="border-b border-slate-700/50">
                  <td className="py-2 font-semibold">{m}: {MODEL_NAMES[m]}</td>
                  <td className="py-2 font-mono">{d.predictions ?? 0}</td>
                  <td className="py-2 font-mono">{fmtPct(d.accuracy)}</td>
                  <td className="py-2 font-mono text-slate-400">{fmtPct(d.ci95_low)} – {fmtPct(d.ci95_high)}</td>
                  <td className="py-2 font-mono">{fmtNum(d.p_value, 3)}</td>
                  <td className="py-2 font-mono">{fmtNum(d.q_value_bh, 3)}</td>
                  <td className="py-2">
                    <span className={`text-[10px] px-2 py-1 rounded font-bold uppercase ${
                      verdict === 'Insufficient data' ? 'bg-slate-700 text-slate-400' :
                      verdict === 'No demonstrated edge' ? 'bg-red-900/50 text-red-400' :
                      verdict === 'Promising but unproven' ? 'bg-yellow-900/50 text-yellow-400' :
                      'bg-green-900/50 text-green-400'
                    }`}>{verdict}</span>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      <div className="bg-slate-800 p-5 rounded-lg border border-slate-700">
        <h3 className="font-semibold mb-3">Per-model plain summaries</h3>
        <div className="space-y-3">
          {['A', 'B', 'C', 'D'].map(m => {
            const sim = summary?.models?.[m]?.variants?.at_release_R1?.simulated || {};
            return (
              <div key={m} className="p-4 bg-slate-900/50 rounded border border-slate-700">
                <h4 className="font-semibold text-slate-200">Model {m}: {MODEL_NAMES[m]}</h4>
                <p className="text-slate-400 text-sm mt-1">{MODEL_PLAIN[m]}</p>
                <p className="text-slate-300 text-sm mt-2">
                  Over {sim.trades ?? 0} simulated trades: win rate {fmtPct(sim.win_rate)},
                  expectancy {fmtUsd(sim.expectancy)} per trade, total {fmtUsd(sim.net_pnl)},
                  profit factor {fmtNum(sim.profit_factor)}, max drawdown {fmtUsd(-(sim.max_drawdown ?? 0))}.
                </p>
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );

  function classifyModel(m: string, d: any, s: any): string {
    const counts = s?.counts?.[{ A: 'CPI', B: 'FOMC', C: 'NFP', D: 'CPI' }[m] ?? ''] || {};
    const eligible = m === 'D'
      ? (s?.counts?.CPI?.surprise_eligible || 0) + (s?.counts?.FOMC?.scheduled || 0)
      : (counts.surprise_eligible || 0) + (m === 'B' ? (counts.with_market_data || 0) : 0);
    if (m === 'C' || eligible < 10) return 'Insufficient data';
    if (d.accuracy == null) return 'Insufficient data';
    const test = s?.models?.[m]?.variants?.at_release_R1?.by_split?.test;
    const testTrades = test?.simulated?.trades ?? 0;
    const testExp = test?.simulated?.expectancy;
    if ((d.q_value_bh ?? 1) < 0.05 && d.accuracy > 0.5) {
      const sim = s?.models?.[m]?.variants?.at_release_R1?.simulated || {};
      if (testTrades >= 5) {
        if ((testExp ?? -1) > 0) return 'Worth prospective paper testing';
        return 'No demonstrated edge (out-of-sample negative)';
      }
      if ((sim.expectancy ?? -1) > 0) return 'Promising but unproven';
      return 'No demonstrated edge';
    }
    return 'No demonstrated edge';
  }

  const tabs = [
    { id: 'overview', label: 'Overview' },
    { id: 'cpi', label: 'CPI Report' },
    { id: 'fomc', label: 'FOMC Report' },
    { id: 'nfp', label: 'NFP Report' },
    { id: 'cross', label: 'Cross-Asset Confirmation' },
    { id: 'trading', label: 'Trading Performance' },
    { id: 'compare', label: 'Comparison' },
  ];

  return (
    <div className="p-6 bg-slate-900 text-white min-h-screen">
      <div className="flex justify-between items-start mb-6">
        <div>
          <h1 className="text-3xl font-bold">Experiment 005 — Multi-Event Macro Research</h1>
          <p className="text-slate-400 text-sm mt-1">
            CPI vs FOMC vs NFP on XAUUSD • frozen rules, chronological splits, cost-adjusted simulation • simulation only, no live trading
          </p>
        </div>
        <div className="flex items-center gap-3">
          {runs.length > 0 && (
            <select
              value={runId ?? ''}
              onChange={e => setRunId(Number(e.target.value))}
              className="bg-slate-800 border border-slate-700 rounded px-3 py-2 text-sm"
            >
              {runs.map(r => <option key={r.id} value={r.id}>Run #{r.id} — {r.status}</option>)}
            </select>
          )}
          <button
            onClick={runExperiment}
            disabled={running}
            className="bg-blue-600 hover:bg-blue-500 disabled:opacity-50 px-4 py-2 rounded text-sm font-bold"
          >
            {running ? 'Running...' : 'Run New Experiment'}
          </button>
        </div>
      </div>

      {error && <div className="bg-red-900/30 border border-red-700 p-3 rounded mb-4 text-sm text-red-300">{error}</div>}

      {loading ? (
        <div className="flex flex-col items-center justify-center h-64 bg-slate-800 rounded-lg">
          <div className="animate-spin rounded-full h-10 w-10 border-b-2 border-blue-500 mb-4"></div>
          <p className="text-slate-400">Loading experiment data...</p>
        </div>
      ) : !summary ? (
        (() => {
          const sel = runs.find(r => r.id === runId);
          return (
            <div className="bg-slate-800 p-10 rounded-lg text-center">
              {sel && sel.status !== 'COMPLETED' ? (
                <>
                  <p className="text-yellow-400 font-semibold mb-2">
                    Run #{sel.id} finished with status: {sel.status}
                  </p>
                  <p className="text-slate-400 text-sm">{sel.error_message || 'This run produced no results. Pick a COMPLETED run from the dropdown above.'}</p>
                </>
              ) : (
                <p className="text-slate-400">No Experiment 005 results for this run. Pick a COMPLETED run from the dropdown above, or click "Run New Experiment".</p>
              )}
            </div>
          );
        })()
      ) : (
        <>
          <div className="flex gap-2 mb-6 flex-wrap">
            {tabs.map(t => (
              <button
                key={t.id}
                onClick={() => setTab(t.id)}
                className={`px-4 py-1.5 rounded-full text-sm font-medium transition ${
                  tab === t.id ? 'bg-blue-600 text-white' : 'bg-slate-800 text-slate-400 hover:bg-slate-700'
                }`}
              >
                {t.label}
              </button>
            ))}
          </div>
          {tab === 'overview' && renderOverview()}
          {tab === 'cpi' && renderEventTab('CPI')}
          {tab === 'fomc' && renderEventTab('FOMC')}
          {tab === 'nfp' && renderEventTab('NFP')}
          {tab === 'cross' && renderCrossAsset()}
          {tab === 'trading' && renderTrading()}
          {tab === 'compare' && renderComparison()}
        </>
      )}
    </div>
  );
};

export default MultiEventResearch;
