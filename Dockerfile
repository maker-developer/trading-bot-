FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app

COPY pyproject.toml requirements.txt README.md ./
COPY src ./src
COPY dashboard ./dashboard
RUN pip install ".[exchange,dashboard,api]"

# Usuario sin privilegios; los datos viven en el volumen /app/data
RUN useradd --create-home bot && mkdir -p /app/data && chown bot /app/data
USER bot

CMD ["tradingbot-run"]
