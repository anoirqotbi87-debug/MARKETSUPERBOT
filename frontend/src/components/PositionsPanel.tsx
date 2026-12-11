import { useTelemetryStore } from '@/store/useTelemetryStore';
import { X, ChevronDown, ChevronUp, Clock, TrendingUp, TrendingDown, Brain, AlertTriangle } from 'lucide-react';
import { format, formatDistanceToNow } from 'date-fns';
import { api } from '@/services/api';
import type { PositionItem } from '@/types/telemetry';

const COLUMNS = [
  { key: 'ticket', label: 'Ticket', width: 'w-24' },
  { key: 'symbol', label: 'Symbol', width: 'w-28' },
  { key: 'side', label: 'Side', width: 'w-20' },
  { key: 'volume', label: 'Vol', width: 'w-16' },
  { key: 'open_price', label: 'Open', width: 'w-28' },
  { key: 'current', label: 'Current', width: 'w-28' },
  { key: 'sl_tp', label: 'SL / TP', width: 'w-36' },
  { key: 'pnl', label: 'PnL (Cent/Std)', width: 'w-40' },
  { key: 'ml', label: 'ML Conf', width: 'w-20' },
  { key: 'duration', label: 'Duration', width: 'w-28' },
  { key: 'action', label: '', width: 'w-20' },
];

