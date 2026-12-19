import React, { useState, useEffect } from 'react';
import ProspectiveResults from './ProspectiveResults';
import { 
  LineChart, Line, XAxis, YAxis, CartesianGrid, Tooltip, Legend, ResponsiveContainer,
  BarChart, Bar, Cell
} from 'recharts';

const GLOSSARY: Record<string, { term: string, simple: string, measures: string, why: string }> = {
  correlation: {
    term: "Correlation",
    simple: "How strongly two things move together.",
    measures: "The linear relationship between two variables (e.g., Surprise vs. Gold Price).",
    why: "Helps you understand if a specific economic surprise consistently leads to a predictable market direction."
  },
  p_value: {
    term: "P-value",
    simple: "How likely this result is due to pure luck.",
    measures: "The probability that the observed relationship happened by chance.",
    why: "A low p-value (under 0.05) gives you more confidence that the relationship is real, not just a random coincidence."
  },
  mfe: {
    term: "Maximum Favorable Excursion (MFE)",
    simple: "The 'best' the trade looked.",
    measures: "The maximum price move in your favor after the event.",
    why: "Shows you the potential profit ceiling for this type of event."
  },
  mae: {
    term: "Maximum Adverse Excursion (MAE)",
    simple: "The 'worst' the trade looked.",
    measures: "The maximum price move against you after the event.",
    why: "Crucial for setting stop-losses. If the MAE is usually large, you need a wider stop."
  },
  sample_size: {
    term: "Sample Size (n)",
    simple: "How much data we have.",
    measures: "The number of historical events analyzed.",
    why: "Small samples (e.g., n < 10) are unreliable. More data equals more reliable findings."
  },
  standardized_surprise: {
    term: "Standardized Surprise",
    simple: "How 'shocking' the news was.",
    measures: "How many standard deviations the actual value was from the forecast.",
    why: "Allows comparing different events (e.g., NFP vs CPI) on the same scale of 'market shock'."
  }
};

// Safe formatters: older reports stored partial results, so every numeric
// read from a report must tolerate missing/undefined values.
const fmtPct = (x: any, digits = 4) =>
  typeof x === 'number' && isFinite(x) ? `${(x * 100).toFixed(digits)}%` : 'N/A';
const fmtNum = (x: any, digits = 3) =>
  typeof x === 'number' && isFinite(x) ? x.toFixed(digits) : 'N/A';
const fmtUsd = (x: any) =>
  typeof x === 'number' && isFinite(x) ? `$${x.toFixed(2)}` : '—';

const TermExplanation: React.FC<{ termKey: string, children: React.ReactNode }> = ({ termKey, children }) => {  const [show, setShow] = useState(false);
  const info = GLOSSARY[termKey];
  if (!info) return <>{children}</>;

  return (
    <div className="relative inline-block group">
      <span 
        onMouseEnter={() => setShow(true)}
        onMouseLeave={() => setShow(false)}
        className="border-b border-dotted border-slate-500 cursor-help"
      >
        {children}
      </span>
      {show && (
        <div className="absolute z-50 bottom-full left-0 mb-2 w-64 p-3 bg-slate-700 text-white text-xs rounded shadow-xl border border-slate-600">
          <p className="font-bold text-blue-400 mb-1">{info.term}</p>
          <p className="mb-1"><span className="text-slate-400">Simple:</span> {info.simple}</p>
          <p className="mb-1"><span className="text-slate-400">Measures:</span> {info.measures}</p>
          <p><span className="text-slate-400">Why it matters:</span> {info.why}</p>
        </div>
      )}
    </div>
  );
};

