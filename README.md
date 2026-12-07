# trading-bot

Bot de trading de aprendizaje y portafolio. Un solo activo líquido en spot
(por ejemplo BTC/USD o SPY), sin apalancamiento. Usuario en Miami (EE. UU.). **No hay ganancias garantizadas**:
sin una ventaja real, las comisiones y el slippage producen pérdidas.

## Estado

- Fase 1: **backtester simple** sobre datos históricos.
- Fase 2 (en curso): **datos en tiempo real** por WebSocket, velas en vivo,
  estado del mercado y señales en modo papel.

Aún no se envían órdenes reales.

## Fuentes de datos (EE. UU.)

| Mercado | Proveedor | Coste | Claves | Notas |
|---|---|---|---|---|
| Cripto | Coinbase (por defecto) | Gratis | No para datos | Exchange regulado en EE. UU.; disponible en Florida |
| Cripto | Kraken | Gratis | No para datos | Buena liquidez en USD |
| Cripto | Binance.US | Gratis | No para datos | Binance.com **no** acepta residentes de EE. UU. |
| Acciones/ETFs | Alpaca, feed IEX | Gratis | Sí (cuenta gratuita) | Incluye paper trading; IEX es solo una bolsa |
| Acciones/ETFs | Alpaca, feed SIP | De pago | Sí | Todas las bolsas de EE. UU. |

Las fuentes de cripto usan `ccxt`, así que cambiar de exchange es un parámetro.
Alpaca usa su WebSocket de datos directamente. Todas producen los mismos
eventos (`Trade` y `Quote`), de modo que el resto del bot no depende del proveedor.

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
  feeds/         tiempo real: cripto (ccxt), Alpaca, reproducción de CSV
  candles.py     arma velas OHLCV a partir de trades en vivo
  market_state.py spread, desbalance del libro, flujo, volatilidad, tendencia
  live.py        monitor en vivo con señales en modo papel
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
pip install -e ".[dev,exchange,stocks]"

# Datos sintéticos (sin internet)
tradingbot-backtest --synthetic

# Descargar velas públicas de BTC/USD y probar todas las estrategias
tradingbot-backtest --download BTC/USD --timeframe 1h --since 2023-01-01

# Reutilizar el CSV descargado
tradingbot-backtest --csv data/BTC_USD_1h.csv --strategy sma_cross --trades-out trades.csv

# Tiempo real: cripto (sin claves)
tradingbot-live --exchange coinbase --symbol BTC/USD --timeframe 1m --bars-out data/live_btc.csv
tradingbot-live --exchange kraken --symbol ETH/USD

# Tiempo real: acciones/ETFs (rellena ALPACA_API_KEY y ALPACA_API_SECRET en .env)
tradingbot-live --source alpaca --symbol SPY --timeframe 1m

# Ensayo sin internet: reproduce un CSV como si fuera en vivo
tradingbot-live --replay data/BTC_USD_1h.csv

pytest
```

Opciones de riesgo y costes: `--fee`, `--slippage`, `--max-position`,
`--max-daily-loss`, `--stop-loss` (0 lo desactiva). Ver `tradingbot-backtest -h`.

El monitor en vivo imprime cada pocos segundos una línea como:

```
14:32:05 precio 97,412.50 | spread 0.8 bp | libro +0.21 | flujo -0.10 | vol 0.045 % | tendencia alcista | velas 201
```

- **spread**: diferencia entre la mejor compra y la mejor venta, en puntos básicos.
- **libro**: desbalance de los 10 primeros niveles (-1 vendedores, +1 compradores).
- **flujo**: balance de los trades recientes según quién cruzó el spread.
- **vol**: desviación de los retornos por vela.
- Al iniciar precarga 200 velas recientes para que los indicadores estén listos.
- Si se cae la conexión, reconecta con espera exponencial.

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
- En Alpaca, empezar siempre con las claves de la cuenta paper.

## Notas para EE. UU. (no es asesoría fiscal)

- Florida no tiene impuesto estatal sobre la renta; las ganancias pagan impuesto federal.
- Cada venta de cripto es un evento imponible. Guardar el historial de operaciones (el bot lo exporta en CSV) facilita la declaración.
- En acciones, operar muchas veces al día con cuenta de margen puede activar reglas de *pattern day trading*; conviene revisar las reglas vigentes del bróker.

## Próximos pasos

1. Descargar datos reales y comparar estrategias con varios periodos (in-sample / out-of-sample).
2. Paper trading en vivo: simular ejecuciones con el libro real y la capa de riesgo (Alpaca ya ofrece cuenta paper).
3. Filtros de riesgo con el estado del mercado (no entrar si el spread o la volatilidad se disparan).
4. Alertas por Telegram y dashboard en Streamlit.
5. Persistencia en SQLite, Docker y despliegue en un VPS.

Pendiente de decidir: si la meta es ingreso o aprendizaje/portafolio, y si empezar con cripto o con ETFs.
