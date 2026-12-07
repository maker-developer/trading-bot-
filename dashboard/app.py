"""Dashboard del bot (solo lectura).

  streamlit run dashboard/app.py

Lee la base SQLite que escribe el bot (BOT_DB_PATH, por defecto data/bot.sqlite).
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from tradingbot.live import load_dotenv  # noqa: E402
from tradingbot.store import Store  # noqa: E402

load_dotenv(str(ROOT / ".env"))
DB = os.environ.get("BOT_DB_PATH", str(ROOT / "data" / "bot.sqlite"))
REFRESH_S = 60

# Paleta validada (skill dataviz): serie 1 azul, serie 2 naranja
BLUE, ORANGE = "#257de0", "#f47230"
UP, DOWN = "#008a17", "#d03b3b"

st.set_page_config(page_title="Bot de trading", page_icon="📈", layout="wide")


def fmt_usd(v: float) -> str:
    return f"{v:,.2f} USD"


def base_layout(fig: go.Figure, height: int = 360) -> go.Figure:
    fig.update_layout(
        height=height, margin=dict(l=10, r=10, t=10, b=10),
        hovermode="x unified", legend=dict(orientation="h", y=1.08, x=0),
        xaxis=dict(showgrid=False), yaxis=dict(gridcolor="rgba(128,128,128,0.15)"),
    )
    return fig


@st.fragment(run_every=REFRESH_S)
def render() -> None:
    if not Path(DB).exists():
        st.info(f"Aún no hay datos en `{DB}`. Arranca el bot con `tradingbot-run`.")
        return
    store = Store(DB)
    market = store.get("market") or {}
    eq = store.frame("equity")
    fills = store.frame("fills")
    events = store.frame("events", limit=200)
    mode = {"paper": "papel", "live": "REAL", "demo": "demo (histórico)"}.get(
        store.get("mode"), "papel")

    # ---------------------------------------------------------- estado
    flags = []
    if store.get("halted"):
        flags.append("⛔ PARADO por caída máxima: revisa y usa `tradingbot-run --reset-halt`")
    if store.get("paused"):
        flags.append("⏸️ En pausa: no abre posiciones nuevas")
    last_step = store.get("last_step")
    if last_step and store.get("mode") != "demo":
        age = pd.Timestamp.now(tz="UTC") - pd.Timestamp(last_step)
        if age > pd.Timedelta(minutes=10):
            flags.append(f"⚠️ El bot no da señales de vida desde hace {age.round('1min')}")
    for f in flags:
        st.warning(f)

    st.title("📈 Bot de trading BTC")
    st.caption(f"Modo **{mode}** · actualizado cada {REFRESH_S} s · base `{DB}`")

    c1, c2, c3, c4, c5 = st.columns(5)
    if not eq.empty:
        last = eq.iloc[-1]
        first = eq["equity"].iloc[0]
        c1.metric("Capital", fmt_usd(last["equity"]),
                  f"{(last['equity'] / first - 1) * 100:+.2f} % desde el inicio")
        c2.metric("Efectivo", fmt_usd(last["cash"]))
        c3.metric("BTC en cartera", f"{last['qty']:.6f}",
                  fmt_usd(last["qty"] * last["price"]) if last["qty"] else None,
                  delta_color="off")
        peak = eq["equity"].cummax()
        c4.metric("Caída máx. del bot", f"{(eq['equity'] / peak - 1).min() * 100:.2f} %")
    signal = {1: "🟢 Comprado", 0: "⚪ Fuera"}.get(store.get("signal"), "Sin señal aún")
    c5.metric("Señal", signal)

    if market:
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Precio BTC", fmt_usd(market["price"]))
        if market.get("sma"):
            dist = (market["price"] / market["sma"] - 1) * 100
            m2.metric("Precio vs. media ~50 días", f"{dist:+.1f} %",
                      help=f"Media: {fmt_usd(market['sma'])}. La estrategia compra por encima "
                           "de +2 % y vende por debajo de -2 %.")
        if market.get("vol_annual"):
            m3.metric("Volatilidad anual", f"{market['vol_annual'] * 100:.0f} %")
        m4.metric("Spread", f"{market.get('spread_bps', 0):.1f} bp")

    # --------------------------------------------------------- gráficos
    left, right = st.columns(2)
    with left:
        st.subheader("Capital del bot vs. mantener BTC (base 100)")
        if len(eq) > 1:
            idx = pd.DataFrame({
                "Bot": eq["equity"] / eq["equity"].iloc[0] * 100,
                "Mantener BTC": eq["price"] / eq["price"].iloc[0] * 100,
            })
            fig = go.Figure()
            for name, color in [("Mantener BTC", ORANGE), ("Bot", BLUE)]:  # bot encima
                fig.add_scatter(x=eq["ts"], y=idx[name], name=name, mode="lines",
                                line=dict(color=color, width=2),
                                hovertemplate="%{y:.2f}<extra>" + name + "</extra>")
            # Etiquetas directas al final, separadas para que no se pisen
            hi = idx.iloc[-1].idxmax()
            for name in idx.columns:
                fig.add_annotation(x=eq["ts"].iloc[-1], y=idx[name].iloc[-1], text=name,
                                   showarrow=False, xanchor="left", xshift=6,
                                   yshift=9 if name == hi else -9)
            st.plotly_chart(base_layout(fig), width="stretch")
        else:
            st.caption("Se necesitan al menos dos registros (uno cada 5 minutos).")

    with right:
        st.subheader("Precio BTC, media y operaciones")
        chart = store.get("chart")
        if chart:
            ts = pd.to_datetime(chart["ts"], utc=True)
            fig = go.Figure()
            fig.add_scatter(x=ts, y=chart["close"], name="Precio (cierre)", mode="lines",
                            line=dict(color=BLUE, width=2),
                            hovertemplate="%{y:,.2f}<extra>Precio</extra>")
            fig.add_scatter(x=ts, y=chart["sma"], name="Media", mode="lines",
                            line=dict(color=ORANGE, width=2),
                            hovertemplate="%{y:,.2f}<extra>Media</extra>")
            if not fills.empty:
                for side, sym, color, label in [("buy", "triangle-up", UP, "Compra"),
                                                ("sell", "triangle-down", DOWN, "Venta")]:
                    f = fills[(fills["side"] == side) & (fills["ts"] >= ts[0])]
                    if len(f):
                        fig.add_scatter(x=f["ts"], y=f["price"], name=label, mode="markers",
                                        marker=dict(symbol=sym, size=12, color=color,
                                                    line=dict(width=2, color="white")),
                                        hovertemplate="%{y:,.2f}<extra>" + label + "</extra>")
            st.plotly_chart(base_layout(fig), width="stretch")
        else:
            st.caption("El gráfico aparece tras el primer ciclo del bot.")

    # ---------------------------------------------------------- tablas
    t1, t2 = st.columns(2)
    with t1:
        st.subheader("Operaciones")
        if fills.empty:
            st.caption("Todavía no hay operaciones. Con esta estrategia es normal: "
                       "opera pocas veces al año.")
        else:
            show = fills.sort_values("ts", ascending=False).copy()
            show["side"] = show["side"].map({"buy": "Compra", "sell": "Venta"})
            show["usd"] = show["qty"] * show["price"]
            show = show.round({"qty": 6, "price": 2, "usd": 2, "fee": 2})
            st.dataframe(show[["ts", "side", "qty", "price", "usd", "fee", "reason", "mode"]]
                         .rename(columns={"ts": "Fecha", "side": "Tipo", "qty": "BTC",
                                          "price": "Precio", "usd": "USD", "fee": "Comisión",
                                          "reason": "Motivo", "mode": "Modo"}),
                         hide_index=True, width="stretch")
    with t2:
        st.subheader("Eventos")
        if events.empty:
            st.caption("Sin eventos.")
        else:
            st.dataframe(events.sort_values("ts", ascending=False)
                         .rename(columns={"ts": "Fecha", "level": "Tipo", "message": "Mensaje"}),
                         hide_index=True, width="stretch", height=320)

    with st.expander("Tabla de capital (datos de los gráficos)"):
        st.dataframe(eq.sort_values("ts", ascending=False), hide_index=True, width="stretch")
    store.close()


render()
