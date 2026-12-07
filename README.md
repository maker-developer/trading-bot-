# trading-bot

Bot de trading 24/7 para **BTC/USD en Kraken** (spot, sin apalancamiento),
pensado para un usuario en EE. UU. Incluye investigación, modo papel, capa de
riesgo, alertas por Telegram, dashboard y despliegue con Docker.

> No hay ganancias garantizadas. Lee [research/INFORME.md](research/INFORME.md)
> antes de usar dinero real.

**👉 Para usarlo: [GUIA.md](GUIA.md)** (paso a paso, sin necesidad de programar).

## Qué hace

- Cada minuto lee el precio de Kraken. Cuando se cierra una vela de 4 horas,
  decide: **comprado** si el precio está más de un 2 % por encima de su media de
  unos 50 días, **fuera** si está más de un 2 % por debajo.
- Antes de cada compra pasa por la **capa de riesgo**: tamaño según volatilidad,
  pérdida diaria máxima, límite de órdenes, stop de emergencia y parada total por
  caída máxima.
- Modo **papel** (por defecto, sin dinero, con precios reales) y modo **real**
  (bloqueado hasta que lo confirmes explícitamente).
- Guarda todo en SQLite y retoma su estado si se reinicia.
- Avisos y comandos por **Telegram**; **dashboard** web con Streamlit.

## Por qué esta estrategia

Las comisiones en EE. UU. son altas (Kraken 0,40-0,80 %, Coinbase 0,50-0,90 % por
operación), así que solo sobreviven estrategias que operan poco. Se probaron 140
combinaciones sobre 9 años de BTC, eligiendo con 2017-2022 y comprobando con
2023-2026. Seguir la tendencia con una media de ~50 días fue lo más robusto.
Reduce las caídas fuertes, pero en mercados muy alcistas gana menos que
simplemente mantener BTC. Detalles: [research/INFORME.md](research/INFORME.md).

## Arquitectura

```
Kraken ──► velas 4h + precio ──► estrategia ──► CAPA DE RIESGO ──► broker (papel / real)
                                                     │
                     SQLite (estado, operaciones, capital, eventos)
                         │                              │
                   dashboard Streamlit            alertas Telegram
```

Sin IA en el camino de las órdenes: todo es código determinista y probado.

## Estructura

```
src/tradingbot/
  engine.py       motor 24/7: ciclo, decisiones, protecciones
  risk.py         capa de riesgo
  strategy.py     estrategias (sma_trend es la elegida)
  brokers.py      ejecución simulada (papel) y real (Kraken vía ccxt)
  store.py        persistencia SQLite
  notifier.py     Telegram: avisos y comandos
  config.py       configuración desde .env
  run.py          comando tradingbot-run
  demo.py         demo con datos históricos
  backtest.py     backtester vela a vela con comisiones y slippage
  metrics.py      métricas
  data.py         datos: archivo histórico, ccxt, CSV
  feeds/, live.py monitor en tiempo real por WebSocket (Kraken, Coinbase, Alpaca)
  candles.py, market_state.py, indicators.py
dashboard/app.py  dashboard
research/         investigación y resultados
tests/            pruebas (pytest)
Dockerfile, docker-compose.yml
```

## Comandos

| Comando | Para qué |
|---|---|
| `tradingbot-run` | Bot 24/7 (ver `--help`: `--once`, `--status`, `--pause`...) |
| `tradingbot-demo` | Pasa 2 años de historia por el motor para ver el dashboard |
| `streamlit run dashboard/app.py` | Dashboard |
| `tradingbot-backtest` | Backtests |
| `tradingbot-live` | Monitor de mercado en tiempo real |
| `docker compose up -d --build` | Todo en un servidor |

## Seguridad

- Claves de API **sin permiso de retiro** y restringidas a la IP del servidor.
- Secretos solo en `.env`, que Git ignora.
- Modo real bloqueado salvo `BOT_LIVE_CONFIRM=si-dinero-real` y con tope de capital.
- El dashboard solo escucha en el servidor; se accede por túnel SSH.

## Desarrollo

```bash
pip install -e ".[exchange,dashboard,api,dev]"
pytest
PYTHONPATH=src python research/strategy_research.py data/BTCUSDT_1h.csv
```
