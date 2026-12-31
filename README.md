# autopediu-django

Backend do AutoPediu: Django 5.2 LTS + DRF + PostgreSQL 16 (monólito modular), hospedado na Railway.
Especificação completa: `docs/MIGRACAO_DJANGO.md` do repositório `autoPediu-backend`.

## Estado atual: F4 (billing, Mercado Pago e jobs) sobre a F3

F0 (esqueleto): settings por ambiente, `User` customizado (UUID, e-mail unico case-insensitive), envelope
`{ok, data}` / `{ok:false, ...}` com camelCase, exception handler, middleware de `X-Request-ID`,
`/healthz` (checa o banco), `/healthz/jobs` (saude do cron, F4), OpenAPI (`/api/schema/`, `/api/docs/`, `/api/redoc/`),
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

F2 (`/api/v1/auth/*`): `register`, `login`, `refresh` (rotativo, com blacklist), `logout` (so com o refresh), `me`,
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

F4 (billing, Mercado Pago e jobs):

- Painel: `GET /billing` (assinatura, preco em centavos), `GET /billing/invoices?status=`,
  `GET /billing/invoices/{id}` (com `ETag`; `If-None-Match` igual responde 304, para o polling da tela do
  Pix), `POST /billing/invoices/generate` (fatura do mes; 201 criada, 200 se ja existe) e
  `POST /billing/invoices/{id}/pix` (devolve o Pix pendente ainda valido ou cria outro no Mercado Pago,
  valido por 30 min por padrao; 10/min por usuario). A criacao nao segura lock nem transacao durante a
  chamada ao MP. Valores sempre em centavos; o e-mail do pagador e o da conta, com override opcional.
- Webhook publico `POST /webhooks/mercadopago`: assinatura `x-signature` (HMAC-SHA256, comparacao em
  tempo constante, `ts` com tolerancia de 5 min) e `x-request-id` obrigatorios; throttle proprio (120/min
  por IP). O corpo nunca aprova nada: o pagamento e sempre consultado na API do MP e conferido contra a
  fatura (loja, valor e moeda). A mesma notificacao assinada e processada uma vez (replay/duplicata
  ignorados); falha do MP responde 500 para o MP reenviar. Toda chamada assinada fica em
  `MpWebhookEvent`; as recusadas sao agregadas (uma linha por janela de 5 min e log amostrado).
- Cliente HTTP do MP isolado (`apps/payments/mercadopago/`): `httpx` com timeouts explicitos e uma
  retentativa curta so em 5xx/erro de transporte (o POST leva `X-Idempotency-Key`). Os testes mockam a
  rede com `respx`.
- Loja bloqueada (`billingBlocked`) e calculada na leitura: fatura pendente/rejeitada vencida ha mais de
  15 dias.
- `python manage.py run_scheduled_jobs` (um unico servico cron a cada 5 min): advisory lock do Postgres
  (execucoes simultaneas saem sem fazer nada), expiracao de Pix a cada execucao, e uma vez por dia a partir
  das 06:00 (America/Sao_Paulo) o ciclo de cobranca (`generate_billing_invoices`) e a limpeza (tokens JWT
  vencidos, eventos de webhook e registros de job com mais de 90 dias). Cada execucao fica em
  `core_job_run`; falha em parte das lojas termina `partial` (lojas listadas nas estatisticas, sem
  retentativa no dia); falha do job inteiro fica `error` e e retentada ate 6 vezes no dia; em ambos o
  comando sai com codigo != 0. Comandos avulsos: `generate_billing_invoices [--date YYYY-MM-DD] [--dry-run]` e
  `expire_pix_invoices`.
- `GET /healthz/jobs`: 200 se o job de 5 min teve sucesso nos ultimos 15 min e o diario rodou hoje (com 1 h
  de folga apos a hora agendada), `status: "degraded"` se o ultimo sucesso foi `partial`; senao 503.
  Cache de 30 s e throttle de 60/min por IP.

Imagens (D3, preparacao da F5):

- `POST /uploads/images` (dono da loja) `{kind: logo|product|pizza|flavor, contentType, size}` devolve
  uma URL PUT pre-assinada (AWS Signature V4, sem SDK, valida por 5 min) para o bucket do Cloudflare R2,
  com `content-type` e `content-length` assinados, chave `stores/{storeId}/{kind}/{uuid}.{ext}` e
  `publicUrl`. O navegador envia o arquivo direto ao bucket e grava `publicUrl` em `logoUrl`/`imageUrl`.
  So JPEG, PNG e WebP ate 2 MB; 30/min por usuario e cota diaria por loja (`MEDIA_UPLOAD_DAILY_MAX_COUNT`,
  `MEDIA_UPLOAD_DAILY_MAX_MB`; 429 `UPLOAD_QUOTA_EXCEEDED`). Variaveis opcionais (`AWS_S3_ENDPOINT_URL`,
  `AWS_STORAGE_BUCKET_NAME`, `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `MEDIA_PUBLIC_BASE_URL`;
  https em prod, todas ou nenhuma): sem elas a rota responde 503 `UPLOAD_UNAVAILABLE`. Com o bucket
  configurado, `logoUrl`/`imageUrl` novos precisam estar sob `{MEDIA_PUBLIC_BASE_URL}/stores/{storeId}/`.
  O bucket precisa de CORS liberando `PUT` com `Content-Type` a partir da origem do front.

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
`DJANGO_ALLOWED_HOSTS`, `ADMIN_URL`, `DATABASE_URL`, `RESEND_API_KEY`, `DEFAULT_FROM_EMAIL`,
`FRONTEND_URL`, `MERCADOPAGO_ACCESS_TOKEN`, `MERCADOPAGO_WEBHOOK_SECRET` e
`MERCADOPAGO_NOTIFICATION_URL` (https) são obrigatórias. Use token de teste do Mercado Pago em staging.

Cron: um segundo serviço na Railway com a mesma imagem e as mesmas variáveis, apontando para
`railway.cron.json` (comando `python manage.py run_scheduled_jobs`, agenda `*/5 * * * *` em UTC, sem
restart). No painel do Mercado Pago, configure a URL do webhook (igual a `MERCADOPAGO_NOTIFICATION_URL`)
e copie o *signing secret* para `MERCADOPAGO_WEBHOOK_SECRET`.

## Proximos passos

Ver [`docs/pendencias.md`](docs/pendencias.md).