const MacroResearch: React.FC = () => {
  const [events, setEvents] = useState<any[]>([]);
  const [selectedEventId, setSelectedEventId] = useState<number | null>(null);
  const [runs, setRuns] = useState<any[]>([]);
  const [currentRunId, setCurrentRunId] = useState<number | null>(null);
  const [results, setResults] = useState<any | null>(null);
  const [observations, setObservations] = useState<any[]>([]);
  const [loading, setLoading] = useState(false);
  const [importStatus, setImportStatus] = useState<string | null>(null);
  const [view, setView] = useState<'explorer' | 'history' | 'report'>('explorer');
  const [simParams, setSimParams] = useState({
    account_balance: 1000,
    lots: 0.1,
    spread_pips: 2.0,
    commission_per_lot: 5.0,
    slippage_pips: 0.5
  });
  const [simResults, setSimResults] = useState<any | null>(null);

  useEffect(() => {
    fetch('/api/macro/events')
      .then(res => res.json())
      .then(data => {
        if (Array.isArray(data)) setEvents(data);
      })
      .catch(err => console.error("Failed to fetch macro events", err));

    fetch('/api/macro/research/runs')
      .then(res => res.json())
      .then(data => {
        if (Array.isArray(data)) setRuns(data);
      })
      .catch(err => console.error("Failed to fetch research runs", err));
  }, []);

  // Event-level observations carry the hypothetical dollar value of each
  // position, computed with the trading assumptions below. Refetch whenever
  // the assumptions change so the dollar column always matches the panel.
  useEffect(() => {
    if (currentRunId == null) return;
    const params = new URLSearchParams({
      lots: String(simParams.lots),
      spread_pips: String(simParams.spread_pips),
      commission_per_lot: String(simParams.commission_per_lot),
      slippage_pips: String(simParams.slippage_pips),
      account_balance: String(simParams.account_balance),
    });
    fetch(`/api/macro/research/runs/${currentRunId}/observations?${params}`)
      .then(res => res.json())
      .then(data => {
        if (Array.isArray(data)) setObservations(data);
      })
      .catch(err => console.error("Failed to fetch observations", err));
  }, [currentRunId, simParams]);

  const refreshRuns = () => {
    fetch('/api/macro/research/runs')
      .then(res => res.json())
      .then(data => {
        if (Array.isArray(data)) setRuns(data);
      });
  };

  const runResearch = (eventId: number) => {
    setLoading(true);
    setSelectedEventId(eventId);
    fetch(`/api/macro/research/run?event_id=${eventId}&instrument=XAUUSD`, {
      method: 'POST',
    })
      .then(res => res.json())
      .then(data => {
        setLoading(false);
        if (data.run_id) {
            loadRunReport(data.run_id);
            refreshRuns();
        }
      })
      .catch(err => {
        console.error("Research failed", err);
        setLoading(false);
      });
  };

  const loadRunReport = (runId: number) => {
    setLoading(true);
    setCurrentRunId(runId);
    setView('report');
    
    Promise.all([
        fetch(`/api/macro/research/runs/${runId}/results`).then(res => res.json()),
        fetch(`/api/macro/research/runs/${runId}`).then(res => res.json())
    ])
    .then(([resData, runData]) => {
        if (Array.isArray(resData) && resData.length > 0) {
            setResults({ ...resData[0].results_json, run_id: runId, metadata: runData });
        } else {
            const status = runData?.status || 'UNKNOWN';
            setResults({
                error: status === 'COMPLETED'
                    ? "This study finished but stored no summary numbers we can display."
                    : `This study never finished (it stopped with status "${status}"), so there is no report to show. Re-run it from the Event Explorer to get a fresh report.`,
                metadata: runData
            });
        }
        setLoading(false);
    })
    .catch(err => {
        console.error("Failed to load report", err);
        setLoading(false);
    });
  };

  const runSimulation = (symbol: string, entry: number, exit: number, direction: 'long' | 'short') => {
    fetch(`/api/macro/research/simulate-dollar?symbol=${symbol}&entry_price=${entry}&exit_price=${exit}&direction=${direction}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(simParams)
    })
    .then(res => res.json())
    .then(data => setSimResults(data))
    .catch(err => console.error("Simulation failed", err));
  };

  const handleFileUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    if (!e.target.files || e.target.files.length === 0) return;
    const file = e.target.files[0];
    const formData = new FormData();
    formData.append('file', file);

    try {
      const res = await fetch('/api/macro/events/import-csv', {
        method: 'POST',
        body: formData,
      });
      const data = await res.json();
      setImportStatus(`Imported ${data.imported} observations`);
      // Refresh events list
      const evRes = await fetch('/api/macro/events');
      const evData = await evRes.json();
      setEvents(evData);
    } catch (err) {
      setImportStatus("Import failed");
    }
  };

  const renderExplorer = () => (
    <div className="grid grid-cols-1 md:grid-cols-4 gap-6">
        <div className="bg-slate-800 p-4 rounded-lg shadow">
          <h2 className="text-xl font-semibold mb-4 text-blue-400">Event Explorer</h2>
          <div className="space-y-2">
            {events.length === 0 && <p className="text-slate-500 text-sm">No events found. Import data to start.</p>}
            {events.map(event => (
              <button
                key={event.id}
                onClick={() => runResearch(event.id)}
                className={`w-full text-left p-2 rounded transition ${selectedEventId === event.id ? 'bg-blue-600' : 'hover:bg-slate-700'}`}
              >
                {event.name} ({event.country})
              </button>
            ))}
          </div>
        </div>
        <div className="md:col-span-3">
            <div className="bg-slate-800 p-6 rounded-lg shadow h-64 flex items-center justify-center border border-slate-700 border-dashed">
              <p className="text-slate-400 italic">Select an event from the explorer to run a historical research study</p>
            </div>
        </div>
    </div>
  );

  const renderHistory = () => (
    <div className="bg-slate-800 p-6 rounded-lg shadow">
        <h2 className="text-xl font-semibold mb-6 text-blue-400">Research History</h2>
        <div className="overflow-x-auto">
            <table className="w-full text-left">
                <thead>
                    <tr className="border-b border-slate-700 text-slate-400 text-sm">
                        <th className="pb-3 pl-2">ID</th>
                        <th className="pb-3">Title</th>
                        <th className="pb-3">Type</th>
                        <th className="pb-3">Status</th>
                        <th className="pb-3">Date Range</th>
                        <th className="pb-3">Sample (n)</th>
                        <th className="pb-3">Executed</th>
                        <th className="pb-3 pr-2">Action</th>
                    </tr>
                </thead>
                <tbody>
                    {runs.map(run => (
                        <tr key={run.id} className="border-b border-slate-700/50 hover:bg-slate-700/30 transition">
                            <td className="py-3 pl-2 text-slate-500 font-mono text-xs">{run.id}</td>
                            <td className="py-3 font-medium">{run.title}</td>
                            <td className="py-3 text-xs uppercase text-slate-400">{run.research_type}</td>
                            <td className="py-3">
                                <span className={`text-[10px] px-2 py-0.5 rounded uppercase font-bold ${
                                    run.status === 'COMPLETED' ? 'bg-green-900/50 text-green-400' :
                                    run.status === 'FAILED' ? 'bg-red-900/50 text-red-400' :
                                    'bg-blue-900/50 text-blue-400'
                                }`}>
                                    {run.status}
                                </span>
                            </td>
                            <td className="py-3 text-sm text-slate-300">
                                {run.parameters.start_date ? `${run.parameters.start_date.split('T')[0]} - ${run.parameters.end_date.split('T')[0]}` : 'Full History'}
                            </td>
                            <td className="py-3 font-mono text-sm">{run.observations_count || 0}</td>
                            <td className="py-3 text-xs text-slate-500">{new Date(run.created_at).toLocaleString()}</td>
                            <td className="py-3 pr-2">
                                <button 
                                    onClick={() => loadRunReport(run.id)}
                                    className="text-blue-400 hover:text-blue-300 text-sm font-semibold"
                                >
                                    Open Report
                                </button>
                            </td>
                        </tr>
                    ))}
                    {runs.length === 0 && (
                        <tr>
                            <td colSpan={8} className="py-10 text-center text-slate-500 italic">No previous research runs found.</td>
                        </tr>
                    )}
                </tbody>
            </table>
        </div>
    </div>
  );

  const renderReport = () => {
    if (!results) return null;
    const rtype: string = results.metadata?.research_type || '';
    const isExperiment004 = rtype.includes('Prospective') || results.metadata?.title?.includes('Experiment 004');
    const isExperiment003 = rtype.includes('Predictive Validation');
    const isAudit = rtype.includes('Audit');

    const sampleSize = [results.sample_size, results.test?.count, results.metadata?.observations_count]
      .find(v => typeof v === 'number' && v > 0) || 0;

    return (
        <div className="space-y-6">
            <div className="bg-slate-800 p-6 rounded-lg shadow">
              <div className="flex justify-between items-start mb-6">
                <div>
                    <button onClick={() => setView('history')} className="text-blue-400 hover:text-blue-300 text-sm mb-2 flex items-center gap-1">
                        ← Back to History
                    </button>
                    <h2 className="text-2xl font-bold">Research Report: {results.event_name || results.metadata?.title}</h2>
                    <p className="text-slate-400 text-sm mt-1">
                        Run ID: <span className="font-mono">{results.run_id}</span> • 
                        Methodology: <span className="italic">{results.metadata?.research_type || 'Event Study'}</span> •
                        Executed: {results.metadata ? new Date(results.metadata.created_at).toLocaleString() : 'N/A'}
                    </p>
                </div>
                <div className="text-right">
                  <span className="block text-xs text-slate-400 uppercase">
                    <TermExplanation termKey="sample_size">Sample Size</TermExplanation>
                  </span>
                  <span className={`text-lg font-bold ${sampleSize < 10 ? 'text-yellow-500' : 'text-green-400'}`}>
                    n={sampleSize}
                  </span>
                </div>
              </div>

              {isExperiment004 && (
                  <ProspectiveResults runId={results.run_id} />
              )}

              {!isExperiment003 && !isExperiment004 && !isAudit && (
                <>
                <div className="p-4 bg-blue-900/20 border-l-4 border-blue-500 rounded mb-6">
                    <h3 className="text-sm font-bold text-blue-400 mb-1 uppercase tracking-wider">In plain English</h3>
                    <p className="text-slate-300">
                        {(() => {
                            const avg = results.avg_return_60m;
                            const corr = results.correlation_with_surprise;
                            const dirWord = typeof avg === 'number' && avg > 0.0005 ? 'up' : typeof avg === 'number' && avg < -0.0005 ? 'down' : 'barely move';
                            const strength = typeof corr === 'number' && Math.abs(corr) > 0.4 ? 'a fairly strong pattern' : 'a weak, unreliable pattern';
                            const dollars = typeof avg === 'number' ? (avg * 100 * simParams.lots * 100).toFixed(2) : null;
                            return (
                                <>
                                    We looked at every past {results.event_name || 'event'} announcement and watched what gold did in the hour
                                    afterwards. On average, gold moved <span className="font-semibold text-white">{dirWord}</span>
                                    {typeof avg === 'number' && (
                                        <> (about <span className="font-mono">{fmtPct(avg)}</span>
                                        {dollars && <> — roughly {fmtUsd(Math.abs(parseFloat(dollars)))} on a {simParams.lots}-lot trade</>}
                                        </>)
                                    }.
                                    Bigger surprises tended to mean {strength} (correlation {typeof corr === 'number' ? fmtNum(corr, 2) : 'N/A'}).
                                    This is based on {sampleSize} past announcements — it describes what already happened, not a guarantee for the next release.
                                </>
                            );
                        })()}
                    </p>
                </div>
                <div className="grid grid-cols-2 md:grid-cols-4 gap-4 mb-8">
                    <div className="bg-slate-700/50 p-4 rounded border border-slate-600/50">
                    <span className="block text-xs text-slate-400 mb-1">Avg 5m Return</span>
                    <span className={`text-xl font-mono font-bold ${results.avg_return_5m >= 0 ? 'text-green-400' : 'text-red-400'}`}>
                        {fmtPct(results.avg_return_5m)}
                    </span>
                    <span className="block text-[10px] text-slate-500 mt-1">average move 5 minutes after the news</span>
                    </div>
                    <div className="bg-slate-700/50 p-4 rounded border border-slate-600/50">
                    <span className="block text-xs text-slate-400 mb-1">Avg 60m Return</span>
                    <span className={`text-xl font-mono font-bold ${results.avg_return_60m >= 0 ? 'text-green-400' : 'text-red-400'}`}>
                        {fmtPct(results.avg_return_60m)}
                    </span>
                    <span className="block text-[10px] text-slate-500 mt-1">average move 1 hour after the news</span>
                    </div>
                    <div className="bg-slate-700/50 p-4 rounded border border-slate-600/50">
                    <span className="block text-xs text-slate-400 mb-1">
                        <TermExplanation termKey="correlation">Surprise Corr</TermExplanation>
                    </span>
                    <span className="text-xl font-mono font-bold text-cyan-400">{fmtNum(results.correlation_with_surprise, 3)}</span>
                    <span className="block text-[10px] text-slate-500 mt-1">how tightly surprise size tracks the move</span>
                    </div>
                    <div className="bg-slate-700/50 p-4 rounded border border-slate-600/50">
                    <span className="block text-xs text-slate-400 mb-1">
                        <TermExplanation termKey="p_value">T-Test (p)</TermExplanation>
                    </span>
                    <span className={`text-xl font-mono font-bold ${results.t_test?.p_value < 0.05 ? 'text-green-400' : 'text-slate-400'}`}>
                        {fmtNum(results.t_test?.p_value, 4)}
                    </span>
                    <span className="block text-[10px] text-slate-500 mt-1">below 0.05 = probably not luck</span>
                    </div>
                </div>

                <div className="mb-8 p-4 bg-blue-900/20 border-l-4 border-blue-500 rounded">
                    <h3 className="text-sm font-bold text-blue-400 mb-1 uppercase tracking-wider">What we discovered</h3>
                    <p className="text-slate-300">
                        {(() => {
                            const corr = results.correlation_with_surprise;
                            const name = results.event_name || 'this event';
                            const sym = results.symbol || 'gold';
                            if (typeof corr === 'number' && corr < -0.4) {
                                return `When ${name} came in stronger than experts expected, ${sym} usually moved down over the next hour — and the bigger the surprise, the bigger the drop. The two move opposite each other.`;
                            }
                            if (typeof corr === 'number' && corr > 0.4) {
                                return `When ${name} came in stronger than experts expected, ${sym} usually moved up over the next hour — and the bigger the surprise, the bigger the rise. The two move together.`;
                            }
                            return `Knowing how big the ${name} surprise was did not reliably tell us which way ${sym} would move in this sample. Treat any pattern here as weak.`;
                        })()}
                    </p>
                    {results.t_test?.p_value < 0.05 && (
                        <p className="text-slate-400 text-sm mt-2">
                            <span className="text-green-400 font-semibold">Statistical Evidence:</span> The difference in reactions between positive and negative surprises is unlikely to be explained by random variation alone (p &lt; 0.05).
                        </p>
                    )}
                </div>
                </>
              )}

              {isExperiment003 && (
                <div className="mb-8 space-y-6">
                    <div className="p-4 bg-cyan-900/20 border-l-4 border-cyan-500 rounded">
                        <h3 className="text-sm font-bold text-cyan-400 mb-1 uppercase tracking-wider">In plain English</h3>
                        <p className="text-slate-300">
                            To check whether the pattern is real (and not memorised), we split history into three chapters.
                            We learned the pattern on the first chapter (2015–2020), fine-tuned it on the second (2021–2022),
                            and only then tested it on the final chapter (2023–2024), which it had never seen.
                            If the accuracy holds up in that last chapter, the pattern is more likely genuine.
                        </p>
                    </div>
                    <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
                        {['development', 'validation', 'test'].map(period => {
                            const p = results[period] || {};
                            const hasData = typeof p.accuracy === 'number' && typeof p.correlation === 'number';
                            return (
                            <div key={period} className="bg-slate-700/30 p-4 rounded border border-slate-700">
                                <h4 className="capitalize text-slate-400 text-xs font-bold mb-2">{period} Period</h4>
                                {hasData ? (
                                <div className="flex justify-between items-end">
                                    <div>
                                        <span className="block text-xs text-slate-500">Accuracy</span>
                                        <span className="text-xl font-mono font-bold">{(p.accuracy * 100).toFixed(1)}%</span>
                                    </div>
                                    <div className="text-right">
                                        <span className="block text-[10px] text-slate-500">n={p.count}</span>
                                        <span className="text-sm text-slate-400">Corr: {p.correlation.toFixed(2)}</span>
                                    </div>
                                </div>
                                ) : (
                                <p className="text-slate-500 text-sm italic">Not enough usable data in this period.</p>
                                )}
                            </div>
                            );
                        })}
                    </div>
                </div>
              )}

              {isAudit && (
                <div className="mb-8 space-y-6">
                    <div className="p-4 bg-amber-900/20 border-l-4 border-amber-500 rounded">
                        <h3 className="text-sm font-bold text-amber-400 mb-1 uppercase tracking-wider">In plain English</h3>
                        <p className="text-slate-300">
                            This is a double-check: a separate audit re-ran the prediction test with its own code to see whether
                            the original result was real or a mistake. It also converts the outcome into dollars at a few
                            account sizes so you can see what it would have meant in money terms.
                        </p>
                    </div>
                    {(() => {
                        const perf = results.prediction_performance?.validation || results.prediction_performance || {};
                        const sim = perf['trading_sim_0.1_lot'] || {};
                        const scenarios = perf['dollar_scenarios'] || {};
                        const acc = typeof perf.accuracy === 'number' ? perf.accuracy : null;
                        return (
                        <>
                        <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
                            <div className="bg-slate-700/50 p-4 rounded border border-slate-600/50">
                                <span className="block text-xs text-slate-400 mb-1">Direction Accuracy</span>
                                <span className="text-xl font-mono font-bold">{acc !== null ? `${(acc * 100).toFixed(1)}%` : 'N/A'}</span>
                                <span className="block text-[10px] text-slate-500 mt-1">how often the guess was right</span>
                            </div>
                            <div className="bg-slate-700/50 p-4 rounded border border-slate-600/50">
                                <span className="block text-xs text-slate-400 mb-1">
                                    <TermExplanation termKey="p_value">P-value</TermExplanation>
                                </span>
                                <span className={`text-xl font-mono font-bold ${perf.p_value < 0.05 ? 'text-green-400' : 'text-slate-400'}`}>{fmtNum(perf.p_value, 4)}</span>
                                <span className="block text-[10px] text-slate-500 mt-1">below 0.05 = probably not luck</span>
                            </div>
                            <div className="bg-slate-700/50 p-4 rounded border border-slate-600/50">
                                <span className="block text-xs text-slate-400 mb-1">Hypothetical Net P/L</span>
                                <span className={`text-xl font-mono font-bold ${sim.net_pnl >= 0 ? 'text-green-400' : 'text-red-400'}`}>{fmtUsd(sim.net_pnl)}</span>
                                <span className="block text-[10px] text-slate-500 mt-1">total over {sim.total_trades || '—'} simulated trades (0.1 lots)</span>
                            </div>
                            <div className="bg-slate-700/50 p-4 rounded border border-slate-600/50">
                                <span className="block text-xs text-slate-400 mb-1">Avg Per Trade</span>
                                <span className="text-xl font-mono font-bold">{fmtUsd(sim.avg_trade)}</span>
                                <span className="block text-[10px] text-slate-500 mt-1">win rate {typeof sim.win_rate === 'number' ? `${(sim.win_rate * 100).toFixed(0)}%` : 'N/A'}</span>
                            </div>
                        </div>
                        {Object.keys(scenarios).length > 0 && (
                        <div className="bg-slate-900/50 p-4 rounded-lg border border-slate-700">
                            <h4 className="text-sm font-semibold mb-3 text-slate-400 uppercase">What different account sizes would have made</h4>
                            <table className="w-full text-left text-sm">
                                <thead>
                                    <tr className="border-b border-slate-700 text-slate-400 text-xs">
                                        <th className="pb-2">Starting Balance</th>
                                        <th className="pb-2">Lots Used</th>
                                        <th className="pb-2">Net Result</th>
                                        <th className="pb-2">% Change</th>
                                    </tr>
                                </thead>
                                <tbody>
                                    {Object.entries(scenarios).map(([label, s]: [string, any]) => {
                                        const fixed = s['fixed_0.01_lot'] || s['fixed_1pct_risk'] || {};
                                        return (
                                            <tr key={label} className="border-b border-slate-700/50">
                                                <td className="py-2 font-mono">{label}</td>
                                                <td className="py-2 font-mono">{fixed.lots ?? '—'}</td>
                                                <td className={`py-2 font-mono ${fixed.net_pnl >= 0 ? 'text-green-400' : 'text-red-400'}`}>{fmtUsd(fixed.net_pnl)}</td>
                                                <td className="py-2 font-mono text-slate-400">{typeof fixed.return_pct === 'number' ? `${fixed.return_pct.toFixed(1)}%` : '—'}</td>
                                            </tr>
                                        );
                                    })}
                                </tbody>
                            </table>
                        </div>
                        )}
                        {(perf.warnings || results.warnings) && (
                            <p className="text-yellow-400 bg-yellow-400/10 p-3 rounded text-sm">
                                ⚠️ {Array.isArray(perf.warnings || results.warnings) ? (perf.warnings || results.warnings).join(' ') : (perf.warnings || results.warnings)}
                            </p>
                        )}
                        </>
                        );
                    })()}
                </div>
              )}

              {results.warning && <p className="text-yellow-400 bg-yellow-400/10 p-3 rounded mb-6 text-sm">⚠️ {results.warning}</p>}
              {results.error && !isExperiment004 && <p className="text-red-400 bg-red-400/10 p-3 rounded">{results.error}</p>}

              {!results.error && !isExperiment003 && !isExperiment004 && !isAudit && (
                <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
                    <div className="bg-slate-900/50 p-4 rounded-lg border border-slate-700 h-80">
                        <h3 className="text-sm font-semibold mb-4 text-slate-400 uppercase">Return Expectations by Window</h3>
                        <ResponsiveContainer width="100%" height="90%">
                            <BarChart data={[
                                { name: '5m', ret: (results.avg_return_5m || 0) * 100 },
                                { name: '15m', ret: (results.avg_return_15m || 0) * 100 },
                                { name: '1h', ret: (results.avg_return_60m || 0) * 100 },
                                { name: '4h', ret: (results.avg_return_4h || 0) * 100 },
                                { name: '24h', ret: (results.avg_return_24h || 0) * 100 },
                            ]}>
                                <CartesianGrid strokeDasharray="3 3" stroke="#334155" vertical={false} />
                                <XAxis dataKey="name" stroke="#94a3b8" />
                                <YAxis stroke="#94a3b8" label={{ value: 'Return %', angle: -90, position: 'insideLeft', fill: '#64748b' }} />
                                <Tooltip 
                                    contentStyle={{backgroundColor: '#1e293b', border: '1px solid #334155'}}
                                    formatter={(val: number) => [`${val.toFixed(4)}%`, 'Avg Return']}
                                />
                                <Bar dataKey="ret" fill="#3b82f6">
                                    {results && [results.avg_return_5m, results.avg_return_15m, results.avg_return_60m, results.avg_return_4h, results.avg_return_24h].map((val: any, index: number) => (
                                        <Cell key={`cell-${index}`} fill={(val || 0) >= 0 ? '#10b981' : '#ef4444'} />
                                    ))}
                                </Bar>
                            </BarChart>
                        </ResponsiveContainer>
                    </div>

                    <div className="bg-slate-900/50 p-4 rounded-lg border border-slate-700">
                        <h3 className="text-sm font-semibold mb-4 text-slate-400 uppercase">Positive vs Negative Surprises (60m)</h3>
                        <div className="space-y-6">
                            <div className="flex justify-between items-end">
                                <div className="w-1/2 pr-4">
                                    <span className="text-xs text-green-400 font-bold block mb-1">POS SURPRISE (Beat)</span>
                                    <div className="h-2 bg-slate-700 rounded-full overflow-hidden">
                                        <div className="h-full bg-green-500" style={{width: `${(results.positive_surprise_stats?.negative_reaction_freq || 0) * 100}%`}}></div>
                                    </div>
                                    <span className="text-[10px] text-slate-500 mt-1 block">{(results.positive_surprise_stats?.negative_reaction_freq || 0) * 100}% Neg Reaction</span>
                                </div>
                                <div className="w-1/2 pl-4 border-l border-slate-700">
                                    <span className="text-sm font-mono block">Mean: {fmtPct(results.positive_surprise_stats?.mean_return_60m)}</span>
                                    <span className="text-sm font-mono block">Median: {fmtPct(results.positive_surprise_stats?.median_return_60m)}</span>
                                    <span className="text-xs text-slate-500">n={results.positive_surprise_stats?.count}</span>
                                </div>
                            </div>
                            <div className="flex justify-between items-end">
                                <div className="w-1/2 pr-4">
                                    <span className="text-xs text-red-400 font-bold block mb-1">NEG SURPRISE (Miss)</span>
                                    <div className="h-2 bg-slate-700 rounded-full overflow-hidden">
                                        <div className="h-full bg-blue-500" style={{width: `${(results.negative_surprise_stats?.positive_reaction_freq || 0) * 100}%`}}></div>
                                    </div>
                                    <span className="text-[10px] text-slate-500 mt-1 block">{(results.negative_surprise_stats?.positive_reaction_freq || 0) * 100}% Pos Reaction</span>
                                </div>
                                <div className="w-1/2 pl-4 border-l border-slate-700">
                                    <span className="text-sm font-mono block">Mean: {fmtPct(results.negative_surprise_stats?.mean_return_60m)}</span>
                                    <span className="text-sm font-mono block">Median: {fmtPct(results.negative_surprise_stats?.median_return_60m)}</span>
                                    <span className="text-xs text-slate-500">n={results.negative_surprise_stats?.count}</span>
                                </div>
                            </div>
                        </div>
                    </div>
                </div>
              )}
            </div>

            {/* Dollar Simulation Panel */}
            {!isExperiment004 && (
            <div className="bg-slate-800 p-6 rounded-lg shadow border border-blue-500/30">
                <div className="flex justify-between items-center mb-6">
                    <h3 className="text-xl font-semibold text-blue-400"> Dollar-Equivalent Analysis</h3>
                    <span className="text-[10px] bg-blue-600 px-2 py-1 rounded font-bold uppercase tracking-tighter">Hypothetical Result</span>
                </div>
                
                <div className="grid grid-cols-1 md:grid-cols-3 gap-8">
                    <div className="space-y-4">
                        <h4 className="text-xs font-bold text-slate-400 uppercase">Trading Assumptions</h4>
                        <div className="space-y-3">
                            <div>
                                <label className="block text-[10px] text-slate-500 uppercase mb-1">Account Balance ($)</label>
                                <input 
                                    type="number" 
                                    value={simParams.account_balance}
                                    onChange={(e) => setSimParams({...simParams, account_balance: parseFloat(e.target.value)})}
                                    className="w-full bg-slate-900 border border-slate-700 rounded px-2 py-1 text-sm font-mono"
                                />
                            </div>
                            <div>
                                <label className="block text-[10px] text-slate-500 uppercase mb-1">Position Size (Lots)</label>
                                <input 
                                    type="number" 
                                    step="0.01"
                                    value={simParams.lots}
                                    onChange={(e) => setSimParams({...simParams, lots: parseFloat(e.target.value)})}
                                    className="w-full bg-slate-900 border border-slate-700 rounded px-2 py-1 text-sm font-mono"
                                />
                            </div>
                            <div className="grid grid-cols-2 gap-2">
                                <div>
                                    <label className="block text-[10px] text-slate-500 uppercase mb-1">Spread (Pips)</label>
                                    <input 
                                        type="number" 
                                        step="0.1"
                                        value={simParams.spread_pips}
                                        onChange={(e) => setSimParams({...simParams, spread_pips: parseFloat(e.target.value)})}
                                        className="w-full bg-slate-900 border border-slate-700 rounded px-2 py-1 text-xs font-mono"
                                    />
                                </div>
                                <div>
                                    <label className="block text-[10px] text-slate-500 uppercase mb-1">Commission/Lot</label>
                                    <input 
                                        type="number" 
                                        value={simParams.commission_per_lot}
                                        onChange={(e) => setSimParams({...simParams, commission_per_lot: parseFloat(e.target.value)})}
                                        className="w-full bg-slate-900 border border-slate-700 rounded px-2 py-1 text-xs font-mono"
                                    />
                                </div>
                            </div>
                        </div>
                    </div>

                    <div className="md:col-span-2 bg-slate-900/50 p-6 rounded-lg border border-slate-700">
                        {simResults ? (
                            <div className="grid grid-cols-1 md:grid-cols-2 gap-8 h-full">
                                <div className="flex flex-col justify-center">
                                    <span className="text-xs text-slate-500 uppercase">Estimated Net Result</span>
                                    <span className={`text-4xl font-bold font-mono my-2 ${simResults.net_profit >= 0 ? 'text-green-400' : 'text-red-400'}`}>
                                        ${simResults.net_profit.toLocaleString()}
                                    </span>
                                    <span className="text-sm text-slate-400">
                                        Return on Account: <span className="font-mono">{simResults.account_impact.return_pct}%</span>
                                    </span>
                                    <div className="mt-4 pt-4 border-t border-slate-800 text-[10px] text-slate-500 space-y-1">
                                        <p>Price Move: {simResults.price_move.toFixed(2)} ({simResults.pips.toFixed(1)} pips)</p>
                                        <p>Estimated Costs: ${simResults.costs.total.toFixed(2)} (Spread+Comm+Slip)</p>
                                    </div>
                                </div>
                                <div className="space-y-4 text-xs text-slate-400">
                                    <div className="p-3 bg-slate-800 rounded border border-slate-700">
                                        <p className="font-bold text-slate-300 mb-1">Simulation Note</p>
                                        <p>Based on the average 60-minute reaction observed in this study. This is NOT a guarantee of future profits.</p>
                                    </div>
                                    <div className="p-3 bg-slate-800 rounded border border-slate-700">
                                        <p className="font-bold text-slate-300 mb-1">Instrument Specs</p>
                                        <p>Symbol: {simResults.symbol} | Contract: {simResults.contract_spec.contract_size}</p>
                                        <p>Pip Value: ${simResults.contract_spec.pip_value} (at 1 lot)</p>
                                    </div>
                                </div>
                            </div>
                        ) : (
                            <div className="h-full flex flex-col items-center justify-center text-center space-y-4">
                                <p className="text-slate-500 text-sm">Update assumptions to calculate hypothetical dollar outcomes based on research results.</p>
                                <button
                                    onClick={() => typeof results.avg_return_60m === 'number' && runSimulation(results.symbol || 'XAUUSD', 2000, 2000 * (1 + results.avg_return_60m), 'long')}
                                    className="bg-blue-600 hover:bg-blue-500 text-white px-6 py-2 rounded text-sm font-bold transition"
                                >
                                    Run Simulation (Long 60m)
                                </button>
                            </div>
                        )}
                    </div>
                </div>
            </div>
            )}

            {!isExperiment004 && (
            <div className="bg-slate-800 p-6 rounded-lg shadow">
                <h3 className="text-xl font-semibold mb-4">Event-Level Observations</h3>
                <div className="overflow-x-auto">
                    <table className="w-full text-left text-sm">
                        <thead>
                            <tr className="border-b border-slate-700 text-slate-400">
                                <th className="pb-2">Date</th>
                                <th className="pb-2">Surprise</th>
                                <th className="pb-2">Ref Price</th>
                                <th className="pb-2">5m Ret</th>
                                <th className="pb-2">1h Ret</th>
                                <th className="pb-2">
                                    <span title={`What a ${simParams.lots}-lot position taken at the release price, in the direction of the surprise, would have made or lost 1 hour later, after ${simParams.spread_pips} pip spread, $${simParams.commission_per_lot}/lot commission and ${simParams.slippage_pips} pip slippage. Based on the assumptions in the panel below.`}>
                                        Hypothetical $
                                    </span>
                                </th>
                                <th className="pb-2">
                                    <TermExplanation termKey="mfe">MFE</TermExplanation>
                                </th>
                                <th className="pb-2">
                                    <TermExplanation termKey="mae">MAE</TermExplanation>
                                </th>
                                <th className="pb-2">Status</th>
                            </tr>
                        </thead>
                        <tbody>
                            {observations.map((ob: any) => (
                                <tr key={ob.id} className="border-b border-slate-700/50 hover:bg-slate-700/20 transition">
                                    <td className="py-2 text-slate-300 font-mono text-xs">{new Date(ob.observation?.release_date || '').toLocaleDateString()}</td>
                                    <td className={`py-2 font-mono ${ob.surprise > 0 ? 'text-green-400' : ob.surprise < 0 ? 'text-red-400' : ''}`}>
                                        {ob.surprise?.toFixed(2)}
                                    </td>
                                    <td className="py-2 font-mono text-xs text-slate-500">{ob.reference_price?.toFixed(2)}</td>
                                    <td className={`py-2 font-mono text-xs ${ob.returns?.return_5m >= 0 ? 'text-green-500' : 'text-red-500'}`}>
                                        {fmtPct(ob.returns?.return_5m)}
                                    </td>
                                    <td className={`py-2 font-mono text-xs ${ob.returns?.return_60m >= 0 ? 'text-green-500' : 'text-red-500'}`}>
                                        {fmtPct(ob.returns?.return_60m)}
                                    </td>
                                    <td className={`py-2 font-mono text-xs font-semibold ${
                                        ob.dollar == null ? 'text-slate-600' : ob.dollar.net_profit >= 0 ? 'text-green-400' : 'text-red-400'
                                    }`}>
                                        {ob.dollar != null ? fmtUsd(ob.dollar.net_profit) : '—'}
                                        {ob.dollar != null && (
                                            <span className="block text-[9px] text-slate-500 font-normal">{ob.dollar.direction === 'long' ? 'long' : 'short'} {ob.dollar.lots} lot</span>
                                        )}
                                    </td>
                                    <td className="py-2 text-green-400/80 font-mono text-xs">{typeof ob.mfe === 'number' ? `${(ob.mfe * 100).toFixed(2)}%` : '—'}</td>
                                    <td className="py-2 text-red-400/80 font-mono text-xs">{typeof ob.mae === 'number' ? `${(ob.mae * 100).toFixed(2)}%` : '—'}</td>
                                    <td className="py-2">
                                        {ob.is_excluded ? (
                                            <span className="text-[10px] text-yellow-500 italic" title={ob.exclusion_reason}>Excluded</span>
                                        ) : (
                                            <span className="text-[10px] text-green-500 uppercase font-bold">Valid</span>
                                        )}
                                    </td>
                                </tr>
                            ))}
                        </tbody>
                        {(() => {
                            const valid = observations.filter((ob: any) => ob.dollar != null);
                            if (valid.length === 0) return null;
                            const total = valid.reduce((s: number, ob: any) => s + ob.dollar.net_profit, 0);
                            const wins = valid.filter((ob: any) => ob.dollar.net_profit > 0).length;
                            return (
                                <tfoot>
                                    <tr className="border-t-2 border-slate-600">
                                        <td colSpan={5} className="py-3 text-sm text-slate-400">
                                            Total across all {valid.length} positions ({wins} profitable, {valid.length - wins} losing):
                                        </td>
                                        <td className={`py-3 font-mono font-bold ${total >= 0 ? 'text-green-400' : 'text-red-400'}`}>{fmtUsd(total)}</td>
                                        <td colSpan={3}></td>
                                    </tr>
                                </tfoot>
                            );
                        })()}
                    </table>
                </div>
            </div>
            )}
        </div>
    );
  };

  return (
    <div className="p-6 bg-slate-900 text-white min-h-screen">
      <div className="flex justify-between items-center mb-8">
        <div>
            <h1 className="text-3xl font-bold">Cross-Asset Macro Research</h1>
            <div className="flex gap-4 mt-4">
                <button 
                    onClick={() => setView('explorer')}
                    className={`px-4 py-1.5 rounded-full text-sm font-medium transition ${view === 'explorer' ? 'bg-blue-600 text-white' : 'bg-slate-800 text-slate-400 hover:bg-slate-700'}`}
                >
                    Run New Study
                </button>
                <button 
                    onClick={() => setView('history')}
                    className={`px-4 py-1.5 rounded-full text-sm font-medium transition ${view === 'history' || view === 'report' ? 'bg-blue-600 text-white' : 'bg-slate-800 text-slate-400 hover:bg-slate-700'}`}
                >
                    Research History
                </button>
            </div>
        </div>
        <div className="flex items-center gap-4">
          {importStatus && <span className="text-sm text-cyan-400">{importStatus}</span>}
          <label className="cursor-pointer bg-slate-800 hover:bg-slate-700 border border-slate-700 px-4 py-2 rounded text-sm transition">
            Import History (CSV)
            <input type="file" className="hidden" onChange={handleFileUpload} accept=".csv" />
          </label>
        </div>
      </div>
      
      {loading ? (
        <div className="flex flex-col items-center justify-center h-64 bg-slate-800 rounded-lg shadow">
          <div className="animate-spin rounded-full h-10 w-10 border-b-2 border-blue-500 mb-4"></div>
          <p className="text-slate-400 animate-pulse">Orchestrating research run...</p>
        </div>
      ) : (
        <>
            {view === 'explorer' && renderExplorer()}
            {view === 'history' && renderHistory()}
            {view === 'report' && renderReport()}
        </>
      )}

      {view !== 'report' && (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-6 mt-8">
            <div className="bg-slate-800 p-6 rounded-lg shadow opacity-50 border border-slate-700">
                <div className="flex justify-between">
                <h2 className="text-xl font-semibold mb-4">Volatility Expansion</h2>
                <span className="text-[10px] bg-slate-700 px-2 py-1 rounded h-fit font-bold">DEMO ONLY</span>
                </div>
                <p className="text-sm text-slate-500">Regime-aware volatility analysis is currently under validation.</p>
            </div>
            <div className="bg-slate-800 p-6 rounded-lg shadow opacity-50 border border-slate-700">
                <div className="flex justify-between">
                <h2 className="text-xl font-semibold mb-4">Lead-Lag Analysis</h2>
                <span className="text-[10px] bg-slate-700 px-2 py-1 rounded h-fit font-bold">DEMO ONLY</span>
                </div>
                <p className="text-sm text-slate-500">Cross-asset temporal relationship modeling is in development.</p>
            </div>
        </div>
      )}
    </div>
  );
};

export default MacroResearch;
