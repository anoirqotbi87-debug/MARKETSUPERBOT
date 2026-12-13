import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pandas as pd
from src.brokers.mt5_exness.bridge import ExnessMT5Bridge
from src.core.config import get_settings
from src.ml.model import MLModel

async def train_model():
    s = get_settings()
    print(f"Settings: symbols={s.symbol_list}, timeframe={s.timeframe}")
    
    bridge = ExnessMT5Bridge(s, dry_run=False)
    await bridge.connect()
    print("MT5 connected")
    
    # Get account info
    acct = await bridge.account()
    print(f"Account: {acct.login} {acct.server} {acct.currency} {acct.trade_mode} balance={acct.balance}")
    
    # Create runtime directory
    Path("runtime").mkdir(exist_ok=True)
    
    all_dfs = []
    
    for sym in s.symbol_list:
        print(f"\n--- Fetching rates for {sym} ---")
        try:
            resolved = await bridge.resolve_symbol(sym)
            print(f"Resolved: {resolved}")
            
            # Get 2000 bars for training
            df = await bridge.rates(sym, count=2000)
            print(f"Got {len(df)} bars")
            
            if len(df) < 200:
                print(f"Insufficient data for {sym}")
                continue
            
            # Add symbol column
            df['symbol'] = sym
            all_dfs.append(df)
            print(f"Columns: {df.columns.tolist()}")
            
        except Exception as e:
            print(f"Error for {sym}: {e}")
            import traceback
            traceback.print_exc()
    
    if not all_dfs:
        print("No data collected")
        return
    
    # Combine all symbols
    combined = pd.concat(all_dfs, ignore_index=True)
    print(f"\nCombined data: {combined.shape}")
    print(f"Columns: {combined.columns.tolist()}")
    
    # Train model - pass raw OHLCV data
    print("\n--- Training ML Model ---")
    model = MLModel(threshold=s.ml_threshold)
    metrics = model.train_walk_forward(combined)
    print(f"Metrics: {metrics}")
    
    # Save model
    model.save(s.ml_model_path)
    print(f"Model saved to {s.ml_model_path}")
    
    # Test prediction
    for sym in s.symbol_list[:2]:
        df = await bridge.rates(sym, count=300)
        if len(df) > 50:
            proba = model.predict_proba_latest(df)
            print(f"Latest proba for {sym}: {proba}")
    
    await bridge.shutdown()
    print("\nTraining complete!")

asyncio.run(train_model())