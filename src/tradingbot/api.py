"""API para la app del iPhone.

Corre junto al bot (otro proceso) y comparte la misma base SQLite. La app lee el
estado y puede dar órdenes limitadas:

- pausar / reanudar compras nuevas
- ajustar la capa de riesgo DENTRO de límites seguros
- reactivar tras una parada por caída máxima

Lo que la API nunca permite: cambiar a dinero real, ver o cambiar claves,
retirar fondos o desactivar las protecciones.

Seguridad: todas las rutas (salvo /api/health) exigen la cabecera
`Authorization: Bearer <BOT_API_TOKEN>`. El token se genera solo la primera vez
y se guarda en .env.

  tradingbot-api                     # escucha en 0.0.0.0:8600
"""

from __future__ import annotations

import argparse
import hmac
import secrets
from pathlib import Path

import pandas as pd
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

from .config import Config
from .live import load_dotenv
from .store import Store, now_iso

# Límites que la app puede tocar: (mínimo, máximo)
SETTINGS_BOUNDS = {
    "stop_loss_pct": (0.03, 0.30),
    "max_daily_loss_pct": (0.02, 0.20),
    "max_position_pct": (0.10, 1.00),
    "target_vol_annual": (0.20, 1.00),
}


def ensure_token(env_path: str = ".env") -> str:
    """Devuelve BOT_API_TOKEN; si no existe, lo crea y lo añade a .env."""
    import os

    token = os.environ.get("BOT_API_TOKEN", "")
    if token:
        return token
    token = secrets.token_urlsafe(32)
    p = Path(env_path)
    with p.open("a") as fh:
        fh.write(f"\n# Clave de la app del iPhone (generada automáticamente)\nBOT_API_TOKEN={token}\n")
    p.chmod(0o600)
    os.environ["BOT_API_TOKEN"] = token
    return token


def effective_settings(cfg: Config, store: Store) -> dict:
    over = store.get("overrides") or {}
    return {k: float(over.get(k, getattr(cfg, k))) for k in SETTINGS_BOUNDS}


def _num(v):
    return None if v is None or (isinstance(v, float) and pd.isna(v)) else float(v)


def build_status(cfg: Config, store: Store) -> dict:
    market = store.get("market") or {}
    price = market.get("price")
    eq = store.frame("equity", limit=1)
    first = store.db.execute("SELECT equity FROM equity ORDER BY ts LIMIT 1").fetchone()
    last = eq.iloc[-1] if len(eq) else None
    cash = float(last["cash"]) if last is not None else float(store.get("paper_cash") or 0)
    qty = float(last["qty"]) if last is not None else float(store.get("paper_qty") or 0)
    equity = cash + qty * (price or (last["price"] if last is not None else 0))
    start = float(first[0]) if first else equity
    peak = float(store.get("peak_equity") or equity or 0)
    sma = market.get("sma")
    return {
        "mode": store.get("mode") or cfg.mode,
        "symbol": cfg.symbol,
        "exchange": cfg.exchange,
        "timeframe": cfg.timeframe,
        "strategy": cfg.strategy,
        "price": _num(price),
        "sma": _num(sma),
        "price_vs_sma_pct": (price / sma - 1) * 100 if price and sma else None,
        "band_pct": cfg.sma_band * 100,
        "vol_annual_pct": _num(market["vol_annual"] * 100) if market.get("vol_annual") else None,
        "spread_bps": _num(market.get("spread_bps")),
        "signal": store.get("signal"),
        "cash": cash,
        "btc": qty,
        "equity": equity,
        "start_equity": start,
        "pnl_pct": (equity / start - 1) * 100 if start else 0.0,
        "drawdown_pct": (equity / peak - 1) * 100 if peak else 0.0,
        "entry_price": _num(store.get("entry_price")),
        "paused": bool(store.get("paused", False)),
        "halted": bool(store.get("halted", False)),
        "last_step": store.get("last_step"),
        "last_candle": market.get("last_candle"),
        "settings": effective_settings(cfg, store),
        "server_time": now_iso(),
    }


