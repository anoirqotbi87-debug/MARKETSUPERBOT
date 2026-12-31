import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  ColorType,
  LineStyle,
  createChart,
  type IChartApi,
  type IPriceLine,
  type ISeriesApi,
  type SeriesMarker,
  type Time,
  type UTCTimestamp,
} from 'lightweight-charts';
import {
  CandlestickChart,
  LineChart,
  Maximize2,
  Minimize2,
  PanelRightClose,
  PanelRightOpen,
  Radio,
} from 'lucide-react';
import { useTelemetryStore } from '@/store/useTelemetryStore';
import { api } from '@/services/api';
import {
  DEFAULT_SYMBOLS,
  TIMEFRAMES,
  type ImpactEstimate,
  type Timeframe,
} from '@/types/telemetry';
import { cn, formatPrice, specFor } from '@/lib/format';
import { tf, tr } from '@/lib/i18n';
import { useValueFlash } from '@/hooks/useValueFlash';

const TF_SECONDS: Record<Timeframe, number> = { M1: 60, M5: 300, M15: 900, H1: 3600, H4: 14400, D1: 86400 };

interface DragPreview {
  x: number;
  y: number;
  ticket: number;
  kind: 'sl' | 'tp';
  price: number;
  impact: ImpactEstimate;
}

function spreadLimitFor(symbol: string, config: ReturnType<typeof useTelemetryStore.getState>['config']): number | null {
  if (!config) return null;
  const s = symbol.toUpperCase();
  if ((s.includes('XAU') || s.includes('XAG')) && config.max_spread_points_metals != null) return config.max_spread_points_metals;
  if ((s.includes('BTC') || s.includes('ETH')) && config.max_spread_points_crypto != null) return config.max_spread_points_crypto;
  return config.max_spread_points;
}

