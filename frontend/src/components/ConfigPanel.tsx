import { useTelemetryStore } from '@/store/useTelemetryStore';
import { api } from '@/services/api';
import { Save, CheckCircle, AlertCircle, Shield, Brain, Zap, Lock, Unlock } from 'lucide-react';
import type { BotConfigPayload } from '@/types/telemetry';
import { useState } from 'react';

export function ConfigPanel() {
  const { config, health, setConfig } = useTelemetryStore(
    (s) => ({ config: s.config, health: s.health, setConfig: s.setConfig }),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    []
  );

  const [localConfig, setLocalConfig] = useState<BotConfigPayload>(config || {
    symbol: 'EURUSDc',
    symbol_suffix: 'c',
    timeframe: 'M5',
    risk_per_trade_pct: 0.5,
    max_daily_loss_pct: 2.0,
    max_drawdown_pct: 5.0,
    max_open_positions: 3,
    max_spread_points: 300,
    real_cent_max_lot: 0.01,
    ml_confidence_threshold: 0.62,
    allow_live_trading: false,
    allow_real_cent_trading: false,
  });
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleChange = (key: keyof BotConfigPayload, value: any) => {
    setLocalConfig((prev) => ({ ...prev, [key]: value }));
    setSaved(false);
    setError(null);
  };

  const handleSave = async () => {
    setSaving(true);
    setError(null);
    try {
      await api.setConfig(localConfig);
      setConfig(localConfig);
      setSaved(true);
      setTimeout(() => setSaved(false), 3000);
    } catch (e: any) {
      setError(e.message);
    } finally {
      setSaving(false);
    }
  };

  const isLiveLocked = health?.execution_mode === 'LIVE_MT5';

  const sections = [
    {
      title: 'Trading Symbol',
      icon: Zap,
      fields: [
        { key: 'symbol', label: 'Base Symbol', type: 'select', options: ['EURUSD', 'XAUUSD', 'BTCUSD', 'GBPUSD', 'USDJPY'] as const },
        { key: 'symbol_suffix', label: 'Symbol Suffix', type: 'text', placeholder: 'c' },
        { key: 'timeframe', label: 'Timeframe', type: 'select', options: ['M1', 'M5', 'M15', 'H1', 'H4', 'D1'] as const },
      ],
    },
    {
      title: 'Risk Management',
      icon: Shield,
      fields: [
        { key: 'risk_per_trade_pct', label: 'Risk per Trade (%)', type: 'number', step: 0.1, min: 0.1, max: 5 },
        { key: 'max_daily_loss_pct', label: 'Max Daily Loss (%)', type: 'number', step: 0.1, min: 0.5, max: 10 },
        { key: 'max_drawdown_pct', label: 'Max Drawdown (%)', type: 'number', step: 0.1, min: 1, max: 20 },
        { key: 'max_open_positions', label: 'Max Open Positions', type: 'number', step: 1, min: 1, max: 20 },
        { key: 'max_spread_points', label: 'Max Spread (points)', type: 'number', step: 10, min: 10, max: 1000 },
        { key: 'real_cent_max_lot', label: 'Real Cent Max Lot', type: 'number', step: 0.01, min: 0.01, max: 1.0 },
      ],
    },
    {
      title: 'ML & Execution',
      icon: Brain,
      fields: [
        { key: 'ml_confidence_threshold', label: 'ML Confidence Threshold', type: 'number', step: 0.01, min: 0.5, max: 0.95 },
        { key: 'allow_live_trading', label: 'Allow Live Trading', type: 'checkbox' },
        { key: 'allow_real_cent_trading', label: 'Allow Real Cent Trading', type: 'checkbox' },
      ],
    },
  ];

  const renderField = (field: any) => {
    const value = localConfig[field.key];
    const disabled = isLiveLocked && (field.key === 'allow_live_trading' || field.key === 'allow_real_cent_trading');

    switch (field.type) {
      case 'select':
        return (
          <select
            value={value}
            onChange={(e) => handleChange(field.key, e.target.value)}
            disabled={disabled}
            className="w-full px-3 py-2 bg-bg border border-line rounded-lg text-sm focus:outline-none focus:border-acc disabled:opacity-50"
          >
            {field.options.map((opt: string) => (
              <option key={opt} value={opt}>{opt}</option>
            ))}
          </select>
        );
      case 'number':
        return (
          <input
            type="number"
            value={value}
            onChange={(e) => handleChange(field.key, parseFloat(e.target.value) || 0)}
            step={field.step}
            min={field.min}
            max={field.max}
            disabled={disabled}
            className="w-full px-3 py-2 bg-bg border border-line rounded-lg text-sm focus:outline-none focus:border-acc disabled:opacity-50"
          />
        );
      case 'checkbox':
        return (
          <label className="flex items-center gap-2 cursor-pointer">
            <input
              type="checkbox"
              checked={value}
              onChange={(e) => handleChange(field.key, e.target.checked)}
              disabled={disabled}
              className="w-4 h-4 rounded border-line bg-bg text-acc focus:ring-acc"
            />
            <span className="text-sm">{field.label}</span>
          </label>
        );
      default:
        return (
          <input
            type="text"
            value={value}
            onChange={(e) => handleChange(field.key, e.target.value)}
            placeholder={field.placeholder}
            disabled={disabled}
            className="w-full px-3 py-2 bg-bg border border-line rounded-lg text-sm focus:outline-none focus:border-acc disabled:opacity-50"
          />
        );
    }
  };

  return (
    <div className="flex flex-col h-full overflow-auto p-4 space-y-6">
      <div className="flex items-center justify-between">
        <h2 className="font-semibold text-lg">Configuration</h2>
        <div className="flex items-center gap-2">
          {isLiveLocked && (
            <span className="flex items-center gap-1 text-xs text-warn px-2 py-1 rounded bg-warn/10 border border-warn/20">
              <Lock className="w-3 h-3" />
              Live Mode - Some settings locked
            </span>
          )}
          <button
            onClick={handleSave}
            disabled={saving}
            className="px-4 py-2 rounded-lg bg-acc/20 text-acc border border-acc/30 hover:bg-acc/30 disabled:opacity-50 text-sm font-medium transition-colors flex items-center gap-2"
          >
            <Save className="w-4 h-4" />
            {saving ? 'Saving...' : saved ? 'Saved!' : 'Save Config'}
          </button>
        </div>
      </div>

      {error && (
        <div className="flex items-center gap-2 p-3 rounded-lg bg-bad/10 border border-bad/20 text-bad text-sm">
          <AlertCircle className="w-4 h-4 flex-shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {sections.map((section, i) => (
        <div key={i} className="bg-card/50 border border-line rounded-xl p-4 space-y-4">
          <div className="flex items-center gap-2 text-sm font-medium text-mut">
            <section.icon className="w-4 h-4" />
            {section.title}
          </div>
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
            {section.fields.map((field) => (
              <div key={field.key} className="space-y-1">
                <label className="text-xs text-mut uppercase tracking-wider">{field.label}</label>
                {renderField(field)}
              </div>
            ))}
          </div>
        </div>
      ))}

      <div className="bg-card/50 border border-line rounded-xl p-4">
        <div className="flex items-center gap-2 text-sm font-medium text-mut mb-3">
          <Shield className="w-4 h-4" />
          Agent Status
        </div>
        <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
          {['HealthWatchdog', 'RiskGuard', 'LogRetention', 'DocSync'].map((agent) => (
            <div
              key={agent}
              className={`flex items-center gap-2 p-3 rounded-lg ${
                health?.active_agents.includes(agent)
                  ? 'bg-ok/10 border border-ok/20'
                  : 'bg-bad/10 border border-bad/20'
              }`}
            >
              <div className={`w-2 h-2 rounded-full ${health?.active_agents.includes(agent) ? 'bg-ok' : 'bg-bad'}`} />
              <span className="text-sm font-medium">{agent}</span>
              <span className={`text-xs ${health?.active_agents.includes(agent) ? 'text-ok' : 'text-bad'}`}>
                {health?.active_agents.includes(agent) ? 'Active' : 'Inactive'}
              </span>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}