def create_app(cfg: Config, token: str):
    app = FastAPI(title="tradingbot", docs_url=None, redoc_url=None, openapi_url=None)

    def store() -> Store:
        s = Store(cfg.db_path)
        try:
            yield s
        finally:
            s.close()

    def auth(request: Request) -> None:
        header = request.headers.get("authorization", "")
        given = header.removeprefix("Bearer ").strip()
        if not given or not hmac.compare_digest(given, token):
            raise HTTPException(status_code=401, detail="Clave no válida")

    def log(s: Store, msg: str) -> None:
        s.add_event("app", msg)

    @app.get("/api/health")
    def health():
        return {"ok": True}

    @app.get("/api/status", dependencies=[Depends(auth)])
    def status(s: Store = Depends(store)):
        return build_status(cfg, s)

    @app.get("/api/equity", dependencies=[Depends(auth)])
    def equity(days: int = 90, s: Store = Depends(store)):
        eq = s.frame("equity")
        if eq.empty:
            return {"points": []}
        eq = eq[eq["ts"] >= eq["ts"].iloc[-1] - pd.Timedelta(days=max(1, min(days, 3650)))]
        span = eq["ts"].iloc[-1] - eq["ts"].iloc[0]
        rule = "1h" if span <= pd.Timedelta(days=7) else "4h" if span <= pd.Timedelta(days=60) else "1D"
        eq = eq.set_index("ts").resample(rule).last().dropna().reset_index()
        e0, p0 = eq["equity"].iloc[0], eq["price"].iloc[0]
        return {"points": [
            {"t": r.ts.isoformat(), "equity": round(r.equity, 2), "price": round(r.price, 2),
             "bot_idx": round(r.equity / e0 * 100, 2), "hold_idx": round(r.price / p0 * 100, 2)}
            for r in eq.itertuples()]}

    @app.get("/api/chart", dependencies=[Depends(auth)])
    def chart(s: Store = Depends(store)):
        c = s.get("chart") or {"ts": [], "close": [], "sma": []}
        return {"points": [{"t": t, "close": cl, "sma": sm}
                           for t, cl, sm in zip(c["ts"], c["close"], c["sma"])]}

    @app.get("/api/trades", dependencies=[Depends(auth)])
    def trades(limit: int = 200, s: Store = Depends(store)):
        f = s.frame("fills")
        if f.empty:
            return {"trades": []}
        f = f.sort_values("ts", ascending=False).head(max(1, min(limit, 1000)))
        return {"trades": [
            {"t": r.ts.isoformat(), "side": r.side, "qty": r.qty, "price": r.price,
             "usd": r.qty * r.price, "fee": r.fee, "reason": r.reason, "mode": r.mode}
            for r in f.itertuples()]}

    @app.get("/api/events", dependencies=[Depends(auth)])
    def events(limit: int = 100, s: Store = Depends(store)):
        e = s.frame("events", limit=max(1, min(limit, 500)))
        return {"events": [{"t": r.ts.isoformat(), "level": r.level, "message": r.message}
                           for r in e.sort_values("ts", ascending=False).itertuples()]}

    @app.post("/api/pause", dependencies=[Depends(auth)])
    def pause(s: Store = Depends(store)):
        s.set("paused", True)
        log(s, "⏸️ Pausa desde la app: no se abrirán posiciones nuevas.")
        return build_status(cfg, s)

    @app.post("/api/resume", dependencies=[Depends(auth)])
    def resume(s: Store = Depends(store)):
        s.set("paused", False)
        log(s, "▶️ Reanudado desde la app.")
        return build_status(cfg, s)

    @app.post("/api/reset-halt", dependencies=[Depends(auth)])
    def reset_halt(s: Store = Depends(store)):
        if not s.get("halted"):
            raise HTTPException(status_code=409, detail="El bot no está parado")
        st = build_status(cfg, s)
        s.set("halted", False)
        s.set("peak_equity", st["equity"])
        log(s, "Parada por caída máxima reactivada desde la app.")
        return build_status(cfg, s)

    @app.put("/api/settings", dependencies=[Depends(auth)])
    async def settings(request: Request, s: Store = Depends(store)):
        body = await request.json()
        if not isinstance(body, dict):
            raise HTTPException(status_code=400, detail="Formato no válido")
        over = dict(s.get("overrides") or {})
        changes = []
        for key, value in body.items():
            if key not in SETTINGS_BOUNDS:
                raise HTTPException(status_code=400, detail=f"Ajuste no permitido: {key}")
            lo, hi = SETTINGS_BOUNDS[key]
            try:
                v = float(value)
            except (TypeError, ValueError):
                raise HTTPException(status_code=400, detail=f"{key} debe ser un número")
            if not lo <= v <= hi:
                raise HTTPException(status_code=400,
                                    detail=f"{key} debe estar entre {lo:g} y {hi:g}")
            over[key] = v
            changes.append(f"{key}={v:g}")
        s.set("overrides", over)
        if changes:
            log(s, "⚙️ Ajustes de riesgo cambiados desde la app: " + ", ".join(changes))
        return {"settings": effective_settings(cfg, s), "bounds": SETTINGS_BOUNDS}

    @app.get("/api/settings", dependencies=[Depends(auth)])
    def get_settings(s: Store = Depends(store)):
        return {"settings": effective_settings(cfg, s), "bounds": SETTINGS_BOUNDS}

    @app.exception_handler(Exception)
    async def unexpected(request, exc):  # nunca filtrar trazas a la red
        return JSONResponse(status_code=500, content={"detail": "Error interno"})

    return app


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="API del bot para la app del iPhone")
    p.add_argument("--host", default="0.0.0.0")
    p.add_argument("--port", type=int, default=8600)
    p.add_argument("--env", default=".env")
    p.add_argument("--show-token", action="store_true", help="Mostrar la clave y salir")
    args = p.parse_args(argv)

    load_dotenv(args.env)
    token = ensure_token(args.env)
    if args.show_token:
        print(token)
        return
    cfg = Config.from_env()
    cfg.validate()
    Store(cfg.db_path).close()  # crea la base si aún no existe

    import uvicorn

    uvicorn.run(create_app(cfg, token), host=args.host, port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
