# autopediu-django

Backend do AutoPediu: Django 5.2 LTS + DRF + PostgreSQL 16 (monólito modular), hospedado na Railway.
Especificação completa: `docs/MIGRACAO_DJANGO.md` do repositório `autoPediu-backend`.

## Estado atual: F0 (esqueleto)

Pronto: settings por ambiente, `User` customizado (UUID, e-mail único case-insensitive), envelope
`{ok, data}` / `{ok:false, ...}` com camelCase, exception handler, middleware de `X-Request-ID`,
`/healthz` (checa o banco), `/healthz/jobs` (stub), OpenAPI (`/api/schema/`, `/api/docs/`, `/api/redoc/`),
Dockerfile, `railway.json` e CI. Ainda não há models de negócio nem rotas em `/api/v1/` (F1+).

## Como rodar

Requisitos: Python 3.12+, [uv](https://docs.astral.sh/uv/) e um PostgreSQL acessível.

```bash
cp .env.example .env        # ajuste DATABASE_URL
uv sync
uv run python manage.py migrate
uv run python manage.py createcachetable   # cache em banco usado pelo throttling
uv run python manage.py runserver
```

## Qualidade

```bash
uv run ruff check . && uv run ruff format --check .
uv run mypy .
uv run python manage.py makemigrations --check --dry-run
uv run pytest --cov
uv run python manage.py spectacular --validate --fail-on-warn --file /tmp/schema.yml
```

Os testes usam `config.settings.test` e `DATABASE_URL` (padrão: Postgres local; o CI usa Postgres 16).
Sem Postgres à mão, dá para rodar localmente com `DATABASE_URL=sqlite:///test.sqlite3`
(apenas desenvolvimento; o CI é a fonte da verdade).

## Deploy (Railway)

`Dockerfile` + `railway.json` (pré-deploy: `migrate` e `createcachetable`; healthcheck `/healthz`).
Variáveis: ver `.env.example`. Em produção `DJANGO_SECRET_KEY`, `JWT_SIGNING_KEY` (distintas),
`DJANGO_ALLOWED_HOSTS`, `ADMIN_URL` e `DATABASE_URL` são obrigatórias.
