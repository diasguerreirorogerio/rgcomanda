FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

COPY pyproject.toml ./
RUN mkdir app && touch app/__init__.py && pip install . && rm -rf app

COPY . .
RUN pip install --no-deps . \
    && useradd --create-home --uid 1000 rgcomanda \
    && mkdir -p /data/uploads && chown rgcomanda /data/uploads \
    && chmod +x scripts/*.sh

# Versão (commit) desta build, passada pelo scripts/atualizar.sh e mostrada em
# /api/health: a cada atualização a imagem muda e o container é recriado.
ARG VERSAO=dev
ENV APP_VERSAO=$VERSAO
LABEL org.opencontainers.image.revision="$VERSAO"

USER rgcomanda
EXPOSE 8000

ENTRYPOINT ["scripts/entrypoint.sh"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]
