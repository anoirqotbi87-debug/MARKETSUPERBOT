import { useEffect, useRef, useState, useCallback } from 'react';
import { useTelemetryStore } from '@/store/useTelemetryStore';
import { createChart, IChartApi, ISeriesApi } from 'lightweight-charts';
import { Minimize2, Maximize2, LineChart, CandlestickChart } from 'lucide-react';
import type { Symbol, Timeframe, CandlePoint, SignalMarker, PositionItem } from '@/types/telemetry';

const SYMBOLS: Symbol[] = ['EURUSDc', 'XAUUSDc', 'BTCUSDc'];
const TIMEFRAMES: Timeframe[] = ['M1', 'M5', 'M15', 'H1', 'H4', 'D1'];

const SYMBOL_SPECS: Record<Symbol, { digits: number; point: number }> = {
  EURUSDc: { digits: 5, point: 0.00001 },
  XAUUSDc: { digits: 2, point: 0.01 },
  BTCUSDc: { digits: 2, point: 0.01 },
};

type WhitespaceData = { time: number };
type CandlestickDataItem = { time: number; open: number; high: number; low: number; close: number };
type LineDataItem = { time: number; value: number };
type SeriesMarkerItem = { time: number; position: 'aboveBar' | 'belowBar'; color: string; shape: 'circle' | 'arrowDown' | 'arrowUp'; text: string };

