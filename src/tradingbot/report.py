"""Resumen de rendimiento: ¿quién va ganando?

Compara en un mismo periodo el bot principal, cada estrategia del laboratorio y
"mantener BTC" (la referencia que hay que batir). Para cada una da la rentabilidad
y la peor caída dentro del periodo, y una conclusión corta en castellano.

Lo usan la app (pestaña Estrategias), la API (/api/report) y el aviso semanal de
los lunes que envía el puente (tradingbot-sync).

  tradingbot-report            # últimos 7 días
  tradingbot-report --days 30
  tradingbot-report --days 0   # desde el inicio
"""

from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd

from .config import Config
from .store import Store

PERIODS = (7, 30, 0)  # 0 = desde el inicio


def _stats(ts: pd.Series, values: pd.Series, since: pd.Timestamp | None) -> dict | None:
    """Rentabilidad y caída máxima en el periodo. La base es el último valor ANTES del
    periodo (si existe), para no perder el movimiento del primer tramo."""
    df = pd.DataFrame({"ts": ts, "v": values}).dropna()
    df = df[df["v"] > 0]
    if df.empty:
        return None
    if since is not None:
        before = df[df["ts"] < since]
        inside = df[df["ts"] >= since]
        if inside.empty:
            inside = df.tail(1)
        df = pd.concat([before.tail(1), inside]) if len(before) else inside
    v = df["v"].to_numpy(dtype=float)
    peak = pd.Series(v).cummax().to_numpy()
    return {
        "ret_pct": (v[-1] / v[0] - 1) * 100,
        "max_dd_pct": float(((v / peak) - 1).min() * 100),
        "start_value": float(v[0]),
        "end_value": float(v[-1]),
        "since": df["ts"].iloc[0].isoformat(),
        "points": len(v),
    }


def _row(rid: str, name: str, kind: str, st: dict | None, **extra) -> dict | None:
    if st is None:
        return None
    return {"id": rid, "name": name, "kind": kind, **st, **extra}


def build_report(cfg: Config, days: int = 7, now: pd.Timestamp | None = None) -> dict:
    """kind: 'bot' (bot principal), 'lab' (laboratorio), 'ref' (mantener BTC)."""
    now = now or pd.Timestamp.now(tz="UTC")
    since = now - pd.Timedelta(days=days) if days > 0 else None
    rows: list[dict] = []

    store = Store(cfg.db_path)
    try:
        eq = store.frame("equity")
    finally:
        store.close()
    if len(eq):
        rows.append(_row("bot", "Bot principal", "bot", _stats(eq["ts"], eq["equity"], since)))
        rows.append(_row("btc", "Mantener BTC", "ref", _stats(eq["ts"], eq["price"], since)))

    if Path(cfg.lab_db_path).exists():
        from .lab import STRATEGIES, LabStore

        lab = LabStore(cfg.lab_db_path)
        try:
            for sid, spec in STRATEGIES.items():
                h = lab.lab_equity(sid)
                st = lab.get(f"lab:{sid}") or {}
                rows.append(_row(sid, spec.name, "lab", _stats(h["ts"], h["equity"], since),
                                 risk=spec.risk, halted=bool(st.get("halted", False)))
                            if len(h) else None)
        finally:
            lab.close()

    rows = sorted((r for r in rows if r), key=lambda r: r["ret_pct"], reverse=True)
    for i, r in enumerate(rows, 1):
        r["rank"] = i
    return {"days": days, "generated": now.isoformat(), "rows": rows,
            "headline": headline(rows, days), "lines": lines(rows)}


def _label(days: int) -> str:
    return {7: "esta semana", 30: "en 30 días", 0: "desde el inicio"}.get(days, f"en {days} días")


def headline(rows: list[dict], days: int) -> str:
    if not rows:
        return "Aún no hay datos suficientes."
    btc = next((r for r in rows if r["kind"] == "ref"), None)
    strategies = [r for r in rows if r["kind"] != "ref"]
    if not strategies:
        return "Aún no hay datos de las estrategias."
    best = strategies[0]
    text = f"Líder {_label(days)}: {best['name']} ({best['ret_pct']:+.1f} %)."
    if btc is not None:
        beat = [r for r in strategies if r["ret_pct"] > btc["ret_pct"]]
        text += f" BTC {btc['ret_pct']:+.1f} %; {len(beat)} de {len(strategies)} lo superan."
        safest = max(strategies, key=lambda r: r["max_dd_pct"])
        if btc["max_dd_pct"] < -2 and safest["max_dd_pct"] > btc["max_dd_pct"] / 2:
            text += (f" La que menos cayó: {safest['name']} ({safest['max_dd_pct']:.1f} % "
                     f"frente a {btc['max_dd_pct']:.1f} % de BTC).")
    return text


def lines(rows: list[dict]) -> list[str]:
    out = []
    for r in rows:
        tag = " (referencia)" if r["kind"] == "ref" else " · PARADA" if r.get("halted") else ""
        out.append(f"{r['rank']}. {r['name']}{tag}: {r['ret_pct']:+.1f} %, "
                   f"caída máx. {r['max_dd_pct']:.1f} %")
    return out


def weekly_message(report: dict) -> str:
    return "📊 Resumen semanal\n" + report["headline"] + "\n\n" + "\n".join(report["lines"])


def main(argv: list[str] | None = None) -> None:
    from .live import load_dotenv

    p = argparse.ArgumentParser(description="¿Quién va ganando? Bot, laboratorio y BTC")
    p.add_argument("--days", type=int, default=7, help="Días del periodo (0 = desde el inicio)")
    p.add_argument("--env", default=".env")
    args = p.parse_args(argv)
    load_dotenv(args.env)
    rep = build_report(Config.from_env(), args.days)
    print(rep["headline"])
    print()
    print("\n".join(rep["lines"]) or "Sin datos.")


if __name__ == "__main__":
    main()
