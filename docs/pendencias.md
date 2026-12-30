# Pendencias

Legenda: `[ ]` pendente · `[x]` concluido

## Decisoes adiadas

- [ ] **`Pizza.available` na criacao do pedido:** manter sem checar (comportamento do sistema anterior)
  ou passar a checar. Recomendacao: checar. Decidir antes de implementar o service de pedido.

## Infra e operacao

- [ ] Criar o projeto na Railway (web + Postgres) e validar `/healthz` em staging; o deploy fica para
  quando houver catalogo e rotas publicas para testar.
- [ ] Validar `docker build` (Docker nao estava disponivel na maquina de desenvolvimento) e o `railway.json`.
- [ ] Escolher o modelo de CD: Railway aguardando os checks do GitHub, ou `railway up` num job apos o CI.
- [ ] GitHub: ativar secret scanning e push protection; proteger a `main` exigindo o CI verde.
- [ ] Decidir se `/api/docs/`, `/api/schema/` e `/api/redoc/` ficam publicos em producao.
- [ ] Swagger/Redoc carregam JS de CDN; avaliar `drf-spectacular-sidecar`.
- [ ] Dockerfile de um estagio so; avaliar multi-stage e fixar actions do CI por SHA.
- [ ] Dependabot: avaliar os PRs de actions (checkout, setup-python, setup-uv) conforme o CI.

## Services da F1 (deixados de fora dos models de proposito)

- [ ] `MpWebhookEvent`: dedupe por `(request_id, data_id)`; decidir entre constraint unica e checagem no service.
- [ ] `Invoice.payment_id_mp`: unicidade parcial (`WHERE payment_id_mp IS NOT NULL`).
- [ ] Consistencia de loja `Invoice.store == Invoice.subscription.store` (validar no service).
- [ ] Integridade loja x categoria/pizza/tamanho/sabor e vinculos M2M de complemento: validar nos services.
- [ ] Fluxo de excluir conta / LGPD: `Store` e protegida por `Order` e `Invoice`; exige service que
  anonimiza/arquiva (ver `anonymize_customers`, F6).
- [ ] Atualizacoes em massa de `Order`: usar `touch_update()` ou `save()` para o feed de polling enxergar a mudanca.
- [ ] `name_key` so e preenchido no `save()`; services nao devem usar `bulk_create`/`update` sem preenche-lo.
- [ ] Indices duplicados com o indice automatico de FK (`ix_product_store`, etc.): manter ou remover.

## Auth e seguranca (F0)

- [ ] Lookup de e-mail com `iexact` vs constraint `Lower()`: normalizar o e-mail em minusculas no `save()`
  e usar lookup exato.
- [ ] Testes ainda ausentes: 405/403/415/406, preflight CORS, parser camelCase de entrada,
  `createcachetable` com `DatabaseCache` real, `/healthz` com outro `Host`, request-id em respostas 500.
- [ ] Teste de migracao reversa (`migrate zero`) no CI.
- [ ] Gunicorn sem log de acesso; revisar observabilidade na F6.

## Documentacao

- [ ] Estrutura `docs/adr` e `docs/api.md`; README de portfolio (diagrama, decisoes, demo).
