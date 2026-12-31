FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:$PATH" \
    DJANGO_SETTINGS_MODULE=config.settings.prod

COPY --from=ghcr.io/astral-sh/uv:0.14 /uv /usr/local/bin/uv

WORKDIR /app

# Dependencias primeiro (camada em cache enquanto pyproject/uv.lock nao mudam).
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY . .

# collectstatic nao acessa o banco; valores abaixo existem apenas para o settings de prod carregar (>=32 chars, sem prefixos de dev/test).
RUN DJANGO_SECRET_KEY=collectstatic-placeholder-secret-key-0123456789 \
    JWT_SIGNING_KEY=collectstatic-placeholder-jwt-key-9876543210 ADMIN_URL=admin/ \
    RESEND_API_KEY=build-placeholder DEFAULT_FROM_EMAIL=build@example.com \
    FRONTEND_URL=https://example.com \
    MERCADOPAGO_ACCESS_TOKEN=build-placeholder MERCADOPAGO_WEBHOOK_SECRET=build-placeholder \
    MERCADOPAGO_NOTIFICATION_URL=https://example.com/api/v1/webhooks/mercadopago \
    DJANGO_ALLOWED_HOSTS=localhost DATABASE_URL=sqlite:////tmp/build.sqlite3 \
    python manage.py collectstatic --noinput

RUN useradd --system --no-create-home --uid 10001 app
USER app

EXPOSE 8000
CMD ["sh", "-c", "exec gunicorn config.wsgi --workers ${WEB_CONCURRENCY:-2} --threads 4 --timeout 30 --bind 0.0.0.0:${PORT:-8000}"]
