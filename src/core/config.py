from functools import lru_cache

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from src.core.asset_class import AssetClass, calibrated_points, classify_symbol


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    mt5_login: int | None = None
    mt5_password: SecretStr | None = None
    mt5_server: str | None = None
    mt5_path: str = r"C:\Program Files\MetaTrader 5\terminal64.exe"
    mt5_timeout_ms: int = Field(default=60000, ge=1000, le=300000)
    exness_symbol_suffix: str = "c"
    symbols: str = "EURUSD,XAUUSD,BTCUSD,US30"
    timeframe: str = "M5"
    magic_number: int = 20261211
    allow_live_trading: bool = False
    allow_real_cent_trading: bool = False
    real_cent_max_lot: float = Field(default=0.01, gt=0, le=10.0)
    real_cent_max_trades: int = Field(default=3, ge=0, le=1000)
    dry_run: bool = True
    use_fake_broker: bool = False
    use_paper_broker: bool = False
    risk_per_trade_pct: float = Field(default=0.5, gt=0, le=10.0)
    risk_fixed_amount: float | None = Field(default=None, gt=0)
    max_daily_loss_pct: float = Field(default=2.0, gt=0, le=50.0)
    max_drawdown_pct: float = Field(default=5.0, gt=0, le=80.0)
    # Garde-fou a deux niveaux (desactive par defaut : comportement historique conserve).
    # Niveau 1 (bot, magic_number) : perte journaliere / drawdown / pertes consecutives
    # calcules uniquement sur les trades du bot, rearmement auto au rollover UTC.
    # Niveau 2 (compte, catastrophique) : niveau de marge et effondrement de l'equity
    # totale ; kill-switch permanent (pas de rearmement auto). 0 = seuil desactive.
    risk_bot_guard_enabled: bool = False
    risk_bot_max_daily_loss_pct: float = Field(default=10.0, gt=0, le=50.0)
    risk_bot_max_drawdown_pct: float = Field(default=20.0, gt=0, le=80.0)
    risk_bot_max_consecutive_losses: int = Field(default=4, ge=0, le=100)
    account_kill_margin_level_pct: float = Field(default=0.0, ge=0, le=10000)
    account_kill_equity_drop_pct: float = Field(default=0.0, ge=0, le=100)
    risk_state_path: str | None = "runtime/risk_anchors.json"
    max_open_positions: int = Field(default=3, ge=1, le=100)
    max_open_positions_auto: bool = False
    max_positions_per_symbol: int = Field(default=1, ge=1, le=20)
    max_total_lots: float = Field(default=0.10, gt=0, le=1000.0)
    max_margin_usage_pct: float = Field(default=30.0, gt=0, le=100.0)
    max_spread_points: int = Field(default=300, ge=0, le=100000)
    max_spread_points_metals: int | None = Field(default=None, ge=0, le=100000)
    max_spread_points_crypto: int | None = Field(default=None, ge=0, le=100000)
    max_strategy_lots: float = Field(default=0.10, gt=0, le=1000.0)
    allow_min_lot_override: bool = False
    # Politique lot minimum plafonnee : quand le budget de risque (% equity) est trop
    # petit pour le lot minimum du broker, accepter quand meme ce lot minimum tant que
    # sa perte STRESSEE (SL + spread + gap + commission) reste sous ce plafond en % de
    # l'equity. 0 = desactivee (comportement par defaut inchange). Sans effet quand
    # allow_min_lot_override est actif (regle historique : lot minimum dans le budget).
    risk_min_lot_max_pct: float = Field(default=0.0, ge=0.0, le=10.0)
    stop_loss_points: int = Field(default=150, ge=1)
    take_profit_points: float = Field(default=300, ge=1)
    sl_tp_profile: str = "AUTO"
    metals_stop_loss_points: float | None = Field(default=None, ge=1, le=1_000_000)
    metals_take_profit_points: float | None = Field(default=None, ge=1, le=1_000_000)
    crypto_stop_loss_points: float | None = Field(default=None, ge=1, le=1_000_000)
    crypto_take_profit_points: float | None = Field(default=None, ge=1, le=1_000_000)
    ml_threshold: float = Field(default=0.62, ge=0.0, le=1.0)
    ml_commission_bps: float | None = Field(default=None, ge=0)
    ml_slippage_points: float | None = Field(default=None, ge=0)
    ml_swap_per_lot: float | None = Field(default=None, ge=0)
    ml_model_path: str = "runtime/model.pkl"
    ml_model_sha256: str | None = None
    paper_ticks_csv: str | None = None
    signal_engine_mode: str = Field(default="OFF")
    signal_min_confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    signal_atr_sl_mult: float = Field(default=1.5, gt=0)
    signal_atr_tp_mult: float = Field(default=3.0, gt=0)
    signal_rsi_buy_max: float = Field(default=60.0, ge=0, le=100)
    signal_rsi_sell_min: float = Field(default=40.0, ge=0, le=100)
    signal_trend_ema_fast: int = Field(default=12, ge=1)
    signal_trend_ema_slow: int = Field(default=26, ge=1)
    signal_ml_overlay: bool = Field(default=False)
    signal_closed_bar_only: bool = True
    signal_min_rr: float = Field(default=1.0, gt=0, le=50.0)
    # Filtres de regime (desactives par defaut : comportement live inchange).
    signal_adx_min: float = Field(default=0.0, ge=0.0, le=100.0)
    signal_h1_trend_filter: bool = False
    signal_session_start_hour: int = Field(default=0, ge=0, le=23)
    signal_session_end_hour: int = Field(default=24, ge=0, le=24)
    # Filtre de cout relatif : n'accepter une entree que si le spread courant reste
    # sous ce pourcentage de l'ATR(14) de la bougie evaluee (ex. 15 = spread <= 15 %
    # de l'ATR). 0 = filtre desactive (comportement par defaut inchange).
    signal_max_spread_atr_pct: float = Field(default=0.0, ge=0.0, le=100.0)
    one_entry_per_symbol_per_bar: bool = True
    loss_cooldown_minutes: int = Field(default=15, ge=0, le=1440)
    reconcile_block_minutes: int = Field(default=15, ge=0, le=1440)
    api_host: str = "127.0.0.1"
    api_port: int = Field(default=8000, ge=1, le=65535)
    api_access_token: SecretStr | None = None
    log_level: str = "INFO"
    log_file: str = "logs/bot.log"
    log_retention_days: int = Field(default=14, ge=1, le=3650)

    @model_validator(mode="before")
    @classmethod
    def _empty_optional_numbers_to_none(cls, data):
        if isinstance(data, dict):
            optional_keys = (
                "mt5_login",
                "mt5_password",
                "mt5_server",
                "risk_fixed_amount",
                "metals_stop_loss_points",
                "metals_take_profit_points",
                "crypto_stop_loss_points",
                "crypto_take_profit_points",
                "max_spread_points_metals",
                "max_spread_points_crypto",
                "ml_model_sha256",
                "ml_commission_bps",
                "ml_slippage_points",
                "ml_swap_per_lot",
                "paper_ticks_csv",
            )
            updates = {k: None for k in optional_keys if data.get(k) == ""}
            if updates:
                data = {**data, **updates}
        return data

    @field_validator("timeframe")
    @classmethod
    def _tf_upper(cls, v: str) -> str:
        return v.strip().upper() or "M5"

    @field_validator("sl_tp_profile")
    @classmethod
    def _sl_tp_profile(cls, v: str) -> str:
        v = (v or "AUTO").strip().upper()
        if v not in {"AUTO", "FOREX", "METALS", "CRYPTO"}:
            raise ValueError("sl_tp_profile must be one of AUTO, FOREX, METALS, CRYPTO")
        return v

    @field_validator("signal_engine_mode")
    @classmethod
    def _signal_engine_mode(cls, v: str) -> str:
        v = (v or "OFF").strip().upper()
        if v not in {"OFF", "RULES", "ATR_HYBRID"}:
            raise ValueError("signal_engine_mode must be one of OFF, RULES, ATR_HYBRID")
        return v

    @model_validator(mode="after")
    def _validate_risk_thresholds_coherent(self):
        # Coherence des seuils RiskGuard : une perte journaliere >= au drawdown max
        # rendrait le seuil journalier inatteignable (le drawdown declencherait toujours
        # avant). Le journalier doit donc rester strictement inferieur au drawdown.
        if self.max_daily_loss_pct >= self.max_drawdown_pct:
            raise ValueError(
                "max_daily_loss_pct must be strictly lower than max_drawdown_pct "
                f"(got max_daily_loss_pct={self.max_daily_loss_pct}, max_drawdown_pct={self.max_drawdown_pct})"
            )
        if self.risk_bot_guard_enabled and self.risk_bot_max_daily_loss_pct >= self.risk_bot_max_drawdown_pct:
            raise ValueError(
                "risk_bot_max_daily_loss_pct must be strictly lower than risk_bot_max_drawdown_pct "
                f"(got risk_bot_max_daily_loss_pct={self.risk_bot_max_daily_loss_pct}, "
                f"risk_bot_max_drawdown_pct={self.risk_bot_max_drawdown_pct})"
            )
        # Une fenetre horaire vide (start == end) bloquerait toutes les entrees :
        # seules les bornes 0/24 signifient « pas de filtre ».
        if self.signal_session_start_hour == self.signal_session_end_hour and (
            self.signal_session_start_hour,
            self.signal_session_end_hour,
        ) != (0, 24):
            raise ValueError(
                "signal_session_start_hour must differ from signal_session_end_hour "
                "(use 0/24 to disable the session filter)"
            )
        return self

    @property
    def mt5_password_plain(self) -> str:
        return self.mt5_password.get_secret_value() if self.mt5_password else ""

    @property
    def symbol_list(self) -> list[str]:
        return [s.strip().upper() for s in self.symbols.split(",") if s.strip()]

    @property
    def active_symbol_count(self) -> int:
        """Nombre de symboles actifs distincts (sans doublons ni casse)."""
        return len(dict.fromkeys(self.symbol_list))

    @property
    def effective_max_open_positions(self) -> int:
        """Plafond total de positions ouvertes.

        Si `max_open_positions_auto` est actif : 3 x nombre de symboles actifs
        (max_positions_per_symbol x symboles distincts), borne a 100.
        Sinon : valeur fixe `max_open_positions`.
        """
        if self.max_open_positions_auto:
            return max(1, min(100, self.max_positions_per_symbol * max(1, self.active_symbol_count)))
        return int(self.max_open_positions)

    def points_for_symbol(self, symbol: str) -> tuple[float, float]:
        return calibrated_points(
            symbol,
            self.stop_loss_points,
            self.take_profit_points,
            metals_sl=self.metals_stop_loss_points,
            metals_tp=self.metals_take_profit_points,
            crypto_sl=self.crypto_stop_loss_points,
            crypto_tp=self.crypto_take_profit_points,
        )

    def max_spread_for_symbol(self, symbol: str) -> int:
        cls = classify_symbol(symbol)
        if cls is AssetClass.METALS and self.max_spread_points_metals is not None:
            return int(self.max_spread_points_metals)
        if cls is AssetClass.CRYPTO and self.max_spread_points_crypto is not None:
            return int(self.max_spread_points_crypto)
        return int(self.max_spread_points)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
