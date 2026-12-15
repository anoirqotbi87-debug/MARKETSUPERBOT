import { useEffect, useRef, useState, useCallback } from 'react';
import { useTelemetryStore } from '@/store/useTelemetryStore';
import { createChart, ColorType, LineStyle, type IChartApi, type ISeriesApi, type IPriceLine, type UTCTimestamp } from 'lightweight-charts';
import { Minimize2, Maximize2, LineChart, CandlestickChart } from 'lucide-react';
import { api } from '@/services/api';
import type { Symbol, Timeframe, ImpactEstimate } from '@/types/telemetry';

const SYMBOLS: Symbol[] = ['EURUSDc', 'XAUUSDc', 'BTCUSDc'];
const TIMEFRAMES: Timeframe[] = ['M1', 'M5', 'M15', 'H1', 'H4', 'D1'];

const TF_SECONDS: Record<Timeframe, number> = { M1: 60, M5: 300, M15: 900, H1: 3600, H4: 14400, D1: 86400 };

const SYMBOL_SPECS: Record<string, { digits: number; point: number; contract: number }> = {
  EURUSDc: { digits: 5, point: 0.00001, contract: 100000 },
  EURUSD: { digits: 5, point: 0.00001, contract: 100000 },
  XAUUSDc: { digits: 2, point: 0.01, contract: 100 },
  XAUUSD: { digits: 2, point: 0.01, contract: 100 },
  BTCUSDc: { digits: 2, point: 0.01, contract: 1 },
  BTCUSD: { digits: 2, point: 0.01, contract: 1 },
};

function specFor(symbol: string) {
  return SYMBOL_SPECS[symbol] ?? (symbol.includes('XAU') || symbol.includes('BTC') ? { digits: 2, point: 0.01, contract: symbol.includes('XAU') ? 100 : 1 } : { digits: 5, point: 0.00001, contract: 100000 });
}

interface DragPreview {
  x: number;
  y: number;
  ticket: number;
  kind: 'sl' | 'tp';
  price: number;
  impact: ImpactEstimate;
}

