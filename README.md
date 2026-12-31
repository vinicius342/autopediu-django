# autopediu-django

Backend do AutoPediu: Django 5.2 LTS + DRF + PostgreSQL 16 (monólito modular), hospedado na Railway.
Especificação completa: `docs/MIGRACAO_DJANGO.md` do repositório `autoPediu-backend`.

## Estado atual: F3 (clientes e pedidos) sobre a F2

F0 (esqueleto): settings por ambiente, `User` customizado (UUID, e-mail unico case-insensitive), envelope
`{ok, data}` / `{ok:false, ...}` com camelCase, exception handler, middleware de `X-Request-ID`,
`/healthz` (checa o banco), `/healthz/jobs` (stub), OpenAPI (`/api/schema/`, `/api/docs/`, `/api/redoc/`),
Dockerfile, `railway.json` e CI.

F1, parte 1 (models, migrations, admin basico e testes de constraints; ainda sem serializers, views,
URLs nem services de negocio):

| app | models |
|---|---|
| `stores` | `Store`, `OpeningHour`, `ScheduledPause`, `StoreSettings`, `DeliveryCity`, `DeliveryNeighborhood` |
| `catalog` | `Category`, `Product`, `Pizza`, `PizzaSize`, `PizzaFlavor`, `PizzaFlavorPrice`, `Complement`, `ComplementOption` |
| `customers` | `Customer` (por loja, `UNIQUE(store, phone_number)`), `Address` |
| `orders` | `Order` (idempotencia por `client_request_id`, `total = itens + frete`), `OrderItem` |
| `billing` | `Subscription`, `Invoice` (`UNIQUE(store, reference_month)`) |
| `payments` | `MpWebhookEvent` |
| `core` | `JobRun` (`UNIQUE(job_name, run_key)`) |

Convencoes: PK uuid4 nas entidades expostas e bigint nas de detalhe; dinheiro em centavos inteiros com
`CHECK`; `name_key` (NFC + strip + lower) preenchido no `save()`. Integridade loja x pai (categoria,
pizza, cliente) fica em `clean()`/services, sem FK composta. Os `CHECK` de regex, `ArrayField` e indices
parciais exigem PostgreSQL: **a partir da F1 a suite nao roda em SQLite**.

F2 (`/api/v1/auth/*`): `register`, `login`, `refresh` (rotativo, com blacklist), `logout`, `me`,
`password/reset` (resposta sempre igual, sem revelar se o e-mail existe), `password/reset/confirm` e
`password/change`. O cadastro (`register_owner`) cria usuario, loja, configuracoes padrao e assinatura em
trial numa unica transacao. JWT no header `Authorization: Bearer` (access 15 min, refresh 7 dias).
Throttles: login 5/min por IP+e-mail e 20/h por e-mail, troca de senha 5/min por usuario, cadastro 5/h
por IP, reset 3/h por IP e por e-mail. E-mail
transacional via [Resend](https://resend.com) em producao (`RESEND_API_KEY` e `DEFAULT_FROM_EMAIL` so por
ambiente; obrigatorios em prod); em dev o e-mail sai no console.

F3 (clientes e pedidos):

- Publico (sem token): `POST /public/stores/{storeId}/customers/lookup`, `POST .../customers`,
  `PATCH .../customers/{customerId}`, enderecos em `.../customers/{customerId}/addresses[/{addressId}]`,
  `POST /public/stores/{storeId}/orders` e `GET .../customers/{customerId}/orders`.
- Painel: `GET /orders`, `GET /orders/changes?since=` (polling com sobreposicao de 5 s e `deletedIds`),
  `GET|PATCH|DELETE /orders/{id}` (soft delete).
- `create_order`: idempotencia por `clientRequestId` (UNIQUE parcial + fingerprint; mesmo conteudo repete o
  pedido, conteudo diferente da 409), loja bloqueada/fechada/pausada, categoria, forma de pagamento,
  complementos, pizza meio a meio, area de entrega e `PRICE_CHANGED` (409 com o total atual). Dinheiro em
  centavos; transicoes de status livres; `adjustment` de pagamento nao altera o total.
- `Pizza.available=false` desliga a pizza inteira (tamanhos e sabores) no pedido e no cardapio publico.
- Cliente publico sem token: o telefone funciona como credencial (quem o conhece obtem o `customerId`
  pelo lookup e, com ele, le enderecos e pedidos). Risco aceito; limitado por throttles (lookup, criar e
  editar cliente dividem 10/min por loja + telefone; criar pedido 5/min por loja + cliente, e 10/min por
  IP). Ver `docs/pendencias.md`.
- Reenviar o `clientRequestId` de um pedido removido pela loja responde 409 `ORDER_ALREADY_DELETED`.
  Sabor sem preco cadastrado no tamanho escolhido responde 400. O pedido carrega produtos, tamanhos,
  sabores, precos e complementos em lote (numero de consultas constante em ate 100 itens).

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

Os testes usam `config.settings.test` e `DATABASE_URL` (padrao: Postgres local; o CI usa Postgres 16).
Postgres e obrigatorio (ArrayField, regex em `CHECK`, indices parciais). Sem instalar nada, e possivel
subir uma instancia descartavel com os binarios do pacote `postgresql-16`:

```bash
/usr/lib/postgresql/16/bin/initdb -D /tmp/pgdata -U postgres --auth=trust
/usr/lib/postgresql/16/bin/pg_ctl -D /tmp/pgdata -o "-p 54329 -k /tmp" -l /tmp/pg.log start
/usr/lib/postgresql/16/bin/createdb -h 127.0.0.1 -p 54329 -U postgres autopediu
export DATABASE_URL=postgres://postgres@127.0.0.1:54329/autopediu
```

## Deploy (Railway)

`Dockerfile` + `railway.json` (pré-deploy: `migrate` e `createcachetable`; healthcheck `/healthz`).
Variáveis: ver `.env.example`. Em produção `DJANGO_SECRET_KEY`, `JWT_SIGNING_KEY` (distintas),
`DJANGO_ALLOWED_HOSTS`, `ADMIN_URL` e `DATABASE_URL` são obrigatórias.

## Proximos passos

Ver [`docs/pendencias.md`](docs/pendencias.md).
