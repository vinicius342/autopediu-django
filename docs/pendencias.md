# Pendencias

Legenda: `[ ]` pendente · `[x]` concluido

## Decisoes adiadas

- [ ] **`Pizza.available` na criacao do pedido:** manter sem checar (comportamento do sistema anterior)
  ou passar a checar. Recomendacao: checar. Decidir antes de implementar o service de pedido.

## Rotas da loja (F1, etapa 1)

- [ ] `payment_methods` e gravado em snake_case (`pix_data`, `key_type`, `value_type`), pois passa pelo parser
  camelCase; a API devolve camelCase. A importacao de dados do Firestore deve converter as chaves.
- [ ] `adjustment.value` e `float` sem unidade definida (percentual ou reais, conforme `value_type`); como o
  ajuste nao e aplicado ao total (D15), nada converte para centavos. Definir se o ajuste voltar a valer.
- [ ] `PUT /store` aceita so campos de perfil e `closedForToday`; horarios e pausas tem rotas proprias. O front
  (F5) precisa chamar as tres rotas onde hoje usa um unico upsert.
- [ ] `PUT /store` com campos de texto ausentes limpa o valor (semantica do upsert legado). Revisar se o front
  passara a enviar so o que mudou.
- [ ] Limites escolhidos (nao vinham da spec): 100 faixas de horario, 200 pausas, 200 cidades, 500 bairros por
  cidade, entrega ate 10.000 min e R$ 100.000,00 de taxa. Ajustar se o negocio pedir.
- [ ] Corrida na criacao do slug: `generate_public_slug` consulta antes de gravar; o `register_owner` (F2) deve
  tratar `IntegrityError` do UNIQUE com nova tentativa.
- [ ] **Limite de corpo (M2):** o Django limita o corpo a 2,5 MB (`DATA_UPLOAD_MAX_MEMORY_SIZE`), e 200
  cidades x 500 bairros pode passar disso (estouro vira 400). Decidir se reduz os limites de itens ou sobe o
  limite de corpo so para `PUT /store/delivery-area`.
- [ ] **`max_length` em `ListSerializer` (M3):** os stubs do DRF nao aceitam `max_length` em `many=True`; os
  limites de itens sao checados em `validate_<campo>`. Trocar por `max_length` nativo se os stubs passarem a
  suportar.
- [ ] **`PUT /store` sem `logoUrl` zera o logo (M5):** semantica de upsert legado. Revisar quando existir upload
  de imagem (D3), provavelmente passando o logo a ter rota propria ou a ser mantido quando ausente.
- [ ] **Throttle especifico nas rotas privadas (M8):** hoje valem so `user` (300/min) e `anon`. Avaliar escopos
  proprios para escritas (`PUT`) do painel.
- [ ] `closedForToday` no futuro e devolvido tal como gravado; nao ha job que o limpe depois de vencido (a regra
  de loja aberta ja ignora `resumeAt` passado).
- [ ] `categoria.available_days` (catalogo, F3): `is_category_available_now` aceita `time_ranges` e `timeRanges`;
  fixar uma so convencao quando o serializer de categoria for escrito.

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

## Catálogo

- [ ] D7 (adiada): `pizzas.available` continua sem checagem no pedido; decidir antes da F3.
- [x] Contrato único de `DELETE`/unlink (catálogo E complementos): `200 {ok: true, data: true}` (o front faz
  `return true`), OpenAPI com `200` booleano. Sem `message` no topo, como prevê a seção 5: o renderer do
  envelope não suporta campos extras no sucesso; ajuste no `core` se o front exigir.
- [x] Parser camelCase: `JSON_CAMEL_CASE = {"JSON_UNDERSCOREIZE": {"no_underscore_before_number": True}}`
  (setting top-level em `config/settings/base.py`) deixa de inserir `_` entre letra e dígito (`address1`
  fica `address1`; UUID minúsculo como chave de dict não é alterado). UUID em MAIÚSCULAS ainda ganha `_`
  entre minúscula/dígito e maiúscula: `pricesBySizeId` mantém o `replace("_", "")` como rede de segurança.
  Qualquer campo futuro com dígito no nome deve ser declarado sem `_` antes do número.
- [ ] Upload de imagem (`imageUrl` aceita só URL http/https hoje).
- [x] `GET /public/stores/{storeId}/menu` agregado (catalog). Devolve itens com `available=false` (o cliente
  filtra, como nas rotas públicas avulsas). Queries: 17 fixas (18 se a loja tem cidades de entrega, pois os
  bairros são uma query extra), fora as do throttle; NÃO variam com o volume de produtos/pizzas/complementos.
  Os vínculos de complemento só carregam alvos da mesma loja. `GET /public/stores/{id}/complements` também usa
  o serializer público (sem `createdAt/updatedAt`).