export function ChartPanel() {
  const containerRef = useRef<HTMLDivElement>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const candleSeriesRef = useRef<ISeriesApi<'Candlestick'> | null>(null);
  const equitySeriesRef = useRef<ISeriesApi<'Line'> | null>(null);
  const linesRef = useRef<Map<number, { entry: IPriceLine; sl: IPriceLine | null; tp: IPriceLine | null }>>(new Map());
  const lastCandleDataRef = useRef<Array<{ time: UTCTimestamp; open: number; high: number; low: number; close: number }>>([]);
  const prevSymbolRef = useRef<string>('');
  const prevCandleLenRef = useRef<number>(0);
  const dragRef = useRef<{ ticket: number; kind: 'sl' | 'tp'; startPrice: number; currentPrice: number } | null>(null);

  const selectedSymbol = useTelemetryStore((s) => s.selectedSymbol);
  const selectedTimeframe = useTelemetryStore((s) => s.selectedTimeframe);
  const chartType = useTelemetryStore((s) => s.chartType);
  const candlesMap = useTelemetryStore((s) => s.candles);
  const signalsMap = useTelemetryStore((s) => s.signals);
  const positions = useTelemetryStore((s) => s.positions);
  const equityCurve = useTelemetryStore((s) => s.equityCurve);
  const account = useTelemetryStore((s) => s.account);
  const ticks = useTelemetryStore((s) => s.ticks);
  const showMlMarkers = useTelemetryStore((s) => s.showMlMarkers);
  const lastLevelsError = useTelemetryStore((s) => s.lastLevelsError);
  const health = useTelemetryStore((s) => s.health);
  const setSelectedSymbol = useTelemetryStore((s) => s.setSelectedSymbol);
  const setSelectedTimeframe = useTelemetryStore((s) => s.setSelectedTimeframe);
  const setChartType = useTelemetryStore((s) => s.setChartType);
  const setShowMlMarkers = useTelemetryStore((s) => s.setShowMlMarkers);
  const beginLevelsOptimistic = useTelemetryStore((s) => s.beginLevelsOptimistic);
  const rollbackLevels = useTelemetryStore((s) => s.rollbackLevels);

  const [isFullscreen, setIsFullscreen] = useState(false);
  const [dragPreview, setDragPreview] = useState<DragPreview | null>(null);

  const spec = specFor(selectedSymbol);
  const symbolCandles = candlesMap.get(selectedSymbol) ?? [];
  const symbolSignals = signalsMap.get(selectedSymbol) ?? [];
  const symbolPositions = positions.filter((p) => p.symbol === selectedSymbol);
  const tick = ticks.get(selectedSymbol);
  const centScale = account?.cent_scale && account.cent_scale > 0 ? account.cent_scale : 1;
  const isCent = centScale > 1;
  const currencyRaw = account?.currency ?? 'USD';
  const currencyStd = isCent ? (currencyRaw === 'USC' ? 'USD' : currencyRaw.replace(/C$/, '')) : currencyRaw;

  const estimateImpact = useCallback((side: string, entry: number, volume: number, sl: number, tp: number, symbol: string): ImpactEstimate => {
    const contract = specFor(symbol).contract;
    const dir = side === 'BUY' ? 1 : -1;
    const lossRaw = sl > 0 ? dir * (sl - entry) * volume * contract : 0;
    const profitRaw = tp > 0 ? dir * (tp - entry) * volume * contract : 0;
    return {
      estimated_loss_raw: Math.round(lossRaw * 100) / 100,
      estimated_loss_standard: Math.round((lossRaw / centScale) * 100) / 100,
      estimated_profit_raw: Math.round(profitRaw * 100) / 100,
      estimated_profit_standard: Math.round((profitRaw / centScale) * 100) / 100,
    };
  }, [centScale]);

  useEffect(() => {
    if (!containerRef.current) return;
    const chart = createChart(containerRef.current, {
      layout: { background: { type: ColorType.Solid, color: '#0b0f14' }, textColor: '#8b98a9', fontFamily: "'JetBrains Mono', monospace", fontSize: 11 },
      grid: { vertLines: { color: '#243142' }, horzLines: { color: '#243142' } },
      rightPriceScale: { borderColor: '#243142' },
      timeScale: { borderColor: '#243142', timeVisible: true, secondsVisible: false, rightOffset: 5 },
      crosshair: { mode: 1 },
    });
    chartRef.current = chart;
    const candleSeries = chart.addCandlestickSeries({
      upColor: '#3fb950', downColor: '#f85149', borderUpColor: '#3fb950', borderDownColor: '#f85149', wickUpColor: '#3fb950', wickDownColor: '#f85149',
      priceFormat: { type: 'price', precision: spec.digits, minMove: spec.point },
    });
    candleSeriesRef.current = candleSeries;
    const equitySeries = chart.addLineSeries({ color: '#2f81f7', lineWidth: 2, priceFormat: { type: 'price', precision: 2, minMove: 0.01 }, visible: false });
    equitySeriesRef.current = equitySeries;
    const ro = new ResizeObserver(() => {
      if (containerRef.current) {
        const w = containerRef.current.clientWidth;
        const h = containerRef.current.clientHeight;
        chart.resize(w, h);
        const last = lastCandleDataRef.current;
        if (w > 0 && h > 0 && last.length > 0) candleSeries.setData(last);
      }
    });
    ro.observe(containerRef.current);
    return () => {
      ro.disconnect();
      linesRef.current.forEach((l) => { candleSeries.removePriceLine(l.entry); if (l.sl) candleSeries.removePriceLine(l.sl); if (l.tp) candleSeries.removePriceLine(l.tp); });
      linesRef.current.clear();
      chart.remove();
      chartRef.current = null;
      candleSeriesRef.current = null;
      equitySeriesRef.current = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    const series = candleSeriesRef.current;
    if (!series) return;
    series.applyOptions({ priceFormat: { type: 'price', precision: spec.digits, minMove: spec.point } });
  }, [selectedSymbol, spec.digits, spec.point]);

  useEffect(() => {
    const series = candleSeriesRef.current;
    if (!series) return;
    const byTime = new Map<number, (typeof symbolCandles)[number]>();
    symbolCandles.forEach((c) => byTime.set(c.time, c));
    const data = [...byTime.values()].sort((a, b) => a.time - b.time).map((c) => ({ time: c.time as UTCTimestamp, open: c.open, high: c.high, low: c.low, close: c.close }));
    lastCandleDataRef.current = data;
    series.setData(data);
    if (data.length > 0 && chartRef.current && (prevSymbolRef.current !== selectedSymbol || prevCandleLenRef.current === 0)) {
      chartRef.current.timeScale().setVisibleRange({ from: data[0].time, to: data[data.length - 1].time });
    }
    prevSymbolRef.current = selectedSymbol;
    prevCandleLenRef.current = data.length;
    if (showMlMarkers) {
      const times = new Set(data.map((d) => d.time as number));
      const markers = symbolSignals
        .filter((s) => s.signal !== 'NONE' && times.has(s.time))
        .sort((a, b) => a.time - b.time)
        .map((s) => ({
          time: s.time as UTCTimestamp,
          position: (s.signal === 'BUY' ? 'belowBar' : 'aboveBar') as 'belowBar' | 'aboveBar',
          color: s.signal === 'BUY' ? '#3fb950' : '#f85149',
          shape: (s.signal === 'BUY' ? 'arrowUp' : 'arrowDown') as 'arrowUp' | 'arrowDown',
          text: `${s.signal} ${(s.confidence * 100).toFixed(0)}%`,
        }));
      series.setMarkers(markers);
    } else {
      series.setMarkers([]);
    }
  }, [symbolCandles, symbolSignals, showMlMarkers]);

  useEffect(() => {
    const series = equitySeriesRef.current;
    if (!series || equityCurve.length === 0) return;
    const lastCandleTime = symbolCandles.length > 0 ? symbolCandles[symbolCandles.length - 1].time : Math.floor(Date.now() / 1000);
    const tfSeconds = TF_SECONDS[selectedTimeframe] ?? 300;
    const t0 = lastCandleTime - equityCurve.length * tfSeconds;
    series.setData(equityCurve.map((value, i) => ({ time: (t0 + i * tfSeconds) as UTCTimestamp, value })));
  }, [equityCurve, symbolCandles, selectedTimeframe]);

  useEffect(() => {
    if (!candleSeriesRef.current || !equitySeriesRef.current) return;
    const isEquity = chartType === 'equity';
    candleSeriesRef.current.applyOptions({ visible: !isEquity });
    equitySeriesRef.current.applyOptions({ visible: isEquity });
  }, [chartType]);

  useEffect(() => {
    const series = candleSeriesRef.current;
    if (!series) return;
    const seen = new Set<number>();
    const drag = dragRef.current;
    symbolPositions.forEach((pos) => {
      seen.add(pos.ticket);
      const color = pos.side === 'BUY' ? '#3fb950' : '#f85149';
      const existing = linesRef.current.get(pos.ticket);
      const mk = (price: number, lineColor: string, style: LineStyle, title: string) => series.createPriceLine({
        price, color: lineColor, lineWidth: 1, lineStyle: style, axisLabelVisible: true, title,
      });
      if (!existing) {
        linesRef.current.set(pos.ticket, {
          entry: mk(pos.open_price, color, LineStyle.Dashed, `Entry ${pos.ticket}`),
          sl: pos.sl > 0 ? mk(pos.sl, '#f85149', LineStyle.Dotted, 'SL') : null,
          tp: pos.tp > 0 ? mk(pos.tp, '#3fb950', LineStyle.Dotted, 'TP') : null,
        });
        return;
      }
      existing.entry.applyOptions({ price: pos.open_price });
      if (pos.sl > 0) {
        if (existing.sl) { if (!(drag && drag.ticket === pos.ticket && drag.kind === 'sl')) existing.sl.applyOptions({ price: pos.sl }); }
        else existing.sl = mk(pos.sl, '#f85149', LineStyle.Dotted, 'SL');
      } else if (existing.sl) { series.removePriceLine(existing.sl); existing.sl = null; }
      if (pos.tp > 0) {
        if (existing.tp) { if (!(drag && drag.ticket === pos.ticket && drag.kind === 'tp')) existing.tp.applyOptions({ price: pos.tp }); }
        else existing.tp = mk(pos.tp, '#3fb950', LineStyle.Dotted, 'TP');
      } else if (existing.tp) { series.removePriceLine(existing.tp); existing.tp = null; }
    });
    linesRef.current.forEach((lines, ticket) => {
      if (!seen.has(ticket)) {
        series.removePriceLine(lines.entry);
        if (lines.sl) series.removePriceLine(lines.sl);
        if (lines.tp) series.removePriceLine(lines.tp);
        linesRef.current.delete(ticket);
      }
    });
  }, [symbolPositions]);

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;
    const roundPx = (price: number) => {
      const f = Math.pow(10, spec.digits);
      return Math.round(price * f) / f;
    };
    const onMove = (e: MouseEvent) => {
      const drag = dragRef.current;
      const series = candleSeriesRef.current;
      if (!drag || !series) return;
      const rect = container.getBoundingClientRect();
      const y = e.clientY - rect.top;
      const price = series.coordinateToPrice(y);
      if (price === null) return;
      const p = Math.max(0, roundPx(price));
      drag.currentPrice = p;
      const lines = linesRef.current.get(drag.ticket);
      const pos = symbolPositions.find((x) => x.ticket === drag.ticket) ?? useTelemetryStore.getState().positions.find((x) => x.ticket === drag.ticket);
      if (lines && pos) {
        if (drag.kind === 'sl' && lines.sl) lines.sl.applyOptions({ price: p });
        if (drag.kind === 'tp' && lines.tp) lines.tp.applyOptions({ price: p });
        const sl = drag.kind === 'sl' ? p : pos.sl;
        const tp = drag.kind === 'tp' ? p : pos.tp;
        setDragPreview({ x: e.clientX - rect.left, y, ticket: drag.ticket, kind: drag.kind, price: p, impact: estimateImpact(pos.side, pos.open_price, pos.volume_lots, sl, tp, pos.symbol) });
      }
    };
    const onUp = async () => {
      const drag = dragRef.current;
      if (!drag) return;
      dragRef.current = null;
      setDragPreview(null);
      const pos = useTelemetryStore.getState().positions.find((x) => x.ticket === drag.ticket);
      if (!pos) return;
      const prevSl = pos.sl ?? 0;
      const prevTp = pos.tp ?? 0;
      const newSl = drag.kind === 'sl' ? drag.currentPrice : prevSl;
      const newTp = drag.kind === 'tp' ? drag.currentPrice : prevTp;
      if (drag.currentPrice === drag.startPrice) return;
      const requestId = `chart_drag_${Date.now()}_${drag.ticket}`;
      beginLevelsOptimistic(drag.ticket, requestId, newSl, newTp);
      try {
        const res = await api.modifyPositionLevels(drag.ticket, {
          request_id: requestId,
          symbol: pos.symbol,
          sl: newSl > 0 ? newSl : null,
          tp: newTp > 0 ? newTp : null,
          source: 'CHART_DRAG',
          client_timestamp: new Date().toISOString(),
          expected_version: 0,
        });
        if (!res.ok) {
          const rb = res.rollback_to ?? { sl: prevSl, tp: prevTp };
          rollbackLevels(drag.ticket, rb.sl ?? prevSl, rb.tp ?? prevTp, `${res.error_code ?? 'REJECTED'}: ${res.message || 'Modification rejetee'}`);
        }
      } catch (err) {
        rollbackLevels(drag.ticket, prevSl, prevTp, err instanceof Error ? err.message : 'Erreur modification SL/TP');
      }
    };
    const onDown = (e: MouseEvent) => {
      const series = candleSeriesRef.current;
      if (!series || chartType === 'equity') return;
      if (health?.bot_state === 'KILL_SWITCH_ACTIVE') return;
      const rect = container.getBoundingClientRect();
      const y = e.clientY - rect.top;
      let best: { ticket: number; kind: 'sl' | 'tp'; price: number; dist: number } | null = null;
      useTelemetryStore.getState().positions.filter((p) => p.symbol === selectedSymbol).forEach((pos) => {
        (['sl', 'tp'] as const).forEach((kind) => {
          const price = kind === 'sl' ? pos.sl : pos.tp;
          if (!price || price <= 0) return;
          const coord = series.priceToCoordinate(price);
          if (coord === null) return;
          const dist = Math.abs(coord - y);
          if (dist <= 7 && (!best || dist < best.dist)) best = { ticket: pos.ticket, kind, price, dist };
        });
      });
      if (best) {
        const b = best as { ticket: number; kind: 'sl' | 'tp'; price: number; dist: number };
        dragRef.current = { ticket: b.ticket, kind: b.kind, startPrice: b.price, currentPrice: b.price };
        container.style.cursor = 'ns-resize';
        window.addEventListener('mousemove', onMove);
        window.addEventListener('mouseup', onUp, { once: true });
      }
    };
    container.addEventListener('mousedown', onDown);
    return () => {
      container.removeEventListener('mousedown', onDown);
      window.removeEventListener('mousemove', onMove);
      window.removeEventListener('mouseup', onUp);
      container.style.cursor = '';
    };
  }, [selectedSymbol, chartType, spec.digits, symbolPositions, estimateImpact, beginLevelsOptimistic, rollbackLevels, health?.bot_state]);

  const currentPrice = symbolCandles.length > 0 ? symbolCandles[symbolCandles.length - 1].close : 0;
  const prevClose = symbolCandles.length > 1 ? symbolCandles[symbolCandles.length - 2].close : currentPrice;
  const priceChange = prevClose ? ((currentPrice - prevClose) / prevClose) * 100 : 0;
  const spreadPts = tick ? tick.spread_points : null;

  const fmtMoney = (raw: number) => {
    const std = raw / centScale;
    return isCent
      ? `${raw >= 0 ? '+' : ''}${raw.toFixed(2)} ${currencyRaw} (${std >= 0 ? '+' : ''}${std.toFixed(2)} ${currencyStd})`
      : `${raw >= 0 ? '+' : ''}${raw.toFixed(2)} ${currencyRaw}`;
  };

  return (
    <div className="flex flex-col flex-1 min-w-0 min-h-0 h-full bg-bg border-r border-line">
      <div className="flex items-center justify-between flex-wrap gap-2 px-4 py-2 border-b border-line bg-card/50">
        <div className="flex items-center gap-2">
          <select value={selectedSymbol} onChange={(e) => setSelectedSymbol(e.target.value as Symbol)} className="px-2 py-1 bg-bg border border-line rounded text-sm font-mono focus:outline-none focus:border-acc">
            {SYMBOLS.map((s) => <option key={s} value={s}>{s}</option>)}
          </select>
          <select value={selectedTimeframe} onChange={(e) => setSelectedTimeframe(e.target.value as Timeframe)} className="px-2 py-1 bg-bg border border-line rounded text-sm font-mono focus:outline-none focus:border-acc">
            {TIMEFRAMES.map((tf) => <option key={tf} value={tf}>{tf}</option>)}
          </select>
          <div className="flex items-center gap-1 ml-2">
            <button onClick={() => setChartType('candles')} title="Chandeliers" className={`px-2 py-1 rounded text-xs transition-colors ${chartType === 'candles' ? 'bg-acc/20 text-acc' : 'text-mut hover:text-txt'}`}><CandlestickChart className="w-4 h-4" /></button>
            <button onClick={() => setChartType('equity')} title="Courbe d'equite" className={`px-2 py-1 rounded text-xs transition-colors ${chartType === 'equity' ? 'bg-acc/20 text-acc' : 'text-mut hover:text-txt'}`}><LineChart className="w-4 h-4" /></button>
          </div>
          <label className="flex items-center gap-1.5 text-xs text-mut ml-2 cursor-pointer">
            <input type="checkbox" checked={showMlMarkers} onChange={(e) => setShowMlMarkers(e.target.checked)} className="w-3.5 h-3.5" /> ML
          </label>
        </div>
        <div className="flex items-center gap-4">
          <span className="text-xs text-mut">Spread: <span className="font-mono text-acc">{spreadPts !== null ? `${spreadPts} pts` : '—'}</span></span>
          <div className={`flex items-center gap-1 font-mono text-sm ${priceChange >= 0 ? 'text-ok' : 'text-bad'}`}>
            {currentPrice ? currentPrice.toFixed(spec.digits) : '—'}
            <span className="text-xs">({priceChange >= 0 ? '+' : ''}{priceChange.toFixed(2)}%)</span>
          </div>
          <button onClick={() => setIsFullscreen(!isFullscreen)} className="p-1 rounded hover:bg-line transition-colors text-mut hover:text-txt">
            {isFullscreen ? <Minimize2 className="w-4 h-4" /> : <Maximize2 className="w-4 h-4" />}
          </button>
        </div>
      </div>
      {lastLevelsError && (
        <div className="px-4 py-1.5 text-xs font-mono bg-bad/10 border-b border-bad/30 text-bad">SL/TP rollback: {lastLevelsError}</div>
      )}
      {symbolPositions.length > 0 && (
        <div className="px-4 py-1 text-[11px] text-mut border-b border-line bg-card/30">Glissez les lignes SL/TP (rouge/vert) pour modifier les niveaux — rollback automatique en cas de rejet.</div>
      )}
      <div className="flex-1 relative min-h-0 min-w-0">
        <div ref={containerRef} className={`absolute inset-0 ${isFullscreen ? 'fixed inset-0 z-50 bg-bg' : ''}`} />
        {dragPreview && (
          <div className="absolute z-20 pointer-events-none bg-card border border-acc rounded-lg px-3 py-2 font-mono text-[11px] shadow-xl" style={{ left: dragPreview.x + 14, top: Math.max(8, dragPreview.y - 96) }}>
            <div className="text-acc font-semibold">{dragPreview.kind.toUpperCase()} #{dragPreview.ticket} → {dragPreview.price.toFixed(spec.digits)}</div>
            <div className="text-bad">Perte estimee: {fmtMoney(dragPreview.impact.estimated_loss_raw)}</div>
            <div className="text-ok">Profit estime: {fmtMoney(dragPreview.impact.estimated_profit_raw)}</div>
            <div className="text-mut mt-0.5">Relachez pour confirmer</div>
          </div>
        )}
      </div>
    </div>
  );
}