export function ChartPanel() {
  const containerRef = useRef<HTMLDivElement>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const candleSeriesRef = useRef<ISeriesApi<'Candlestick'> | null>(null);
  const equitySeriesRef = useRef<ISeriesApi<'Line'> | null>(null);
  const volumeSeriesRef = useRef<ISeriesApi<'Histogram'> | null>(null);
  const linesRef = useRef<Map<number, { entry: IPriceLine; sl: IPriceLine | null; tp: IPriceLine | null }>>(new Map());
  const lastCandleDataRef = useRef<Array<{ time: UTCTimestamp; open: number; high: number; low: number; close: number }>>([]);
  const prevSymbolRef = useRef<string>('');
  const prevCandleLenRef = useRef<number>(0);
  const equityShownRef = useRef(false);
  const dragRef = useRef<{ ticket: number; kind: 'sl' | 'tp'; startPrice: number; currentPrice: number } | null>(null);

  const selectedSymbol = useTelemetryStore((s) => s.selectedSymbol);
  const selectedTimeframe = useTelemetryStore((s) => s.selectedTimeframe);
  const chartType = useTelemetryStore((s) => s.chartType);
  const candlesMap = useTelemetryStore((s) => s.candles);
  const signalsMap = useTelemetryStore((s) => s.signals);
  const positions = useTelemetryStore((s) => s.positions);
  const equityCurve = useTelemetryStore((s) => s.equityCurve);
  const account = useTelemetryStore((s) => s.account);
  const config = useTelemetryStore((s) => s.config);
  const ticks = useTelemetryStore((s) => s.ticks);
  const showMlMarkers = useTelemetryStore((s) => s.showMlMarkers);
  const showVolume = useTelemetryStore((s) => s.showVolume);
  const lastLevelsError = useTelemetryStore((s) => s.lastLevelsError);
  const health = useTelemetryStore((s) => s.health);
  const rightPanelOpen = useTelemetryStore((s) => s.rightPanelOpen);
  const setSelectedSymbol = useTelemetryStore((s) => s.setSelectedSymbol);
  const setSelectedTimeframe = useTelemetryStore((s) => s.setSelectedTimeframe);
  const setChartType = useTelemetryStore((s) => s.setChartType);
  const setShowMlMarkers = useTelemetryStore((s) => s.setShowMlMarkers);
  const setShowVolume = useTelemetryStore((s) => s.setShowVolume);
  const toggleRightPanel = useTelemetryStore((s) => s.toggleRightPanel);
  const beginLevelsOptimistic = useTelemetryStore((s) => s.beginLevelsOptimistic);
  const rollbackLevels = useTelemetryStore((s) => s.rollbackLevels);

  const [isFullscreen, setIsFullscreen] = useState(false);
  const [dragPreview, setDragPreview] = useState<DragPreview | null>(null);

  const spec = specFor(selectedSymbol);
  const symbolCandles = useMemo(() => candlesMap.get(selectedSymbol) ?? [], [candlesMap, selectedSymbol]);
  const symbolSignals = useMemo(() => signalsMap.get(selectedSymbol) ?? [], [signalsMap, selectedSymbol]);
  const symbolPositions = useMemo(() => positions.filter((p) => p.symbol === selectedSymbol), [positions, selectedSymbol]);
  const tick = ticks.get(selectedSymbol);
  const centScale = account?.cent_scale && account.cent_scale > 0 ? account.cent_scale : 1;
  const isCent = centScale > 1;
  const currencyRaw = account?.currency ?? 'USD';
  const currencyStd = isCent ? (currencyRaw === 'USC' ? 'USD' : currencyRaw.replace(/C$/, '')) : currencyRaw;

  const availableSymbols = useMemo(() => {
    const ordered: string[] = [];
    const add = (s: string) => {
      if (s && !ordered.includes(s)) ordered.push(s);
    };
    const configured = config?.symbols ?? [];
    if (configured.length > 0) configured.forEach(add);
    else DEFAULT_SYMBOLS.forEach(add);
    candlesMap.forEach((list, s) => {
      if (list && list.length > 0) add(s);
    });
    positions.forEach((p) => add(p.symbol));
    add(selectedSymbol);
    return ordered;
  }, [config?.symbols, candlesMap, positions, selectedSymbol]);

  const estimateImpact = useCallback(
    (side: string, entry: number, volume: number, sl: number, tp: number, symbol: string): ImpactEstimate => {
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
    },
    [centScale]
  );

  // Création du graphique (une fois) + ResizeObserver sans réinitialiser les données
  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;
    const initialSpec = specFor(useTelemetryStore.getState().selectedSymbol);
    const chart = createChart(el, {
      width: Math.max(el.clientWidth, 1),
      height: Math.max(el.clientHeight, 1),
      layout: {
        background: { type: ColorType.Solid, color: '#090C10' },
        textColor: '#8B98A9',
        fontFamily: "'JetBrains Mono', ui-monospace, monospace",
        fontSize: 11,
      },
      grid: {
        vertLines: { color: 'rgba(255,255,255,0.035)' },
        horzLines: { color: 'rgba(255,255,255,0.035)' },
      },
      rightPriceScale: { borderColor: 'rgba(255,255,255,0.07)' },
      timeScale: { borderColor: 'rgba(255,255,255,0.07)', timeVisible: true, secondsVisible: false, rightOffset: 6 },
      crosshair: {
        mode: 1,
        vertLine: { color: 'rgba(59,130,246,0.45)', width: 1, labelBackgroundColor: '#1D4ED8' },
        horzLine: { color: 'rgba(59,130,246,0.45)', width: 1, labelBackgroundColor: '#1D4ED8' },
      },
      handleScroll: true,
      handleScale: true,
    });
    chartRef.current = chart;

    const candleSeries = chart.addCandlestickSeries({
      upColor: '#10B981',
      downColor: '#EF4444',
      borderUpColor: '#10B981',
      borderDownColor: '#EF4444',
      wickUpColor: '#10B981',
      wickDownColor: '#EF4444',
      priceFormat: { type: 'price', precision: initialSpec.digits, minMove: initialSpec.point },
    });
    candleSeriesRef.current = candleSeries;

    const volumeSeries = chart.addHistogramSeries({
      priceFormat: { type: 'volume' },
      priceScaleId: 'volume',
      color: 'rgba(59,130,246,0.35)',
      lastValueVisible: false,
      priceLineVisible: false,
    });
    chart.priceScale('volume').applyOptions({ scaleMargins: { top: 0.82, bottom: 0 } });
    volumeSeriesRef.current = volumeSeries;

    const equitySeries = chart.addLineSeries({
      color: '#3B82F6',
      lineWidth: 2,
      priceFormat: { type: 'price', precision: 2, minMove: 0.01 },
      visible: false,
    });
    equitySeriesRef.current = equitySeries;

    let frame = 0;
    const ro = new ResizeObserver(() => {
      if (frame) cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => {
        const node = containerRef.current;
        if (!node || !chartRef.current) return;
        const w = node.clientWidth;
        const h = node.clientHeight;
        if (w > 0 && h > 0) chartRef.current.resize(w, h);
      });
    });
    ro.observe(el);

    return () => {
      if (frame) cancelAnimationFrame(frame);
      ro.disconnect();
      linesRef.current.forEach((l) => {
        candleSeries.removePriceLine(l.entry);
        if (l.sl) candleSeries.removePriceLine(l.sl);
        if (l.tp) candleSeries.removePriceLine(l.tp);
      });
      linesRef.current.clear();
      chart.remove();
      chartRef.current = null;
      candleSeriesRef.current = null;
      equitySeriesRef.current = null;
      volumeSeriesRef.current = null;
    };
  }, []);

  useEffect(() => {
    candleSeriesRef.current?.applyOptions({
      priceFormat: { type: 'price', precision: spec.digits, minMove: spec.point },
    });
  }, [spec.digits, spec.point]);

  useEffect(() => {
    if (!isFullscreen) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setIsFullscreen(false);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [isFullscreen]);

  // Données bougies + volumes + marqueurs signaux
  useEffect(() => {
    const series = candleSeriesRef.current;
    if (!series) return;
    const byTime = new Map<number, (typeof symbolCandles)[number]>();
    symbolCandles.forEach((c) => byTime.set(c.time, c));
    const sorted = [...byTime.values()].sort((a, b) => a.time - b.time);
    const data = sorted.map((c) => ({
      time: c.time as UTCTimestamp,
      open: c.open,
      high: c.high,
      low: c.low,
      close: c.close,
    }));
    lastCandleDataRef.current = data;
    series.setData(data);

    const volume = volumeSeriesRef.current;
    if (volume) {
      volume.setData(
        sorted.map((c) => ({
          time: c.time as UTCTimestamp,
          value: c.volume,
          color: c.close >= c.open ? 'rgba(16,185,129,0.32)' : 'rgba(239,68,68,0.32)',
        }))
      );
    }

    const symbolChanged = prevSymbolRef.current !== selectedSymbol;
    if (data.length > 0 && chartRef.current && (symbolChanged || prevCandleLenRef.current === 0)) {
      chartRef.current.timeScale().fitContent();
    }
    prevSymbolRef.current = selectedSymbol;
    prevCandleLenRef.current = data.length;

    if (showMlMarkers && data.length > 0) {
      const times = data.map((d) => d.time as number);
      const snapToCandle = (t: number): number => {
        let lo = 0;
        let hi = times.length - 1;
        let res = times[0];
        while (lo <= hi) {
          const mid = (lo + hi) >> 1;
          if (times[mid] <= t) {
            res = times[mid];
            lo = mid + 1;
          } else {
            hi = mid - 1;
          }
        }
        return res;
      };
      const markers: SeriesMarker<Time>[] = symbolSignals
        .filter((s) => s.signal !== 'NONE')
        .slice(-30)
        .sort((a, b) => a.time - b.time)
        .map((s) => ({
          time: snapToCandle(s.time) as UTCTimestamp,
          position: (s.signal === 'BUY' ? 'belowBar' : 'aboveBar') as 'belowBar' | 'aboveBar',
          color: s.signal === 'BUY' ? '#10B981' : '#EF4444',
          shape: (s.signal === 'BUY' ? 'arrowUp' : 'arrowDown') as 'arrowUp' | 'arrowDown',
          text: `${s.signal} ${(s.confidence * 100).toFixed(0)}%`,
        }));
      series.setMarkers(markers);
    } else {
      series.setMarkers([]);
    }
  }, [symbolCandles, symbolSignals, showMlMarkers, selectedSymbol]);

  // Courbe d'équité : série alimentée uniquement en mode « équité ». En mode chandeliers elle est vidée,
  // sinon ses timestamps (~3,6 jours pour 859 points) étendent l'échelle de temps partagée et fitContent()
  // comprime les 200 bougies du symbole dans une mince bande à droite (fond noir + volume seulement).
  useEffect(() => {
    const series = equitySeriesRef.current;
    const chart = chartRef.current;
    if (!series || !chart) return;
    if (chartType !== 'equity' || equityCurve.length === 0) {
      series.setData([]);
      if (equityShownRef.current) {
        equityShownRef.current = false;
        if (chartType !== 'equity') chart.timeScale().fitContent();
      }
      return;
    }
    const lastCandleTime = symbolCandles.length > 0 ? symbolCandles[symbolCandles.length - 1].time : Math.floor(Date.now() / 1000);
    const tfSeconds = TF_SECONDS[selectedTimeframe] ?? 300;
    const t0 = lastCandleTime - equityCurve.length * tfSeconds;
    series.setData(equityCurve.map((value, i) => ({ time: (t0 + i * tfSeconds) as UTCTimestamp, value })));
    if (!equityShownRef.current) {
      equityShownRef.current = true;
      chart.timeScale().fitContent();
    }
  }, [chartType, equityCurve, symbolCandles, selectedTimeframe]);

  useEffect(() => {
    if (!candleSeriesRef.current || !equitySeriesRef.current) return;
    const isEquity = chartType === 'equity';
    candleSeriesRef.current.applyOptions({ visible: !isEquity });
    equitySeriesRef.current.applyOptions({ visible: isEquity });
    volumeSeriesRef.current?.applyOptions({ visible: !isEquity && showVolume });
  }, [chartType, showVolume]);

  // Lignes d'entrée / SL / TP des positions du symbole courant
  useEffect(() => {
    const series = candleSeriesRef.current;
    if (!series) return;
    const seen = new Set<number>();
    const drag = dragRef.current;
    symbolPositions.forEach((pos) => {
      seen.add(pos.ticket);
      const color = pos.side === 'BUY' ? '#10B981' : '#EF4444';
      const existing = linesRef.current.get(pos.ticket);
      const mk = (price: number, lineColor: string, style: LineStyle, title: string) =>
        series.createPriceLine({ price, color: lineColor, lineWidth: 1, lineStyle: style, axisLabelVisible: true, title });
      if (!existing) {
        linesRef.current.set(pos.ticket, {
          entry: mk(pos.open_price, color, LineStyle.Dashed, `Entry ${pos.ticket}`),
          sl: pos.sl > 0 ? mk(pos.sl, '#EF4444', LineStyle.Dotted, 'SL') : null,
          tp: pos.tp > 0 ? mk(pos.tp, '#10B981', LineStyle.Dotted, 'TP') : null,
        });
        return;
      }
      existing.entry.applyOptions({ price: pos.open_price });
      if (pos.sl > 0) {
        if (existing.sl) {
          if (!(drag && drag.ticket === pos.ticket && drag.kind === 'sl')) existing.sl.applyOptions({ price: pos.sl });
        } else {
          existing.sl = mk(pos.sl, '#EF4444', LineStyle.Dotted, 'SL');
        }
      } else if (existing.sl) {
        series.removePriceLine(existing.sl);
        existing.sl = null;
      }
      if (pos.tp > 0) {
        if (existing.tp) {
          if (!(drag && drag.ticket === pos.ticket && drag.kind === 'tp')) existing.tp.applyOptions({ price: pos.tp });
        } else {
          existing.tp = mk(pos.tp, '#10B981', LineStyle.Dotted, 'TP');
        }
      } else if (existing.tp) {
        series.removePriceLine(existing.tp);
        existing.tp = null;
      }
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

  // Drag & drop des lignes SL/TP avec rollback automatique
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
      const pos =
        symbolPositions.find((x) => x.ticket === drag.ticket) ??
        useTelemetryStore.getState().positions.find((x) => x.ticket === drag.ticket);
      if (lines && pos) {
        if (drag.kind === 'sl' && lines.sl) lines.sl.applyOptions({ price: p });
        if (drag.kind === 'tp' && lines.tp) lines.tp.applyOptions({ price: p });
        const sl = drag.kind === 'sl' ? p : pos.sl;
        const tp = drag.kind === 'tp' ? p : pos.tp;
        setDragPreview({
          x: e.clientX - rect.left,
          y,
          ticket: drag.ticket,
          kind: drag.kind,
          price: p,
          impact: estimateImpact(pos.side, pos.open_price, pos.volume_lots, sl, tp, pos.symbol),
        });
      }
    };
    const onUp = async () => {
      const drag = dragRef.current;
      if (!drag) return;
      dragRef.current = null;
      setDragPreview(null);
      container.style.cursor = '';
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
          rollbackLevels(drag.ticket, rb.sl ?? prevSl, rb.tp ?? prevTp, `${res.error_code ?? 'REJECTED'}: ${res.message || tr('Modification rejetée')}`);
        }
      } catch (err) {
        rollbackLevels(drag.ticket, prevSl, prevTp, err instanceof Error ? err.message : tr('Erreur modification SL/TP'));
      }
    };
    const onDown = (e: MouseEvent) => {
      const series = candleSeriesRef.current;
      if (!series || chartType === 'equity') return;
      if (health?.bot_state === 'KILL_SWITCH_ACTIVE') return;
      const rect = container.getBoundingClientRect();
      const y = e.clientY - rect.top;
      let best: { ticket: number; kind: 'sl' | 'tp'; price: number; dist: number } | null = null;
      useTelemetryStore
        .getState()
        .positions.filter((p) => p.symbol === selectedSymbol)
        .forEach((pos) => {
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

  const lastCandle = symbolCandles.length > 0 ? symbolCandles[symbolCandles.length - 1] : null;
  const currentPrice = lastCandle?.close ?? tick?.bid ?? 0;
  const prevClose = symbolCandles.length > 1 ? symbolCandles[symbolCandles.length - 2].close : currentPrice;
  const priceChange = prevClose ? ((currentPrice - prevClose) / prevClose) * 100 : 0;
  const priceFlash = useValueFlash(currentPrice || null);
  const spreadPts = tick?.spread_points ?? null;
  const spreadLimit = spreadLimitFor(selectedSymbol, config);
  const spreadExceeded = spreadPts !== null && spreadLimit !== null && spreadPts > spreadLimit;

  const fmtMoney = (raw: number) => {
    const std = raw / centScale;
    return isCent
      ? `${raw >= 0 ? '+' : ''}${raw.toFixed(2)} ${currencyRaw} (${std >= 0 ? '+' : ''}${std.toFixed(2)} ${currencyStd})`
      : `${raw >= 0 ? '+' : ''}${raw.toFixed(2)} ${currencyRaw}`;
  };

  return (
    <div className="flex flex-col flex-1 min-w-0 min-h-0 h-full bg-bg">
      <div className="h-10 shrink-0 flex items-center justify-between gap-2 px-2.5 border-b border-line bg-card/40 overflow-x-auto md:overflow-hidden scrollbar-none">
        <div className="flex items-center gap-1.5 min-w-0 shrink-0">
          <select
            value={selectedSymbol}
            onChange={(e) => setSelectedSymbol(e.target.value)}
            className="select-dark font-mono font-semibold text-txt min-w-[92px]"
            title={tr('Symbole')}
          >
            {availableSymbols.map((s) => (
              <option key={s} value={s}>
                {s}
              </option>
            ))}
          </select>
          <select
            value={selectedTimeframe}
            onChange={(e) => setSelectedTimeframe(e.target.value as Timeframe)}
            className="select-dark font-mono"
            title={tf('Timeframe (données serveur : {tf})', { tf: config?.timeframe ?? 'M5' })}
          >
            {TIMEFRAMES.map((tf) => (
              <option key={tf} value={tf}>
                {tf}
              </option>
            ))}
          </select>
          {config?.timeframe && selectedTimeframe !== config.timeframe && (
            <span className="hidden xl:inline text-[9.5px] font-mono text-warn/80 whitespace-nowrap" title={tr('Le backend ne fournit que le timeframe configuré')}>
              {tf('flux {tf}', { tf: config.timeframe })}
            </span>
          )}
          <div className="w-px h-4 bg-line mx-0.5" />
          <button
            type="button"
            onClick={() => setChartType('candles')}
            title={tr('Chandeliers')}
            className={cn('h-7 px-1.5 rounded-md transition-colors duration-150', chartType === 'candles' ? 'bg-acc/15 text-acc' : 'text-mut hover:text-txt hover:bg-white/[0.05]')}
          >
            <CandlestickChart className="w-4 h-4" />
          </button>
          <button
            type="button"
            onClick={() => setChartType('equity')}
            title={tr("Courbe d'équité")}
            className={cn('h-7 px-1.5 rounded-md transition-colors duration-150', chartType === 'equity' ? 'bg-acc/15 text-acc' : 'text-mut hover:text-txt hover:bg-white/[0.05]')}
          >
            <LineChart className="w-4 h-4" />
          </button>
          <div className="w-px h-4 bg-line mx-0.5" />
          <button
            type="button"
            onClick={() => setShowMlMarkers(!showMlMarkers)}
            title={tr('Indicateur : marqueurs de signaux ML')}
            className={cn(
              'h-6 px-2 rounded-md border text-[10px] font-mono transition-colors duration-150',
              showMlMarkers ? 'border-acc/40 bg-acc/10 text-acc' : 'border-line text-dim hover:text-mut'
            )}
          >
            ML
          </button>
          <button
            type="button"
            onClick={() => setShowVolume(!showVolume)}
            title={tr('Indicateur : volume')}
            className={cn(
              'h-6 px-2 rounded-md border text-[10px] font-mono transition-colors duration-150',
              showVolume ? 'border-acc/40 bg-acc/10 text-acc' : 'border-line text-dim hover:text-mut'
            )}
          >
            VOL
          </button>
        </div>

        <div className="flex items-center gap-2.5 shrink-0">
          <span
            className={cn('hidden md:inline-flex items-center gap-1 text-[11px] font-mono whitespace-nowrap', spreadExceeded ? 'text-bad' : 'text-mut')}
            title={spreadLimit !== null ? tf('Spread courant vs limite {limit} pts', { limit: spreadLimit }) : tr('Spread courant')}
          >
            Spread <span className={spreadExceeded ? 'text-bad font-semibold' : 'text-acc'}>{spreadPts !== null ? `${spreadPts} pts` : '—'}</span>
            {spreadLimit !== null && <span className="text-dim">/ {spreadLimit}</span>}
          </span>
          <span
            className={cn(
              'flex items-center gap-1 font-mono text-xs font-semibold whitespace-nowrap rounded px-1',
              currentPrice && priceChange >= 0 ? 'text-ok' : currentPrice ? 'text-bad' : 'text-mut',
              priceFlash === 'up' && 'animate-flash-up',
              priceFlash === 'down' && 'animate-flash-down'
            )}
            title={tf('Dernier prix {symbol}', { symbol: selectedSymbol })}
          >
            {currentPrice ? formatPrice(currentPrice, selectedSymbol) : '—'}
            <span className="text-[10px] font-normal opacity-80">
              ({priceChange >= 0 ? '+' : ''}
              {priceChange.toFixed(2)}%)
            </span>
          </span>
          <button
            type="button"
            onClick={toggleRightPanel}
            className="p-1 rounded-md hover:bg-white/[0.06] text-mut hover:text-txt transition-colors hidden md:inline-flex"
            title={rightPanelOpen ? tr('Rétracter le panneau droit') : tr('Déployer le panneau droit')}
          >
            {rightPanelOpen ? <PanelRightClose className="w-4 h-4" /> : <PanelRightOpen className="w-4 h-4" />}
          </button>
          <button
            type="button"
            onClick={() => setIsFullscreen(true)}
            className="p-1 rounded-md hover:bg-white/[0.06] text-mut hover:text-txt transition-colors"
            title={tr('Plein écran')}
          >
            <Maximize2 className="w-4 h-4" />
          </button>
        </div>
      </div>

      {lastLevelsError && (
        <div className="shrink-0 px-3 py-1 text-[11px] font-mono bg-bad/10 border-b border-bad/30 text-bad truncate" title={lastLevelsError}>
          SL/TP rollback : {lastLevelsError}
        </div>
      )}
      {symbolPositions.length > 0 && !lastLevelsError && (
        <div className="shrink-0 px-3 h-5 flex items-center text-[10px] text-dim border-b border-line bg-card/25">
          {tr('Glissez les lignes SL/TP (rouge/vert) pour modifier les niveaux — rollback automatique en cas de rejet.')}
        </div>
      )}

      <div className="flex-1 relative min-h-0 min-w-0">
        <div
          ref={containerRef}
          className={cn('absolute inset-0', isFullscreen && 'fixed inset-0 z-[70] bg-bg')}
          title={tr('Graphique Lightweight Charts — glissez les lignes SL/TP pour les modifier')}
        />

        {lastCandle && (
          <div className="absolute left-2.5 top-2 z-10 pointer-events-none rounded-lg border border-line bg-card/75 backdrop-blur-sm px-2.5 py-1.5">
            <div className="flex items-center gap-1.5 text-[10px] font-mono text-mut leading-none">
              <Radio className="w-3 h-3 text-acc" />
              <span className="font-semibold text-txt">{selectedSymbol}</span>
              <span className="text-dim">·</span>
              <span>{config?.timeframe ?? selectedTimeframe}</span>
              {chartType === 'equity' && <span className="text-acc">· {tr('ÉQUITÉ')}</span>}
            </div>
            {chartType === 'candles' && (
              <div className="mt-1 flex items-center gap-2 text-[10px] font-mono leading-none">
                <span className="text-dim">O</span>
                <span>{formatPrice(lastCandle.open, selectedSymbol)}</span>
                <span className="text-dim">H</span>
                <span>{formatPrice(lastCandle.high, selectedSymbol)}</span>
                <span className="text-dim">L</span>
                <span>{formatPrice(lastCandle.low, selectedSymbol)}</span>
                <span className="text-dim">C</span>
                <span className={lastCandle.close >= lastCandle.open ? 'text-ok' : 'text-bad'}>{formatPrice(lastCandle.close, selectedSymbol)}</span>
              </div>
            )}
          </div>
        )}

        {isFullscreen && (
          <button
            type="button"
            onClick={() => setIsFullscreen(false)}
            className="absolute top-2 right-2 z-[75] h-8 px-2.5 rounded-md border border-line bg-card/90 text-mut hover:text-txt text-xs inline-flex items-center gap-1.5"
            title={tr('Quitter le plein écran (Échap)')}
          >
            <Minimize2 className="w-4 h-4" /> {tr('Quitter')}
          </button>
        )}

        {symbolCandles.length === 0 && (
          <div className="absolute inset-0 z-10 flex flex-col items-center justify-center gap-1.5 pointer-events-none text-mut">
            <CandlestickChart className="w-8 h-8 opacity-30" />
            <p className="text-xs font-medium">{tf('En attente des bougies {symbol}…', { symbol: selectedSymbol })}</p>
            <p className="text-[10px] text-dim font-mono">{tf('Flux MT5 · timeframe configuré {tf}', { tf: config?.timeframe ?? 'M5' })}</p>
          </div>
        )}

        {dragPreview && (
          <div
            className="absolute z-20 pointer-events-none bg-card border border-acc/50 rounded-lg px-3 py-2 font-mono text-[11px] shadow-2xl"
            style={{ left: dragPreview.x + 14, top: Math.max(8, dragPreview.y - 96) }}
          >
            <div className="text-acc font-semibold">
              {dragPreview.kind.toUpperCase()} #{dragPreview.ticket} → {dragPreview.price.toFixed(spec.digits)}
            </div>
            <div className="text-bad">{tr('Perte estimée :')} {fmtMoney(dragPreview.impact.estimated_loss_raw)}</div>
            <div className="text-ok">{tr('Profit estimé :')} {fmtMoney(dragPreview.impact.estimated_profit_raw)}</div>
            <div className="text-mut mt-0.5">{tr('Relâchez pour confirmer')}</div>
          </div>
        )}
      </div>
    </div>
  );
}