- [ ] `/menu`: sem cache HTTP (ETag/`Cache-Control`); avaliar quando o tráfego do autoatendimento crescer.
- [ ] Sem paginação nas listas do painel e públicas (comportamento atual); limitar se o catálogo crescer.
- [ ] PATCH com corpo sem nenhum campo válido responde 400 ("Nenhum campo válido para atualizar.").
- [ ] Categoria `"---"` (padrão do front para produtos sem categoria) deixa de ser necessária com
  `?withProducts=true`; remover no front na migração.

## Complementos

- [ ] Update com `options` apaga e recria todas as opcoes (preserva os `id` enviados que ja eram do
  complemento; id desconhecido ou de outro complemento e ignorado e gera id novo). Se o front precisar
  de edicao parcial de opcao individual, avaliar `PATCH /complements/{id}/options/{optionId}`.
- [ ] Nomes de opcao sao gravados sem espacos nas pontas (o legado gravava o texto cru); a chave
  de unicidade continua NFC+strip+lower.
- [ ] Rota publica `GET /public/stores/{id}/complements` mantem o comportamento legado: devolve tambem
  complementos com `available=false` (o pedido rejeita depois). Avaliar filtrar so disponiveis (afeta o front).
- [ ] Rota publica exige EXATAMENTE um filtro (productId, categoryId ou pizzaId); o front que hoje une
  produto+categoria faz duas chamadas. Avaliar um filtro combinado `productId`+`categoryId` (uniao) ou usar `/menu`.
- [x] Todos os `DELETE`/unlink (categoria, pizza, complemento e os dois unlink) respondem
  `200 {ok:true,data:true}` e os de complemento/vinculo sao idempotentes.
- [ ] Limites escolhidos (nao vindos da spec): 50 opcoes, 200 vinculos por tipo, nome 120, descricao 2000,
  preco de opcao <= 10.000.000 centavos, min/max 0..999.
- [ ] Integracao F3: `apps.catalog.services.complement_rules.price_complements` levanta
  `ComplementSelectionError` (mensagem pronta para o cliente); o service de pedido traduz para 400 ORDER_INVALID.
  O porte de `PRICE_CHANGED`/fingerprint de complementos fica na F3.
- [ ] Vinculo M2M de outra loja e validado no service (400 `COMPLEMENT_INVALID`); nao ha FK composta no banco.
- [ ] Integracao F3 (cache por item): `price_complements` faz uma consulta de complementos aplicaveis por item.
  O service de pedido deve chamar `precheck_complements(raw)` (publico, sem banco) para TODOS os itens antes de
  qualquer leitura e carregar os complementos em lote (um cache por pedido, como o `createDocLoader` do TS).
- [ ] `_number` (quantidade como string) segue o `Number()` do JS para decimais, notacao cientifica,
  `"Infinity"` e os espacos do ECMAScript; DIVERGE de proposito em hexadecimal/binario/octal (`"0x10"`,
  `"0b1"`, `"0o7"`, aceitos pelo `Number()`) e digitos nao-ASCII, tratados como nao numericos (o item e
  ignorado como nao selecionado). Se o front legado depender disso, alinhar.
- [ ] Corrida residual: `unlink_*` concorrente com PATCH do mesmo complemento nao e serializada (o efeito e o
  mesmo de qualquer ordem). DELETE de complemento durante PATCH: o PATCH recebe 404.
- [ ] Front (F5): `DELETE` de recurso ja apagado (categoria, produto, pizza, tamanho, sabor, complemento) pode
  responder 404 (ex.: dois cliques ou duas abas); o front deve tratar 404 no DELETE como sucesso. Os
  `unlink_*` e `delete_category`/`delete_pizza` ja sao idempotentes (200 true).
- [ ] Concorrencia `delete_pizza` x `create_size`/`create_flavor` (ambos travam a pizza) ainda sem teste
  proprio; so ha teste de `delete_pizza` x vinculo de complemento (nova tentativa na violacao de FK).
  `delete_product`/`delete_category`/`delete_size`/`delete_flavor` NAO tem a nova tentativa: um vinculo de
  complemento criado durante o delete pode dar 500 raro. Replicar o padrao de `delete_pizza` se importar.
- [ ] Serializers da loja (`apps/stores/api/serializers.py`) agora sao estritos (sem coercao: `"5"`, `5.0` e
  `true` dao 400 em campos numericos/texto/booleanos); `logoUrl` (URLField) e datas seguem com o parse padrao.
