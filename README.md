# trading-bot

Bot de trading de aprendizaje y portafolio. Un solo activo líquido en spot
(por ejemplo BTC/USDT), sin apalancamiento. **No hay ganancias garantizadas**:
sin una ventaja real, las comisiones y el slippage producen pérdidas.

## Estado

Fase 1: **backtester simple** sobre datos históricos. Aún no se conecta a
ningún exchange con claves ni envía órdenes reales.

## Arquitectura (objetivo)

```
datos ──► estado del mercado ──► estrategia ──► CAPA DE RIESGO ──► ejecución
                 ▲                                    ▲
                 │                                    │
        IA (contexto periódico,             límites fijos del servidor:
        salida estructurada, nunca          pérdida diaria, tamaño de
        opera directamente)                 posición, nº de órdenes, stop
```

- **Motor determinista**: indicadores, reglas, órdenes. Sin IA en el camino crítico.
- **Capa de riesgo**: la última palabra antes de cualquier orden. Nada se la salta.
- **IA**: resume contexto o clasifica el régimen de mercado. La capa de riesgo valida lo que devuelve.
- **Después**: alertas por Telegram, dashboard en Streamlit, despliegue en Docker y un VPS.

## Estructura

```
src/tradingbot/
  data.py        CSV, descarga pública con ccxt, datos sintéticos
  indicators.py  SMA, EMA, RSI, ATR, volatilidad
  strategy.py    buy & hold (referencia), cruce de medias, RSI
  risk.py        límites de riesgo y gestor
  backtest.py    simulación vela a vela con comisiones, slippage y stop
  metrics.py     retorno, CAGR, drawdown, Sharpe, win rate, exposición
  cli.py         línea de comandos
tests/           pruebas del motor y de la capa de riesgo
```

## Uso

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"            # añade ,exchange para instalar ccxt

# Datos sintéticos (sin internet)
tradingbot-backtest --synthetic

# Descargar velas públicas de BTC/USDT y probar todas las estrategias
pip install ccxt
tradingbot-backtest --download BTC/USDT --timeframe 1h --since 2023-01-01

# Reutilizar el CSV descargado
tradingbot-backtest --csv data/BTC_USDT_1h.csv --strategy sma_cross --trades-out trades.csv

pytest
```

Opciones de riesgo y costes: `--fee`, `--slippage`, `--max-position`,
`--max-daily-loss`, `--stop-loss` (0 lo desactiva). Ver `tradingbot-backtest -h`.

## Reglas del backtester

- La señal se calcula al cierre de una vela y se ejecuta en la apertura de la siguiente (sin mirar al futuro).
- Cada operación paga comisión (0,1 % por defecto) y slippage (0,05 %).
- Si el precio abre por debajo del stop, se sale a la apertura, no al precio del stop.
- Tras un stop, no se vuelve a entrar hasta que la estrategia salga y vuelva a dar señal.
- La pérdida diaria máxima bloquea nuevas entradas; cerrar siempre está permitido.
- Toda estrategia se compara contra buy & hold.

Desconfía de un backtest muy bueno: suele estar sobreajustado. En datos
sintéticos (paseo aleatorio) no existe ventaja, así que cualquier estrategia
que "gane" ahí de forma consistente indica un error.

## Seguridad

- Claves de API **sin permiso de retiro** y restringidas por IP.
- Secretos en `.env` (ver `.env.example`), nunca en Git.
- Operar solo con capital que se esté dispuesto a perder.

## Próximos pasos

1. Descargar datos reales y comparar estrategias con varios periodos (in-sample / out-of-sample).
2. Módulo de estado del mercado (volatilidad, spread, tendencia, desbalance del libro).
3. Paper trading en vivo con los mismos módulos de estrategia y riesgo.
4. Alertas por Telegram y dashboard en Streamlit.
5. Persistencia en SQLite, Docker y despliegue en un VPS.

Pendiente de decidir: país (exchanges e impuestos) y si la meta es ingreso o aprendizaje/portafolio.
