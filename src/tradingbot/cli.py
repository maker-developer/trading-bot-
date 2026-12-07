"""Línea de comandos.

Ejemplos:
  python -m tradingbot.cli --synthetic --strategy sma_cross
  python -m tradingbot.cli --download BTC/USD --timeframe 1h --since 2023-01-01
  python -m tradingbot.cli --csv data/BTC_USD_1h.csv --strategy all
"""

from __future__ import annotations

import argparse
from pathlib import Path

from . import data
from .backtest import CostModel, run_backtest
from .metrics import format_summary, summary
from .risk import RiskLimits
from .strategy import STRATEGIES


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Backtester simple de un solo activo (spot, sin apalancamiento)")
    src = p.add_mutually_exclusive_group(required=True)
    src.add_argument("--csv", help="CSV con timestamp,open,high,low,close,volume")
    src.add_argument("--synthetic", action="store_true", help="Usar datos sintéticos")
    src.add_argument("--download", metavar="SYMBOL", help="Descargar con ccxt, p. ej. BTC/USD")
    p.add_argument("--exchange", default="coinbase", help="coinbase, kraken o binanceus (EE. UU.)")
    p.add_argument("--timeframe", default="1h")
    p.add_argument("--since", default="2023-01-01")
    p.add_argument("--strategy", default="all", choices=["all", *STRATEGIES])
    p.add_argument("--capital", type=float, default=10_000)
    p.add_argument("--fee", type=float, default=0.001, help="Comisión por lado (0.001 = 0.1 %%)")
    p.add_argument("--slippage", type=float, default=0.0005)
    p.add_argument("--max-position", type=float, default=0.5)
    p.add_argument("--max-daily-loss", type=float, default=0.03)
    p.add_argument("--stop-loss", type=float, default=0.05, help="0 desactiva el stop")
    p.add_argument("--trades-out", help="Guardar operaciones en CSV (solo con una estrategia)")
    return p


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)

    if args.csv:
        df = data.load_csv(args.csv)
    elif args.synthetic:
        df = data.synthetic()
    else:
        df = data.fetch_ccxt(args.download, args.timeframe, args.since, args.exchange)
        out = Path("data") / f"{args.download.replace('/', '_')}_{args.timeframe}.csv"
        data.save_csv(df, out)
        print(f"Datos guardados en {out}")

    print(f"Velas: {len(df)}  desde {df.index[0]}  hasta {df.index[-1]}\n")

    costs = CostModel(fee_pct=args.fee, slippage_pct=args.slippage)
    limits = RiskLimits(
        max_position_pct=args.max_position,
        max_daily_loss_pct=args.max_daily_loss,
        stop_loss_pct=args.stop_loss or None,
    )
    names = list(STRATEGIES) if args.strategy == "all" else [args.strategy]
    # La referencia buy & hold se mide sin stop y con todo el capital:
    # es "lo que habría pasado sin hacer nada", no una estrategia más.
    benchmark_limits = RiskLimits(max_position_pct=1.0, max_daily_loss_pct=1.0, stop_loss_pct=None)
    for name in names:
        lim = benchmark_limits if name == "buy_and_hold" else limits
        result = run_backtest(df, STRATEGIES[name](), args.capital, costs, lim)
        print(f"== {name} ==")
        print(format_summary(summary(result)))
        print()
        if args.trades_out and len(names) == 1:
            result.trades_frame().to_csv(args.trades_out, index=False)
            print(f"Operaciones guardadas en {args.trades_out}")


if __name__ == "__main__":
    main()
