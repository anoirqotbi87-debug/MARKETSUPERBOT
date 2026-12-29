import type { AccountSnapshot, BotConfigPayload } from '@/types/telemetry';

export type TriggerOrder = 'daily' | 'max' | 'simultaneous' | null;

export interface RiskBases {
  equity: number | null;
  dayStartEquity: number | null;
  peakEquity: number | null;
  dailyPnlRaw: number | null;
  dailyDd: number | null;
  maxDd: number | null;
  dailyThreshold: number | null;
  maxThreshold: number | null;
  dailyTriggerEquity: number | null;
  maxTriggerEquity: number | null;
  dailyCushionPct: number | null;
  maxCushionPct: number | null;
  dailyEquityCushion: number | null;
  maxEquityCushion: number | null;
  aboveDayStart: boolean;
  triggerOrder: TriggerOrder;
}

function finiteOrNull(value: number | null | undefined): number | null {
  return typeof value === 'number' && Number.isFinite(value) ? value : null;
}

/**
 * Construit les bases du RiskManager à partir du snapshot compte :
 *  - utilise les ancrages explicites `day_start_equity_raw` / `peak_equity_raw` fournis par l'API ;
 *  - sinon reconstruit : day_start = equity - daily_pnl_raw, peak = equity / (1 - max_drawdown_pct / 100)
 *    quand max_drawdown_pct > 0 (sinon peak = equity).
 * Permet d'expliquer pourquoi Daily DD reste à 0 tant que l'équité est au-dessus du départ.
 */
export function computeRiskBases(
  account: AccountSnapshot | null,
  config: BotConfigPayload | null
): RiskBases {
  const equity = finiteOrNull(account?.equity_raw);
  const dailyPnlRaw = finiteOrNull(account?.daily_pnl_raw);
  const dailyDd = finiteOrNull(account?.daily_drawdown_pct);
  const maxDd = finiteOrNull(account?.max_drawdown_pct);
  const dailyThreshold = finiteOrNull(config?.max_daily_loss_pct);
  const maxThreshold = finiteOrNull(config?.max_drawdown_pct);
  const explicitDayStart = finiteOrNull(account?.day_start_equity_raw);
  const explicitPeak = finiteOrNull(account?.peak_equity_raw);

  let dayStartEquity: number | null = explicitDayStart !== null && explicitDayStart > 0 ? explicitDayStart : null;
  if (dayStartEquity === null && equity !== null && dailyPnlRaw !== null) {
    const derived = equity - dailyPnlRaw;
    if (derived > 0) dayStartEquity = derived;
  }

  let peakEquity: number | null = explicitPeak !== null && explicitPeak > 0 ? explicitPeak : null;
  if (peakEquity === null && equity !== null) {
    if (maxDd !== null && maxDd > 0 && maxDd < 100) {
      peakEquity = equity / (1 - maxDd / 100);
    } else {
      peakEquity = equity;
    }
  }

  const dailyTriggerEquity =
    dayStartEquity !== null && dailyThreshold !== null && dailyThreshold > 0
      ? dayStartEquity * (1 - dailyThreshold / 100)
      : null;
  const maxTriggerEquity =
    peakEquity !== null && maxThreshold !== null && maxThreshold > 0
      ? peakEquity * (1 - maxThreshold / 100)
      : null;

  const dailyCushionPct =
    dailyDd !== null && dailyThreshold !== null ? dailyThreshold - dailyDd : null;
  const maxCushionPct = maxDd !== null && maxThreshold !== null ? maxThreshold - maxDd : null;

  const dailyEquityCushion =
    equity !== null && dailyTriggerEquity !== null ? equity - dailyTriggerEquity : null;
  const maxEquityCushion =
    equity !== null && maxTriggerEquity !== null ? equity - maxTriggerEquity : null;

  const aboveDayStart = equity !== null && dayStartEquity !== null && equity >= dayStartEquity;

  let triggerOrder: TriggerOrder = null;
  if (dailyTriggerEquity !== null && maxTriggerEquity !== null) {
    const diff = maxTriggerEquity - dailyTriggerEquity;
    if (Math.abs(diff) < 0.005) triggerOrder = 'simultaneous';
    else triggerOrder = diff > 0 ? 'max' : 'daily';
  }

  return {
    equity,
    dayStartEquity,
    peakEquity,
    dailyPnlRaw,
    dailyDd,
    maxDd,
    dailyThreshold,
    maxThreshold,
    dailyTriggerEquity,
    maxTriggerEquity,
    dailyCushionPct,
    maxCushionPct,
    dailyEquityCushion,
    maxEquityCushion,
    aboveDayStart,
    triggerOrder,
  };
}
