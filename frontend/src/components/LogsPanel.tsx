import { useTelemetryStore } from '@/store/useTelemetryStore';
import { Filter, Search, PauseCircle, PlayCircle, Trash2, Download, ChevronDown } from 'lucide-react';
import { format } from 'date-fns';
import type { LogEntry, LogLevel } from '@/types/telemetry';
import { useState, useRef, useEffect } from 'react';

const LEVEL_COLORS: Record<LogLevel, string> = {
  INFO: 'text-txt',
  WARN: 'text-warn',
  ERROR: 'text-bad',
  RISK: 'text-warn',
  TRADE: 'text-ok',
};

const LEVEL_ICONS: Record<LogLevel, string> = {
  INFO: 'ℹ',
  WARN: '⚠',
  ERROR: '✕',
  RISK: '🛡',
  TRADE: '💰',
};

export function LogsPanel() {
  const { logs, logFilter, logSearch, logAutoScroll, setLogFilter, setLogSearch, setLogAutoScroll, clearLogs } = useTelemetryStore(
    (s) => ({
      logs: s.logs,
      logFilter: s.logFilter,
      logSearch: s.logSearch,
      logAutoScroll: s.logAutoScroll,
      setLogFilter: s.setLogFilter,
      setLogSearch: s.setLogSearch,
      setLogAutoScroll: s.setLogAutoScroll,
      clearLogs: s.clearLogs,
    }),
    // eslint-disable-next-line react-hooks/exhaustive-deps
  );

  const logContainerRef = useRef<HTMLDivElement>(null);
  const [showMetadata, setShowMetadata] = useState<Record<string, boolean>>({});

  const filteredLogs = logs.filter((log) => {
    if (logFilter !== 'ALL' && log.level !== logFilter) return false;
    if (logSearch) {
      const search = logSearch.toLowerCase();
      if (
        !log.message.toLowerCase().includes(search) &&
        !log.source.toLowerCase().includes(search) &&
        !JSON.stringify(log.metadata).toLowerCase().includes(search)
      ) {
        return false;
      }
    }
    return true;
  });

  const handleScroll = () => {
    if (!logContainerRef.current) return;
    const { scrollTop, scrollHeight, clientHeight } = logContainerRef.current;
    const isAtBottom = scrollHeight - scrollTop - clientHeight < 50;
    if (!isAtBottom) {
      setLogAutoScroll(false);
    }
  };

  useEffect(() => {
    if (logAutoScroll && logContainerRef.current) {
      logContainerRef.current.scrollTop = logContainerRef.current.scrollHeight;
    }
  }, [logs.length, logAutoScroll]);

  const formatTime = (timestamp: string) => {
    try {
      return format(new Date(timestamp), 'HH:mm:ss.SSS');
    } catch {
      return timestamp;
    }
  };

  const exportLogs = () => {
    const data = filteredLogs.map((l) => ({
      time: formatTime(l.timestamp),
      level: l.level,
      source: l.source,
      message: l.message,
      metadata: JSON.stringify(l.metadata),
    }));
    const csv = ['time,level,source,message,metadata', ...data.map((r) => `"${r.time}","${r.level}","${r.source}","${r.message.replace(/"/g, '""')}","${r.metadata.replace(/"/g, '""')}"`)].join('\n');
    const blob = new Blob([csv], { type: 'text/csv' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `marketsuperbot-logs-${format(new Date(), 'yyyyMMdd-HHmmss')}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <div className="flex flex-col h-full bg-bg">
      <div className="flex items-center gap-2 px-4 py-2 border-b border-line bg-card/50">
        <div className="flex items-center gap-2 flex-1">
          <label className="relative flex-1 max-w-xs">
            <Search className="absolute left-2 top-1/2 -translate-y-1/2 w-4 h-4 text-mut" />
            <input
              type="text"
              value={logSearch}
              onChange={(e) => setLogSearch(e.target.value)}
              placeholder="Search logs..."
              className="w-full pl-8 pr-3 py-1.5 bg-bg border border-line rounded-lg text-sm focus:outline-none focus:border-acc"
            />
          </label>

          <select
            value={logFilter}
            onChange={(e) => setLogFilter(e.target.value as any)}
            className="px-3 py-1.5 bg-bg border border-line rounded-lg text-sm focus:outline-none focus:border-acc"
          >
            <option value="ALL">All</option>
            <option value="TRADE">Trade</option>
            <option value="RISK">Risk</option>
            <option value="WARN">Warn</option>
            <option value="ERROR">Error</option>
            <option value="INFO">Info</option>
          </select>

          <button
            onClick={() => setLogAutoScroll(!logAutoScroll)}
            className={`p-1.5 rounded-lg transition-colors ${logAutoScroll ? 'bg-ok/20 text-ok' : 'text-mut hover:bg-line'}`}
            title={logAutoScroll ? 'Auto-scroll enabled' : 'Auto-scroll disabled'}
          >
            {logAutoScroll ? <PlayCircle className="w-4 h-4" /> : <PauseCircle className="w-4 h-4" />}
          </button>

          <button
            onClick={exportLogs}
            className="p-1.5 rounded-lg text-mut hover:bg-line hover:text-txt transition-colors"
            title="Export filtered logs"
          >
            <Download className="w-4 h-4" />
          </button>

          <button
            onClick={clearLogs}
            className="p-1.5 rounded-lg text-mut hover:bg-bad/10 hover:text-bad transition-colors"
            title="Clear logs"
          >
            <Trash2 className="w-4 h-4" />
          </button>
        </div>

        <span className="text-xs text-mut font-mono">{filteredLogs.length} / {logs.length} entries</span>
      </div>

      <div
        ref={logContainerRef}
        onScroll={handleScroll}
        className="flex-1 overflow-y-auto p-4 space-y-1 font-mono text-xs scrollbar-thin"
      >
        {filteredLogs.length === 0 ? (
          <div className="flex flex-col items-center justify-center h-full text-mut">
            <Filter className="w-12 h-12 mb-2 opacity-30" />
            <p>No logs match current filter</p>
          </div>
        ) : (
          filteredLogs.map((log, index) => (
            <div
              key={`${log.timestamp}-${index}`}
              className={`flex gap-2 px-2 py-1.5 rounded border border-line/50 hover:bg-card/50 transition-colors ${
                LEVEL_COLORS[log.level]
              }`}
            >
              <span className="text-mut w-52 flex-shrink-0">{formatTime(log.timestamp)}</span>
              <span
                className={`px-1.5 py-0.5 rounded text-[10px] font-medium uppercase tracking-wider flex-shrink-0 ${
                  log.level === 'INFO' ? 'bg-blue-900/30 text-acc' :
                  log.level === 'WARN' ? 'bg-yellow-900/30 text-warn' :
                  log.level === 'ERROR' ? 'bg-red-900/30 text-bad' :
                  log.level === 'RISK' ? 'bg-orange-900/30 text-warn' :
                  'bg-green-900/30 text-ok'
                }`}
              >
                {log.level}
              </span>
              <span className="text-mut w-24 flex-shrink-0">{log.source}</span>
              <span className="flex-1 min-w-0 truncate">{log.message}</span>
              {Object.keys(log.metadata).length > 0 && (
                <button
                  onClick={() => setShowMetadata((prev) => ({ ...prev, [`${log.timestamp}-${index}`]: !prev[`${log.timestamp}-${index}`] }))}
                  className="p-1 text-mut hover:text-txt transition-colors flex-shrink-0"
                >
                  <ChevronDown
                    className={`w-4 h-4 transition-transform ${
                      showMetadata[`${log.timestamp}-${index}`] ? 'rotate-180' : ''
                    }`}
                  />
                </button>
              )}
            </div>
          ))
        )}
      </div>

      {!logAutoScroll && (
        <div className="px-4 py-2 border-t border-line bg-card/50">
          <button
            onClick={() => setLogAutoScroll(true)}
            className="w-full px-3 py-1.5 bg-acc/20 text-acc border border-acc/30 rounded-lg text-sm hover:bg-acc/30 transition-colors"
          >
            {filteredLogs.length - logs.length < 0 ? `Jump to latest (${logs.length - filteredLogs.length} new)` : 'Jump to latest'}
          </button>
        </div>
      )}
    </div>
  );
}