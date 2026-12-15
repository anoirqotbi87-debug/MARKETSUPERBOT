import { useState, useEffect } from 'react';
import { useTelemetryStore } from '@/store/useTelemetryStore';
import { api } from '@/services/api';
import { Save, AlertCircle, Shield, Brain, Zap, Lock, FolderOpen, Plus, Trash2, RotateCcw, Monitor, Layers, FileText, X } from 'lucide-react';
import type { BotConfigPayload } from '@/types/telemetry';

interface ConfigField {
  key: keyof BotConfigPayload | 'display_mode';
  label: string;
  type: 'select' | 'number' | 'checkbox' | 'text';
  options?: readonly string[];
  step?: number;
  min?: number;
  max?: number;
  placeholder?: string;
}

interface Preset {
  name: string;
  config: BotConfigPayload;
}

const DEFAULT_CONFIG: BotConfigPayload = {
  symbol: 'EURUSD',
  symbol_suffix: 'c',
  timeframe: 'M5',
  risk_per_trade_pct: 0.5,
  max_daily_loss_pct: 2.0,
  max_drawdown_pct: 5.0,
  max_open_positions: 3,
  max_positions_per_symbol: 1,
  max_total_lots: 0.1,
  max_margin_usage_pct: 30.0,
  max_spread_points: 300,
  max_spread_points_metals: null,
  max_spread_points_crypto: null,
  real_cent_max_lot: 0.01,
  allow_min_lot_override: false,
  stop_loss_points: 150,
  take_profit_points: 300,
  sl_tp_profile: 'AUTO',
  metals_stop_loss_points: null,
  metals_take_profit_points: null,
  crypto_stop_loss_points: null,
  crypto_take_profit_points: null,
  calibration: null,
  ml_confidence_threshold: 0.62,
  ml_model_path: 'runtime/model.pkl',
  allow_live_trading: false,
  allow_real_cent_trading: false,
  dry_run: true,
};

const PRESETS: Preset[] = [
  {
    name: 'Conservative Cent',
    config: {
      ...DEFAULT_CONFIG,
      risk_per_trade_pct: 0.3,
      max_daily_loss_pct: 1.5,
      max_drawdown_pct: 3.0,
      max_open_positions: 2,
      max_spread_points: 200,
      real_cent_max_lot: 0.01,
      ml_confidence_threshold: 0.7,
    },
  },
  {
    name: 'Balanced Cent',
    config: {
      ...DEFAULT_CONFIG,
      risk_per_trade_pct: 0.5,
      max_daily_loss_pct: 2.0,
      max_drawdown_pct: 5.0,
      max_open_positions: 3,
      max_spread_points: 300,
      real_cent_max_lot: 0.02,
      ml_confidence_threshold: 0.62,
    },
  },
  {
    name: 'Aggressive Cent',
    config: {
      ...DEFAULT_CONFIG,
      risk_per_trade_pct: 0.8,
      max_daily_loss_pct: 3.0,
      max_drawdown_pct: 8.0,
      max_open_positions: 5,
      max_spread_points: 500,
      real_cent_max_lot: 0.05,
      ml_confidence_threshold: 0.62,
    },
  },
  {
    name: 'Demo Standard',
    config: {
      ...DEFAULT_CONFIG,
      symbol_suffix: '',
      risk_per_trade_pct: 1.0,
      max_daily_loss_pct: 3.0,
      max_drawdown_pct: 10.0,
      max_open_positions: 5,
      max_spread_points: 300,
      real_cent_max_lot: 0.1,
      ml_confidence_threshold: 0.6,
    },
  },
];

const DISPLAY_MODES = [
  { value: 'CENT_AND_STD', label: 'Cent + Standard (Dual)', icon: Layers },
  { value: 'CENT_ONLY', label: 'Cent Only', icon: Monitor },
  { value: 'STD_ONLY', label: 'Standard Only', icon: FileText },
] as const;