export function PositionsPanel() {
  const { positions, account } = useTelemetryStore(
    (s) => ({ positions: s.positions, account: s.account }),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    []
  );

  const [activeTab, setActiveTab] = useState<'live' | 'history'>('live');
  const [expandedTicket, setExpandedTicket] = useState<number | null>(null);

  const handleClose = async (ticket: number) => {
    if (window.confirm(`Close position #${ticket}?`)) {
      await api.closePosition(ticket);
    }
  };

  const handleCloseAll = async () => {
    if (window.confirm('Close ALL positions?')) {
      await api.closeAllPositions();
    }
  };

  const formatPrice = (price: number, symbol: string) => {
    const spec = symbol.includes('XAU') || symbol.includes('BTC') ? 2 : 5;
    return price.toFixed(spec);
  };

  const formatPnL = (raw: number, standard: number) => {
    const rawColor = raw >= 0 ? 'text-ok' : 'text-bad';
    const stdColor = standard >= 0 ? 'text-ok' : 'text-bad';
    return (
      <span className="font-mono text-sm">
        <span className={rawColor}>{raw >= 0 ? '+' : ''}{raw.toFixed(2)} USC</span>
        {' '}
        <span className={`text-mut ${stdColor}`}>({standard >= 0 ? '+' : ''}{standard.toFixed(2)} USD)</span>
      </span>
    );
  };

  const formatDuration = (openTime: string | null) => {
    if (!openTime) return '—';
    try {
      return formatDistanceToNow(new Date(openTime), { addSuffix: true });
    } catch {
      return '—';
    }
  };

  if (activeTab === 'live') {
    return (
      <div className="flex flex-col h-full">
        <div className="flex items-center justify-between px-4 py-2 border-b border-line bg-card/50">
          <h2 className="font-semibold text-sm uppercase tracking-wider text-mut">Live Positions</h2>
          <div className="flex items-center gap-2">
            {positions.length > 0 && (
              <button
                onClick={handleCloseAll}
                className="px-3 py-1 text-xs rounded bg-bad/20 text-bad border border-bad/30 hover:bg-bad/30 transition-colors"
              >
                Close All
              </button>
            )}
            <span className="text-xs text-mut font-mono">{positions.length} position{positions.length !== 1 ? 's' : ''}</span>
          </div>
        </div>

        <div className="flex-1 overflow-auto">
          {positions.length === 0 ? (
            <div className="flex flex-col items-center justify-center h-full text-mut p-8">
              <AlertTriangle className="w-12 h-12 mb-2 opacity-30" />
              <p className="text-sm">No open positions</p>
              <p className="text-xs mt-1">Positions will appear here when trades are executed</p>
            </div>
          ) : (
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-line text-mut text-xs uppercase tracking-wider">
                  {COLUMNS.map((col) => (
                    <th key={col.key} className={`px-2 py-2 text-left ${col.width}`}>{col.label}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {positions.map((pos) => (
                  <React.Fragment key={pos.ticket}>
                    <tr
                      className={`border-b border-line/50 hover:bg-card/50 transition-colors ${
                        expandedTicket === pos.ticket ? 'bg-card' : ''
                      }`}
                      onClick={() => setExpandedTicket(expandedTicket === pos.ticket ? null : pos.ticket)}
                    >
                      <td className="px-2 py-2 font-mono text-xs">{pos.ticket}</td>
                      <td className="px-2 py-2 font-medium">{pos.symbol}</td>
                      <td className="px-2 py-2">
                        <span
                          className={`px-2 py-0.5 rounded text-xs font-medium ${
                            pos.side === 'BUY' ? 'bg-ok/20 text-ok' : 'bg-bad/20 text-bad'
                          }`}
                        >
                          {pos.side}
                        </span>
                      </td>
                      <td className="px-2 py-2 font-mono text-xs">{pos.volume_lots.toFixed(2)}</td>
                      <td className="px-2 py-2 font-mono text-xs">{formatPrice(pos.open_price, pos.symbol)}</td>
                      <td className="px-2 py-2 font-mono text-xs">{formatPrice(pos.current_price, pos.symbol)}</td>
                      <td className="px-2 py-2 font-mono text-xs">
                        {pos.sl > 0 ? formatPrice(pos.sl, pos.symbol) : '—'} /
                        {pos.tp > 0 ? formatPrice(pos.tp, pos.symbol) : '—'}
                      </td>
                      <td className="px-2 py-2">{formatPnL(pos.profit_raw, pos.profit_standard)}</td>
                      <td className="px-2 py-2">
                        <div className="flex items-center gap-1">
                          <Brain className="w-3 h-3 text-acc" />
                          <span className="font-mono text-xs {pos.ml_confidence >= 0.8 ? 'text-ok' : pos.ml_confidence >= 0.6 ? 'text-warn' : 'text-bad'}">
                            {(pos.ml_confidence * 100).toFixed(0)}%
                          </span>
                        </div>
                      </td>
                      <td className="px-2 py-2 text-xs text-mut">{formatDuration(pos.open_time)}</td>
                      <td className="px-2 py-2">
                        <button
                          onClick={(e) => { e.stopPropagation(); handleClose(pos.ticket); }}
                          className="p-1 rounded hover:bg-bad/10 text-bad transition-colors"
                          title="Close position"
                        >
                          <X className="w-4 h-4" />
                        </button>
                      </td>
                    </tr>
                    {expandedTicket === pos.ticket && (
                      <tr className="bg-card border-b border-line">
                        <td colSpan={COLUMNS.length} className="px-4 py-3">
                          <div className="grid grid-cols-2 md:grid-cols-4 gap-4 text-xs">
                            <div>
                              <span className="text-mut">Magic Number</span>
                              <div className="font-mono">{pos.magic_number}</div>
                            </div>
                            <div>
                              <span className="text-mut">Open Time</span>
                              <div className="font-mono">{pos.open_time ? format(new Date(pos.open_time), 'yyyy-MM-dd HH:mm:ss') : '—'}</div>
                            </div>
                            <div>
                              <span className="text-mut">Side</span>
                              <div className="font-mono">{pos.side}</div>
                            </div>
                            <div>
                              <span className="text-mut">Volume</span>
                              <div className="font-mono">{pos.volume_lots.toFixed(2)} lots</div>
                            </div>
                          </div>
                        </td>
                      </tr>
                    )}
                  </React.Fragment>
                ))}
              </tbody>
            </table>
          )}
        </div>
      </div>
    );
  }

  return (
    <div className="flex flex-col h-full p-4">
      <div className="text-center text-mut py-8">
        <Clock className="w-12 h-12 mx-auto mb-2 opacity-30" />
        <p>Trade History</p>
        <p className="text-xs mt-1">Historical trades and RiskManager rejections will be shown here</p>
      </div>
    </div>
  );
}

import { useState } from 'react';