export function ChartPanel() {
  const containerRef = useRef<HTMLDivElement>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const candleSeriesRef = useRef<ISeriesApi<'Candlestick'> | null>(null);
  const equitySeriesRef = useRef<ISeriesApi<'Line'> | null>(null);
  const signalMarkersRef = useRef<SeriesMarkerItem[]>([]);
  const positionLinesRef = useRef<Map<number, { sl?: any; tp?: any; entry: any }>>(new Map());

  const selectedSymbol = useTelemetryStore((s) => s.selectedSymbol);
  const selectedTimeframe = useTelemetryStore((s) => s.selectedTimeframe);
  const chartType = useTelemetryStore((s) => s.chartType);
  const candlesMap = useTelemetryStore((s) => s.candles);
  const signalsMap = useTelemetryStore((s) => s.signals);
  const positions = useTelemetryStore((s) => s.positions);
  const equityCurve = useTelemetryStore((s) => s.equityCurve);
  const setSelectedSymbol = useTelemetryStore((s) => s.setSelectedSymbol);
  const setSelectedTimeframe = useTelemetryStore((s) => s.setSelectedTimeframe);
  const setChartType = useTelemetryStore((s) => s.setChartType);

  const [isFullscreen, setIsFullscreen] = useState(false);
  const animationFrameRef = useRef<number>();
  const pendingCandlesRef = useRef<CandlePoint[]>([]);
  const pendingSignalsRef = useRef<SignalMarker[]>([]);
  const pendingPositionsRef = useRef<PositionItem[]>([]);
  const pendingEquityRef = useRef<number[]>([]);

  const spec = SYMBOL_SPECS[selectedSymbol];
  const symbolCandles = candlesMap.get(selectedSymbol) || [];
  const symbolSignals = signalsMap.get(selectedSymbol) || [];
  const symbolPositions = positions.filter((p) => p.symbol === selectedSymbol);

  useEffect(() => {
    if (!containerRef.current) return;

    const chartOptions = {
      layout: {
        background: { type: 'solid' as const, color: '#0b0f14' },
        textColor: '#8b98a9',
        fontFamily: 'JetBrains Mono, monospace',
        fontSize: 11,
      },
      grid: {
        vertLines: { color: '#243142', style: 0, visible: true },
        horzLines: { color: '#243142', style: 0, visible: true },
      },
      rightPriceScale: {
        borderColor: '#243142',
        scaleMargins: { top: 0.1, bottom: 0.1 },
        mode: 1,
        autoScale: true,
        invertScale: false,
        alignLabels: false,
        borderVisible: true,
        entireTextOnly: false,
        visible: true,
        drawTicks: true,
      },
      timeScale: {
        borderColor: '#243142',
        timeVisible: true,
        secondsVisible: false,
        fixLeftEdge: true,
        fixRightEdge: true,
        rightOffset: 0,
        barSpacing: 6,
        minBarSpacing: 0.5,
        lockVisibleTimeRangeOnResize: false,
        rightOffsetForInverseScale: 0,
        tickMarkFormatter: undefined,
        visible: true,
      },
      crosshair: {
        mode: 1,
        vertLine: { color: '#2f81f7', width: 1, style: 2, visible: true, labelVisible: true, labelBackgroundColor: '#2f81f7' },
        horzLine: { color: '#2f81f7', width: 1, style: 2, visible: true, labelVisible: true, labelBackgroundColor: '#2f81f7' },
      },
      handleScroll: { mouseWheel: true, pressedMouseMove: true, horzTouchDrag: true, vertTouchDrag: true },
      handleScale: { mouseWheel: true, pinch: true, axisPressedMouseMove: true, axisDoubleClickReset: true },
    };

    const chart = createChart(containerRef.current, chartOptions);
    chartRef.current = chart;

    const candleSeries = chart.addCandlestickSeries({
      upColor: '#3fb950',
      downColor: '#f85149',
      borderUpColor: '#3fb950',
      borderDownColor: '#f85149',
      wickUpColor: '#3fb950',
      wickDownColor: '#f85149',
      priceFormat: {
        type: 'price',
        precision: spec.digits,
        minMove: spec.point,
      },
    });
    candleSeriesRef.current = candleSeries;

    const equitySeries = chart.addLineSeries({
      color: '#2f81f7',
      lineWidth: 2,
      priceFormat: { type: 'price', precision: 2, minMove: 0.01 },
      visible: false,
    });
    equitySeriesRef.current = equitySeries;

    if (symbolCandles.length > 0) {
      const candleData: CandlestickDataItem[] = symbolCandles.map((c) => ({
        time: c.time,
        open: c.open,
        high: c.high,
        low: c.low,
        close: c.close,
      }));
      candleSeries.setData(candleData);
    }

    updateSignals(symbolSignals);
    updatePositions(symbolPositions);
    updateEquityCurve(equityCurve);

    const resizeObserver = new ResizeObserver(() => {
      if (containerRef.current && chartRef.current) {
        chartRef.current.resize(containerRef.current.clientWidth, containerRef.current.clientHeight);
      }
    });
    resizeObserver.observe(containerRef.current);

    startRenderLoop();

    return () => {
      resizeObserver.disconnect();
      stopRenderLoop();
      if (chartRef.current && candleSeriesRef.current) {
        chartRef.current.removeSeries(candleSeriesRef.current);
      }
      if (chartRef.current && equitySeriesRef.current) {
        chartRef.current.removeSeries(equitySeriesRef.current);
      }
      chartRef.current = null;
      candleSeriesRef.current = null;
      equitySeriesRef.current = null;
    };
  }, []);

  const startRenderLoop = () => {
    const loop = () => {
      flushPendingUpdates();
      animationFrameRef.current = requestAnimationFrame(loop);
    };
    animationFrameRef.current = requestAnimationFrame(loop);
  };

  const stopRenderLoop = () => {
    if (animationFrameRef.current) {
      cancelAnimationFrame(animationFrameRef.current);
      animationFrameRef.current = undefined;
    }
  };

  const flushPendingUpdates = () => {
    if (pendingCandlesRef.current.length > 0 && candleSeriesRef.current) {
      const candleData: CandlestickDataItem[] = pendingCandlesRef.current.map((c) => ({
        time: c.time,
        open: c.open,
        high: c.high,
        low: c.low,
        close: c.close,
      }));
      candleSeriesRef.current.setData(candleData);
      pendingCandlesRef.current = [];
    }

    if (pendingSignalsRef.current.length > 0 && candleSeriesRef.current) {
      updateSignals(pendingSignalsRef.current);
      pendingSignalsRef.current = [];
    }

    if (pendingPositionsRef.current.length > 0) {
      updatePositions(pendingPositionsRef.current);
      pendingPositionsRef.current = [];
    }

    if (pendingEquityRef.current.length > 0 && equitySeriesRef.current) {
      updateEquityCurve(pendingEquityRef.current);
      pendingEquityRef.current = [];
    }
  };

  const updateSignals = useCallback((newSignals: SignalMarker[]) => {
    if (!candleSeriesRef.current) return;
    const markers: SeriesMarkerItem[] = newSignals
      .filter((s) => s.signal !== 'NONE')
      .map((s) => ({
        time: s.time,
        position: s.signal === 'BUY' ? 'belowBar' : 'aboveBar',
        color: s.signal === 'BUY' ? '#3fb950' : '#f85149',
        shape: 'circle' as const,
        text: `${s.signal} ${(s.confidence * 100).toFixed(0)}%`,
      }));
    signalMarkersRef.current = markers;
    candleSeriesRef.current.setMarkers(markers);
  }, []);

  const updatePositions = useCallback((newPositions: PositionItem[]) => {
    if (!chartRef.current) return;
    positionLinesRef.current.forEach((lines) => {
      if (lines.entry) chartRef.current!.removeSeries(lines.entry);
      if (lines.sl) chartRef.current!.removeSeries(lines.sl);
      if (lines.tp) chartRef.current!.removeSeries(lines.tp);
    });
    positionLinesRef.current.clear();

    newPositions.forEach((pos) => {
      const color = pos.side === 'BUY' ? '#3fb950' : '#f85149';
      const entryLine = chartRef.current!.addLineSeries({
        color,
        lineWidth: 1,
        lineStyle: 2,
        priceFormat: { type: 'price', precision: spec.digits, minMove: spec.point },
        crosshairMarkerVisible: false,
        priceLineVisible: false,
        lastValueVisible: false,
      });
      entryLine.setData([{ time: Math.floor(Date.now() / 1000), value: pos.open_price }]);

      let slLine: any = null;
      if (pos.sl > 0) {
        slLine = chartRef.current!.addLineSeries({
          color: '#f85149',
          lineWidth: 1,
          lineStyle: 3,
          priceFormat: { type: 'price', precision: spec.digits, minMove: spec.point },
          crosshairMarkerVisible: false,
          priceLineVisible: false,
          lastValueVisible: false,
        });
        slLine.setData([{ time: Math.floor(Date.now() / 1000), value: pos.sl }]);
      }

      let tpLine: any = null;
      if (pos.tp > 0) {
        tpLine = chartRef.current!.addLineSeries({
          color: '#3fb950',
          lineWidth: 1,
          lineStyle: 3,
          priceFormat: { type: 'price', precision: spec.digits, minMove: spec.point },
          crosshairMarkerVisible: false,
          priceLineVisible: false,
          lastValueVisible: false,
        });
        tpLine.setData([{ time: Math.floor(Date.now() / 1000), value: pos.tp }]);
      }

      positionLinesRef.current.set(pos.ticket, { sl: slLine, tp: tpLine, entry: entryLine });
    });
  }, [spec.digits, spec.point]);

  const updateEquityCurve = useCallback((curve: number[]) => {
    if (!equitySeriesRef.current || curve.length === 0) return;
    const now = Math.floor(Date.now() / 1000);
    const data: LineDataItem[] = curve.map((value, i) => ({
      time: now - (curve.length - i) * 60,
      value,
    }));
    equitySeriesRef.current.setData(data);
  }, []);

  useEffect(() => {
    pendingCandlesRef.current = symbolCandles;
    pendingSignalsRef.current = symbolSignals;
    pendingPositionsRef.current = symbolPositions;
    pendingEquityRef.current = equityCurve;
  }, [symbolCandles, symbolSignals, symbolPositions, equityCurve]);

  useEffect(() => {
    if (!candleSeriesRef.current || !equitySeriesRef.current) return;
    const isEquity = chartType === 'equity';
    candleSeriesRef.current.applyOptions({ visible: !isEquity });
    equitySeriesRef.current.applyOptions({ visible: isEquity });
    if (chartRef.current && containerRef.current) {
      chartRef.current.resize(containerRef.current.clientWidth, containerRef.current.clientHeight);
    }
  }, [chartType]);

  const handleSymbolChange = (symbol: Symbol) => {
    setSelectedSymbol(symbol);
  };

  const handleTimeframeChange = (tf: Timeframe) => {
    setSelectedTimeframe(tf);
  };

  const handleChartTypeChange = (type: 'candles' | 'equity') => {
    setChartType(type);
  };

  const currentPrice = symbolCandles.length > 0 ? symbolCandles[symbolCandles.length - 1].close : 0;
  const priceChange = symbolCandles.length > 1
    ? ((currentPrice - symbolCandles[symbolCandles.length - 2].close) / symbolCandles[symbolCandles.length - 2].close) * 100
    : 0;

  return (
    <div className="flex flex-col h-full bg-bg border-r border-line">
      <div className="flex items-center justify-between px-4 py-2 border-b border-line bg-card/50">
        <div className="flex items-center gap-2">
          <select
            value={selectedSymbol}
            onChange={(e) => handleSymbolChange(e.target.value as Symbol)}
            className="px-2 py-1 bg-bg border border-line rounded text-sm font-mono focus:outline-none focus:border-acc"
          >
            {SYMBOLS.map((s) => (
              <option key={s} value={s}>{s}</option>
            ))}
          </select>

          <select
            value={selectedTimeframe}
            onChange={(e) => handleTimeframeChange(e.target.value as Timeframe)}
            className="px-2 py-1 bg-bg border border-line rounded text-sm font-mono focus:outline-none focus:border-acc"
          >
            {TIMEFRAMES.map((tf) => (
              <option key={tf} value={tf}>{tf}</option>
            ))}
          </select>

          <div className="flex items-center gap-1 ml-2">
            <button
              onClick={() => handleChartTypeChange('candles')}
              className={`px-2 py-1 rounded text-xs transition-colors ${chartType === 'candles' ? 'bg-acc/20 text-acc' : 'text-mut hover:text-txt'}`}
            >
              <CandlestickChart className="w-4 h-4" />
            </button>
            <button
              onClick={() => handleChartTypeChange('equity')}
              className={`px-2 py-1 rounded text-xs transition-colors ${chartType === 'equity' ? 'bg-acc/20 text-acc' : 'text-mut hover:text-txt'}`}
            >
              <LineChart className="w-4 h-4" />
            </button>
          </div>
        </div>

        <div className="flex items-center gap-4">
          <div className="flex items-center gap-1">
            <span className="text-xs text-mut">Spread:</span>
            <span className="font-mono text-sm text-acc">{symbolCandles.length > 0 ? (symbolCandles[symbolCandles.length - 1].high - symbolCandles[symbolCandles.length - 1].low).toFixed(spec.digits) : '—'}</span>
          </div>
          <div className={`flex items-center gap-1 font-mono text-sm ${priceChange >= 0 ? 'text-ok' : 'text-bad'}`}>
            {currentPrice.toFixed(spec.digits)}
            <span className="text-xs">({priceChange >= 0 ? '+' : ''}{priceChange.toFixed(2)}%)</span>
          </div>
          <button
            onClick={() => setIsFullscreen(!isFullscreen)}
            className="p-1 rounded hover:bg-line transition-colors text-mut hover:text-txt"
          >
            {isFullscreen ? <Minimize2 className="w-4 h-4" /> : <Maximize2 className="w-4 h-4" />}
          </button>
        </div>
      </div>

      <div
        ref={containerRef}
        className={`flex-1 relative ${isFullscreen ? 'fixed inset-0 z-50 bg-bg' : ''}`}
        style={{ width: '100%', height: isFullscreen ? '100vh' : '100%' }}
      />
    </div>
  );
}