export function ConfigPanel() {
  const config = useTelemetryStore((s) => s.config);
  const health = useTelemetryStore((s) => s.health);
  const setConfig = useTelemetryStore((s) => s.setConfig);

  const [localConfig, setLocalConfig] = useState<BotConfigPayload>(config || DEFAULT_CONFIG);
  const [displayMode, setDisplayMode] = useState<'CENT_AND_STD' | 'CENT_ONLY' | 'STD_ONLY'>('CENT_AND_STD');
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [presets, setPresets] = useState<Preset[]>(PRESETS);
  const [newPresetName, setNewPresetName] = useState('');
  const [showPresetModal, setShowPresetModal] = useState(false);
  const [dirty, setDirty] = useState(false);

  useEffect(() => {
    if (config && !dirty) {
      setLocalConfig((prev) => (JSON.stringify(prev) === JSON.stringify(config) ? prev : { ...DEFAULT_CONFIG, ...config }));
    }
  }, [config, dirty]);

  useEffect(() => {
    const savedPresets = localStorage.getItem('marketsuperbot_presets');
    if (savedPresets) {
      try {
        setPresets(JSON.parse(savedPresets));
      } catch {
        setPresets(PRESETS);
      }
    }
    const savedDisplayMode = localStorage.getItem('marketsuperbot_display_mode');
    if (savedDisplayMode) {
      setDisplayMode(savedDisplayMode as any);
    }
  }, []);

  const savePresetsToStorage = (updatedPresets: Preset[]) => {
    setPresets(updatedPresets);
    localStorage.setItem('marketsuperbot_presets', JSON.stringify(updatedPresets));
  };

  const handleChange = (key: keyof BotConfigPayload | 'display_mode', value: string | number | boolean | null) => {
    if (key === 'display_mode') {
      setDisplayMode(value as any);
      localStorage.setItem('marketsuperbot_display_mode', value as string);
    } else {
      setLocalConfig((prev) => ({ ...prev, [key]: value as any }));
      setDirty(true);
    }
    setSaved(false);
    setError(null);
  };

  const handleSave = async () => {
    setSaving(true);
    setError(null);
    try {
      await api.setConfig(localConfig);
      setConfig(localConfig);
      setDirty(false);
      setSaved(true);
      setTimeout(() => setSaved(false), 3000);
    } catch (e: any) {
      setError(e.message);
    } finally {
      setSaving(false);
    }
  };

  const handleLoadPreset = (preset: Preset) => {
    setLocalConfig({ ...DEFAULT_CONFIG, ...preset.config });
    setDirty(true);
    setSaved(false);
    setError(null);
  };

  const handleSavePreset = () => {
    if (!newPresetName.trim()) return;
    const newPreset: Preset = {
      name: newPresetName.trim(),
      config: { ...localConfig },
    };
    savePresetsToStorage([...presets.filter(p => p.name !== newPresetName.trim()), newPreset]);
    setNewPresetName('');
    setShowPresetModal(false);
  };

  const handleDeletePreset = (name: string) => {
    savePresetsToStorage(presets.filter(p => p.name !== name));
  };

  const handleResetDefaults = () => {
    setLocalConfig(DEFAULT_CONFIG);
    setDirty(true);
    setSaved(false);
    setError(null);
  };

  const isLiveLocked = !(config?.allow_live_trading ?? false) || !(config?.allow_real_cent_trading ?? false);

  const sections: { title: string; icon: any; fields: ConfigField[] }[] = [
    {
      title: 'Trading Symbol',
      icon: Zap,
      fields: [
        { key: 'symbol', label: 'Base Symbol', type: 'select', options: ['EURUSD', 'XAUUSD', 'BTCUSD', 'GBPUSD', 'USDJPY', 'US30', 'AUDUSD', 'USDCAD'] },
        { key: 'symbol_suffix', label: 'Symbol Suffix', type: 'text', placeholder: 'c' },
        { key: 'timeframe', label: 'Timeframe', type: 'select', options: ['M1', 'M5', 'M15', 'H1', 'H4', 'D1'] },
        { key: 'display_mode', label: 'Display Mode', type: 'select', options: DISPLAY_MODES.map(d => d.value) },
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
        { key: 'max_positions_per_symbol', label: 'Max Positions per Symbol', type: 'number', step: 1, min: 1, max: 5 },
        { key: 'max_total_lots', label: 'Max Total Lots', type: 'number', step: 0.01, min: 0.01, max: 10 },
        { key: 'max_margin_usage_pct', label: 'Max Margin Usage (%)', type: 'number', step: 1, min: 10, max: 90 },
        { key: 'max_spread_points', label: 'Max Spread (points)', type: 'number', step: 10, min: 10, max: 1000 },
        { key: 'max_spread_points_metals', label: 'Max Spread Métaux (points, vide = global)', type: 'number', step: 10, min: 0, max: 100000, placeholder: `global (${localConfig.max_spread_points || 300})` },
        { key: 'max_spread_points_crypto', label: 'Max Spread Crypto (points, vide = global)', type: 'number', step: 10, min: 0, max: 100000, placeholder: `global (${localConfig.max_spread_points || 300})` },
        { key: 'real_cent_max_lot', label: 'Real Cent Max Lot', type: 'number', step: 0.01, min: 0.01, max: 1.0 },
        { key: 'allow_min_lot_override', label: 'Allow Min Lot Override', type: 'checkbox' },
      ],
    },
    {
      title: 'Strategy & ML',
      icon: Brain,
      fields: [
        { key: 'stop_loss_points', label: 'Stop Loss (points, réf. Forex)', type: 'number', step: 10, min: 10, max: 5000 },
        { key: 'take_profit_points', label: 'Take Profit (points, réf. Forex)', type: 'number', step: 10, min: 10, max: 10000 },
        { key: 'metals_stop_loss_points', label: 'Métaux SL (points, vide = auto)', type: 'number', step: 10, min: 1, max: 100000, placeholder: `auto (${Math.round((localConfig.stop_loss_points || 150) * 500 / 150)})` },
        { key: 'metals_take_profit_points', label: 'Métaux TP (points, vide = auto)', type: 'number', step: 10, min: 1, max: 100000, placeholder: `auto (${Math.round((localConfig.take_profit_points || 300) * 1000 / 300)})` },
        { key: 'crypto_stop_loss_points', label: 'Crypto SL (points, vide = auto)', type: 'number', step: 100, min: 1, max: 1000000, placeholder: `auto (${Math.round((localConfig.stop_loss_points || 150) * 100)})` },
        { key: 'crypto_take_profit_points', label: 'Crypto TP (points, vide = auto)', type: 'number', step: 100, min: 1, max: 1000000, placeholder: `auto (${Math.round((localConfig.take_profit_points || 300) * 100)})` },
        { key: 'ml_confidence_threshold', label: 'ML Confidence Threshold', type: 'number', step: 0.01, min: 0.5, max: 0.95 },
        { key: 'ml_model_path', label: 'ML Model Path', type: 'text', placeholder: 'runtime/model.pkl' },
      ],
    },
    {
      title: 'Execution & Safety',
      icon: Lock,
      fields: [
        { key: 'allow_live_trading', label: 'Allow Live Trading', type: 'checkbox' },
        { key: 'allow_real_cent_trading', label: 'Allow Real Cent Trading', type: 'checkbox' },
        { key: 'dry_run', label: 'Dry Run Mode', type: 'checkbox' },
      ],
    },
  ];

  const renderField = (field: ConfigField) => {
    const value = field.key === 'display_mode' ? displayMode : localConfig[field.key as keyof BotConfigPayload];
    const disabled = isLiveLocked && (field.key === 'allow_live_trading' || field.key === 'allow_real_cent_trading' || field.key === 'dry_run');

    switch (field.type) {
      case 'select':
        return (
          <select
            value={value as string}
            onChange={(e) => handleChange(field.key, e.target.value)}
            disabled={disabled}
            className="w-full px-3 py-2 bg-bg border border-line rounded-lg text-sm focus:outline-none focus:border-acc disabled:opacity-50"
          >
            {field.options?.map((opt) => {
              const displayModeOpt = DISPLAY_MODES.find(d => d.value === opt);
              return (
                <option key={opt} value={opt}>
                  {displayModeOpt ? `${displayModeOpt.label}` : opt}
                </option>
              );
            })}
          </select>
        );
      case 'number':
        return (
          <input
            type="number"
            value={(value as number | null) ?? ''}
            onChange={(e) => {
              const raw = e.target.value;
              if (raw === '') {
                const isClassOverride = field.key.startsWith('metals_') || field.key.startsWith('crypto_');
                if (isClassOverride) {
                  handleChange(field.key, null);
                }
                return;
              }
              handleChange(field.key, parseFloat(raw) || 0);
            }}
            step={field.step}
            min={field.min}
            max={field.max}
            placeholder={field.placeholder}
            disabled={disabled}
            className="w-full px-3 py-2 bg-bg border border-line rounded-lg text-sm focus:outline-none focus:border-acc disabled:opacity-50"
          />
        );
      case 'checkbox':
        return (
          <label className="flex items-center gap-2 cursor-pointer">
            <input
              type="checkbox"
              checked={value as boolean}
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
            value={value as string}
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
      <div className="flex items-center justify-between flex-wrap gap-2">
        <h2 className="font-semibold text-lg">Configuration</h2>
        <div className="flex items-center gap-2 flex-wrap">
          {isLiveLocked && (
            <span className="flex items-center gap-1 text-xs text-warn px-2 py-1 rounded bg-warn/10 border border-warn/20">
              <Lock className="w-3 h-3" />
              Live Mode - Some settings locked
            </span>
          )}
          <button
            onClick={handleResetDefaults}
            className="px-3 py-1.5 rounded-lg bg-line/50 text-txt border border-line/30 hover:bg-line hover:text-txt text-sm font-medium transition-colors flex items-center gap-1"
            title="Reset to defaults"
          >
            <RotateCcw className="w-4 h-4" />
            Reset
          </button>
          <button
            onClick={() => setShowPresetModal(true)}
            className="px-3 py-1.5 rounded-lg bg-acc/10 text-acc border border-acc/30 hover:bg-acc/20 text-sm font-medium transition-colors flex items-center gap-1"
          >
            <Plus className="w-4 h-4" />
            Save Preset
          </button>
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

      {/* Display Mode Selector */}
      <div className="bg-card/50 border border-line rounded-xl p-4">
        <div className="flex items-center gap-2 text-sm font-medium text-mut mb-3">
          <Layers className="w-4 h-4" />
          Display Mode
        </div>
        <div className="flex gap-2 flex-wrap">
          {DISPLAY_MODES.map((mode) => (
            <button
              key={mode.value}
              onClick={() => handleChange('display_mode', mode.value)}
              className={`flex items-center gap-2 px-4 py-2 rounded-lg border transition-colors ${
                displayMode === mode.value
                  ? 'bg-acc/20 border-acc/50 text-acc'
                  : 'bg-bg border-line text-mut hover:border-acc/50 hover:text-txt'
              }`}
            >
              <mode.icon className="w-4 h-4" />
              <span className="text-sm">{mode.label}</span>
            </button>
          ))}
        </div>
      </div>

      {/* Presets */}
      <div className="bg-card/50 border border-line rounded-xl p-4">
        <div className="flex items-center gap-2 text-sm font-medium text-mut mb-3">
          <FolderOpen className="w-4 h-4" />
          Presets
        </div>
        <div className="flex flex-wrap gap-2">
          {presets.map((preset) => (
            <div key={preset.name} className="flex items-center gap-2 px-3 py-1.5 bg-bg border border-line rounded-lg">
              <button
                onClick={() => handleLoadPreset(preset)}
                className="text-sm font-medium text-txt hover:text-acc transition-colors"
              >
                {preset.name}
              </button>
              <button
                onClick={() => handleDeletePreset(preset.name)}
                className="p-1 text-mut hover:text-bad hover:bg-bad/10 rounded transition-colors"
                title="Delete preset"
              >
                <Trash2 className="w-3 h-3" />
              </button>
            </div>
          ))}
        </div>
      </div>

      {/* Config Sections */}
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

      {/* Agent Status */}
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
                health?.active_agents?.includes(agent)
                  ? 'bg-ok/10 border border-ok/20'
                  : 'bg-bad/10 border border-bad/20'
              }`}
            >
              <div className={`w-2 h-2 rounded-full ${health?.active_agents?.includes(agent) ? 'bg-ok' : 'bg-bad'}`} />
              <span className="text-sm font-medium">{agent}</span>
              <span className={`text-xs ${health?.active_agents?.includes(agent) ? 'text-ok' : 'text-bad'}`}>
                {health?.active_agents?.includes(agent) ? 'Active' : 'Inactive'}
              </span>
            </div>
          ))}
        </div>
      </div>

      {/* Save Preset Modal */}
      {showPresetModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70" onClick={() => setShowPresetModal(false)}>
          <div className="bg-card border border-line rounded-xl p-6 w-full max-w-md mx-4" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-center justify-between mb-4">
              <h2 className="text-lg font-semibold">Save Preset</h2>
              <button onClick={() => setShowPresetModal(false)} className="p-1 text-mut hover:text-txt">
                <X className="w-5 h-5" />
              </button>
            </div>
            <div className="space-y-4">
              <div>
                <label className="text-xs text-mut uppercase tracking-wider block mb-1">Preset Name</label>
                <input
                  type="text"
                  value={newPresetName}
                  onChange={(e) => setNewPresetName(e.target.value)}
                  placeholder="My Custom Preset"
                  className="w-full px-3 py-2 bg-bg border border-line rounded-lg text-sm focus:outline-none focus:border-acc"
                  autoFocus
                />
              </div>
              <div className="flex gap-3 justify-end">
                <button onClick={() => setShowPresetModal(false)} className="px-4 py-2 rounded-lg bg-line text-txt hover:bg-mut transition-colors">Cancel</button>
                <button onClick={handleSavePreset} disabled={!newPresetName.trim()} className="px-4 py-2 rounded-lg bg-acc/20 text-acc border border-acc/30 hover:bg-acc/30 disabled:opacity-50 transition-colors">Save Preset</button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}