import React, { useState, useEffect } from 'react';
import { 
  BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip, Legend, ResponsiveContainer, Cell
} from 'recharts';

interface Prediction {
    id: number;
    model_id: string;
    observation_id: number;
    predicted_direction: number;
    actual_direction: number;
    is_correct: boolean | null;
    pre_event_snapshot: any;
    pnl_results: any;
    observation: any;
}

const ProspectiveResults: React.FC<{ runId: number }> = ({ runId }) => {
    const [predictions, setPredictions] = useState<Prediction[]>([]);
    const [loading, setLoading] = useState(true);
    const [selectedHorizon, setSelectedHorizon] = useState<string>('60m');
    const [balance, setBalance] = useState<number>(1000);

    useEffect(() => {
        fetch(`/api/macro/research/runs/${runId}/predictions`)
            .then(res => res.json())
            .then(data => {
                setPredictions(Array.isArray(data) ? data : []);
                setLoading(false);
            })
            .catch(err => {
                console.error("Failed to fetch predictions", err);
                setLoading(false);
            });
    }, [runId]);

    if (loading) return <div className="p-10 text-center">Loading prospective results...</div>;

    const modelA = predictions.filter(p => p.model_id === 'Model A');
    const modelB = predictions.filter(p => p.model_id === 'Model B');

    const calculateStats = (preds: Prediction[]) => {
        const active = preds.filter(p => p.predicted_direction !== 0);
        const correct = active.filter(p => p.is_correct === true).length;
        
        // pnl_results is now a map of horizons: { "15m": {...}, "60m": {...} }
        const totalPnl = active.reduce((sum, p) => {
            const pnlObj = p.pnl_results?.[selectedHorizon] || p.pnl_results;
            const profit = pnlObj?.net_profit || 0;
            // Scale P/L based on selected balance vs simulated $1000
            return sum + (profit * (balance / 1000));
        }, 0);

        return {
            total: active.length,
            correct,
            accuracy: active.length > 0 ? (correct / active.length * 100).toFixed(1) : '0.0',
            pnl: totalPnl.toFixed(2)
        };
    };

    const statsA = calculateStats(modelA);
    const statsB = calculateStats(modelB);

    const plainSummary = (() => {
        const better = parseFloat(statsB.pnl) >= parseFloat(statsA.pnl) ? 'B' : 'A';
        const best = better === 'B' ? statsB : statsA;
        const pnl = parseFloat(best.pnl);
        const made = pnl >= 0;
        return (
            <div className="p-4 bg-blue-900/20 border-l-4 border-blue-500 rounded">
                <h3 className="text-sm font-bold text-blue-400 mb-1 uppercase tracking-wider">In plain English</h3>
                <p className="text-slate-300">
                    After each inflation announcement, two simple rules guessed which way gold would move.
                    Model B also looked at other markets (the US dollar index, silver, bond yields); Model A only looked at the inflation surprise.
                    Over the {best.total} trades shown here, the better rule ({better === 'B' ? 'Model B' : 'Model A'}) was right{' '}
                    <span className="font-semibold text-white">{best.accuracy}%</span> of the time.
                    If you had started with ${balance.toLocaleString()} and followed its signals at {selectedHorizon.replace('m', ' minutes')} holding time,
                    you would be at about <span className={`font-semibold ${made ? 'text-green-400' : 'text-red-400'}`}>${pnl.toFixed(2)} {made ? 'profit' : 'loss'}</span> in total.
                    This is a rehearsal on past announcements, not a promise about the next one.
                </p>
            </div>
        );
    })();

    return (
        <div className="space-y-6">
            {plainSummary}
            <div className="bg-slate-800 p-4 rounded-lg border border-slate-700 flex flex-wrap gap-4 items-center justify-between">
                <div className="flex gap-4 items-center">
                    <label className="text-xs font-bold text-slate-400 uppercase">Holding Horizon:</label>
                    <select 
                        value={selectedHorizon} 
                        onChange={(e) => setSelectedHorizon(e.target.value)}
                        className="bg-slate-900 border border-slate-700 rounded px-2 py-1 text-sm outline-none focus:border-cyan-500"
                    >
                        <option value="15m">15 Minutes</option>
                        <option value="30m">30 Minutes</option>
                        <option value="60m">1 Hour</option>
                        <option value="240m">4 Hours</option>
                        <option value="1440m">24 Hours</option>
                    </select>
                </div>
                <div className="flex gap-4 items-center">
                    <label className="text-xs font-bold text-slate-400 uppercase">Account Size ($):</label>
                    <input 
                        type="number" 
                        value={balance}
                        onChange={(e) => setBalance(Number(e.target.value))}
                        className="bg-slate-900 border border-slate-700 rounded px-2 py-1 text-sm w-24 outline-none focus:border-cyan-500"
                    />
                </div>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
                <div className="bg-slate-800 p-6 rounded-lg border border-slate-700 shadow-xl">
                    <h3 className="text-xl font-bold text-blue-400 mb-4">Model A: CPI-Only Baseline</h3>
                    <div className="grid grid-cols-2 gap-4">
                        <div className="bg-slate-900 p-3 rounded">
                            <span className="block text-xs text-slate-500 uppercase">Accuracy</span>
                            <span className="text-2xl font-bold">{statsA.accuracy}%</span>
                        </div>
                        <div className="bg-slate-900 p-3 rounded">
                            <span className="block text-xs text-slate-500 uppercase">Hypothetical P/L</span>
                            <span className={`text-2xl font-bold ${parseFloat(statsA.pnl) >= 0 ? 'text-green-400' : 'text-red-400'}`}>${statsA.pnl}</span>
                        </div>
                        <div className="bg-slate-900 p-3 rounded">
                            <span className="block text-xs text-slate-500 uppercase">Total Trades</span>
                            <span className="text-2xl font-bold">{statsA.total}</span>
                        </div>
                    </div>
                </div>

                <div className="bg-slate-800 p-6 rounded-lg border border-cyan-500/50 shadow-xl shadow-cyan-500/10">
                    <h3 className="text-xl font-bold text-cyan-400 mb-4">Model B: CPI + Cross-Asset</h3>
                    <div className="grid grid-cols-2 gap-4">
                        <div className="bg-slate-900 p-3 rounded">
                            <span className="block text-xs text-slate-500 uppercase">Accuracy</span>
                            <span className="text-2xl font-bold">{statsB.accuracy}%</span>
                        </div>
                        <div className="bg-slate-900 p-3 rounded">
                            <span className="block text-xs text-slate-500 uppercase">Hypothetical P/L</span>
                            <span className={`text-2xl font-bold ${parseFloat(statsB.pnl) >= 0 ? 'text-green-400' : 'text-red-400'}`}>${statsB.pnl}</span>
                        </div>
                        <div className="bg-slate-900 p-3 rounded">
                            <span className="block text-xs text-slate-500 uppercase">Total Trades</span>
                            <span className="text-2xl font-bold">{statsB.total}</span>
                        </div>
                    </div>
                </div>
            </div>

            <div className="bg-slate-800 p-6 rounded-lg shadow border border-slate-700">
                <h3 className="text-lg font-bold mb-4">Prospective Prediction Log</h3>
                <div className="overflow-x-auto">
                    <table className="w-full text-left text-sm">
                        <thead>
                            <tr className="border-b border-slate-700 text-slate-400">
                                <th className="pb-2">Date</th>
                                <th className="pb-2">Surprise</th>
                                <th className="pb-2">Model A Pred</th>
                                <th className="pb-2">Model B Pred</th>
                                <th className="pb-2">Cross-Asset Snap</th>
                                <th className="pb-2">Actual Dir</th>
                                <th className="pb-2">P/L (B)</th>
                            </tr>
                        </thead>
                        <tbody>
                            {modelA.map((pA, idx) => {
                                const pB = modelB.find(x => x.observation_id === pA.observation_id);
                                const snap = pA.pre_event_snapshot || {};
                                return (
                                    <tr key={pA.id} className="border-b border-slate-700/50 hover:bg-slate-700/20">
                                        <td className="py-3 font-mono text-xs">{new Date(pA.observation?.release_date).toLocaleDateString()}</td>
                                        <td className="py-3 font-mono">{pA.observation?.surprise?.toFixed(2)}</td>
                                        <td className="py-3">
                                            <span className={`px-2 py-1 rounded text-[10px] font-bold ${pA.predicted_direction === 1 ? 'bg-green-900/50 text-green-400' : pA.predicted_direction === -1 ? 'bg-red-900/50 text-red-400' : 'text-slate-500'}`}>
                                                {pA.predicted_direction === 1 ? 'BULLISH' : pA.predicted_direction === -1 ? 'BEARISH' : 'NO SIG'}
                                            </span>
                                        </td>
                                        <td className="py-3">
                                            <span className={`px-2 py-1 rounded text-[10px] font-bold ${pB?.predicted_direction === 1 ? 'bg-green-900/50 text-green-400' : pB?.predicted_direction === -1 ? 'bg-red-900/50 text-red-400' : 'text-slate-500'}`}>
                                                {pB?.predicted_direction === 1 ? 'BULLISH' : pB?.predicted_direction === -1 ? 'BEARISH' : 'NO SIG'}
                                            </span>
                                        </td>
                                        <td className="py-3 text-[10px] space-y-1">
                                            <div className="flex gap-2">
                                                <span className={snap.DXY?.available ? 'text-slate-300' : 'text-slate-600'}>DXY: {snap.DXY?.available && typeof snap.DXY.change === 'number' ? snap.DXY.change.toFixed(2) : 'N/A'}</span>
                                                <span className={snap.XAGUSD?.available ? 'text-slate-300' : 'text-slate-600'}>XAG: {snap.XAGUSD?.available && typeof snap.XAGUSD.change === 'number' ? snap.XAGUSD.change.toFixed(2) : 'N/A'}</span>
                                            </div>
                                        </td>
                                        <td className="py-3">
                                            <span className={`font-bold ${pA.actual_direction === 1 ? 'text-green-500' : pA.actual_direction === -1 ? 'text-red-500' : 'text-slate-500'}`}>
                                                {pA.actual_direction === 1 ? '↑' : pA.actual_direction === -1 ? '↓' : '→'}
                                            </span>
                                        </td>
                                        <td className={`py-3 font-mono ${(pB?.pnl_results?.[selectedHorizon]?.net_profit || pB?.pnl_results?.net_profit) >= 0 ? 'text-green-400' : 'text-red-400'}`}>
                                            {pB?.pnl_results ? `$${((pB.pnl_results?.[selectedHorizon]?.net_profit || pB.pnl_results?.net_profit) * (balance / 1000)).toFixed(2)}` : '-'}
                                        </td>
                                    </tr>
                                );
                            })}
                        </tbody>
                    </table>
                </div>
            </div>
        </div>
    );
};

export default ProspectiveResults;
