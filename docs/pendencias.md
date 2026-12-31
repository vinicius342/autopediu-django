# Pendencias

Legenda: `[ ]` pendente · `[x]` concluido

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
- [x] Corrida na criacao do slug: `register_owner` (F2) trata `IntegrityError` do UNIQUE com ate 3 tentativas
  (id novo + sufixo). Falhar todas desfaz o cadastro (erro 500).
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

- [ ] Criar o servico cron na Railway (mesma imagem/variaveis, config `railway.cron.json`) e validar em
  staging: execucao a cada 5 min, `core_job_run` registrando e `/healthz/jobs` 200. Nao usar `/healthz/jobs`
  como healthcheck do web (responde 503 enquanto o cron nao rodou).

## Services da F1 (deixados de fora dos models de proposito)

- [x] `MpWebhookEvent`: dedupe por `(request_id, data_id)` com UNIQUE parcial (`signature_ok` e `data_id` nao
  vazio) + reserva no service (evento com erro ou travado ha mais de 2 min pode ser retomado) (F4).
- [x] `Invoice.payment_id_mp`: UNIQUE parcial (`WHERE payment_id_mp IS NOT NULL`), substitui o indice simples (F4).
- [x] Consistencia de loja `Invoice.store == Invoice.subscription.store`: `create_invoice` usa sempre a loja da
  assinatura (F4).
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

## Auth e cadastro (F2)

- [x] Rotas `auth/*`, `register_owner` atomico, throttles, e-mail Resend/console, matriz de permissoes.
- [ ] Rotas `auth/me` e `auth/password/change` exigem so usuario autenticado (nao precisam de loja); estao
  na lista `AUTHENTICATED_ROUTES` da matriz de permissoes.
- [x] (F5) `auth/logout` e publica (throttle anon) e revoga pela posse do refresh: funciona com o access
  vencido. Quem tem o refresh ja poderia usa-lo; revoga-lo nao amplia o acesso.
- [ ] `password/change` devolve `{access, refresh}` novos (revoga todas as sessoes e mantem a atual); o front
  (F5) precisa guardar o par devolvido. `password/reset/confirm` tambem revoga todas as sessoes.
- [ ] Reuso de refresh ja rotacionado so responde 401; nao revoga a familia inteira (deteccao de roubo).
  Avaliar na F6 junto com o cookie `httpOnly` (D2).
- [x] `OutstandingToken` cresce a cada login/refresh: a limpeza diaria do `run_scheduled_jobs` apaga os vencidos
  (mesmo efeito do `flushexpiredtokens`) (F4).
- [ ] Reset: o tempo de resposta difere entre e-mail existente (envia) e inexistente (nao envia); ver o
  item de envio sincrono abaixo. Mover para fila/thread se o volume ou o risco justificar.
- [ ] Cadastro revela e-mail ja usado (`EMAIL_IN_USE`, por contrato); a protecao e o throttle de 5/h por IP.
  Nao ha verificacao de e-mail no cadastro.
- [ ] Data do trial usa o fuso da loja (`America/Sao_Paulo`); o sistema anterior usava UTC.
- [ ] Verificar em staging: dominio do remetente no Resend e entrega real do e-mail de reset.
- [ ] **IP real atras do proxy:** `NUM_PROXIES=1` usa o ULTIMO item de `X-Forwarded-For` (coberto por testes
  de contrato). Verificar manualmente em staging na Railway que esse item e o IP do cliente (e, se houver
  Cloudflare na frente, que o numero de proxies passa a ser 2 ou que se usa `CF-Connecting-IP`); se o IP
  estiver errado, todos os clientes dividem o mesmo limite.
- [ ] **Envio sincrono x gunicorn:** o e-mail de reset sai na requisicao (timeout 8 s, connect 3 s, 1 retry
  curto em 429/5xx/timeout = ate ~17 s no pior caso). Confirmar que o `--timeout` do gunicorn comporta isso
  (padrao 30 s); do contrario, mover o envio para fila/thread.
- [ ] Access token continua valido ate 15 min depois de logout, troca/reset de senha ou desativacao da conta
  (so o refresh e revogado). Aceito; reduzir o prazo se o risco crescer.
- [ ] (F5, revisao item 14) Depois de `password/change` ou do reset de senha, o access emitido antes continua
  valendo por ate 15 min (JWT sem estado), mesmo com todos os refresh revogados. Aceito e documentado.
- [ ] (F6) `simplejwt` guarda o refresh em texto puro em `OutstandingToken.token`; avaliar nao armazenar
  (ou armazenar so o `jti`) e limitar o acesso ao admin dessa tabela.
- [ ] (F6) Scrubbing do Sentry: remover `Authorization`, corpos de `auth/*` (senha, refresh, uid/token) e
  querystrings de reset antes de enviar eventos.
- [ ] `AnonRateThrottle` (120/min por IP) e compartilhado entre todas as rotas publicas que o usam (refresh,
  confirmacao de reset, login, cardapio): trafego legitimo atras do mesmo IP (NAT) pode esgotar a cota.
- [ ] Bloqueio de reset por terceiro: qualquer um pode gastar a cota de 3/h de um e-mail, impedindo o dono
  de pedir o link naquela hora; o mesmo vale para o login (20/h por e-mail). Aceito pelo plano.
- [ ] `revoke_all_refresh_tokens` e a rotacao travam a linha do usuario (`select_for_update`); nao ha teste
  de corrida entre elas (so revisao do codigo).

## Documentacao

- [ ] Estrutura `docs/adr` e `docs/api.md`; README de portfolio (diagrama, decisoes, demo).

## Catálogo

- [x] D7 (decidida em 2026-12-30): `Pizza.available=false` desliga a pizza inteira (tamanhos e sabores
  também). Implementada na F3: `create_order` rejeita pizza desligada ("Pizza inexistente ou indisponível.") e
  o cardápio e as rotas públicas de tamanhos/sabores devolvem `available` efetivo (item E pizza); o painel
  continua vendo o valor gravado.
- [x] Contrato único de `DELETE`/unlink (catálogo E complementos): `200 {ok: true, data: true}` (o front faz
  `return true`), OpenAPI com `200` booleano. Sem `message` no topo, como prevê a seção 5: o renderer do
  envelope não suporta campos extras no sucesso; ajuste no `core` se o front exigir.
- [x] Parser camelCase: `JSON_CAMEL_CASE = {"JSON_UNDERSCOREIZE": {"no_underscore_before_number": True}}`
  (setting top-level em `config/settings/base.py`) deixa de inserir `_` entre letra e dígito (`address1`
  fica `address1`; UUID minúsculo como chave de dict não é alterado). UUID em MAIÚSCULAS ainda ganha `_`
  entre minúscula/dígito e maiúscula: `pricesBySizeId` mantém o `replace("_", "")` como rede de segurança.
  Qualquer campo futuro com dígito no nome deve ser declarado sem `_` antes do número.
- [x] Upload de imagem: `POST /uploads/images` devolve URL PUT pre-assinada do R2 (D3); o front envia o
  arquivo direto ao bucket e grava `publicUrl` em `imageUrl`/`logoUrl` (rotas de sempre).
- [ ] Upload: o plano (secao 9) previa upload multipart pelo backend com Pillow (reencode WebP, remocao de
  EXIF, limite de pixels). A F5 seguiu URL pre-assinada (sem passar o arquivo pelo gunicorn); por isso o
  servidor NAO inspeciona o conteudo: confia no `Content-Type`/tamanho assinados e o navegador so renderiza
  a imagem via `<img>` (dominio separado do bucket). Avaliar reencode assincrono se virar problema.
- [ ] **Upload, teste OBRIGATORIO no R2 real antes do deploy (nao verificado):** com uma URL gerada por
  `POST /uploads/images`, fazer `PUT` (1) com `Content-Length` diferente do `size` assinado e (2) com
  `Content-Type` diferente do `contentType` assinado; os dois precisam ser recusados (403
  `SignatureDoesNotMatch`). Se o R2 aceitar, o limite de 2 MB e o tipo deixam de valer e o upload precisa de
  outra garantia (POST policy com `content-length-range` ou validacao depois do envio). Configurar tambem o
  CORS do bucket (`PUT`, header `Content-Type`, origem do front).
- [x] (F5) Cota diaria de upload por loja: `MEDIA_UPLOAD_DAILY_MAX_COUNT` (padrao 100) URLs e
  `MEDIA_UPLOAD_DAILY_MAX_MB` (padrao 100) de bytes declarados por dia no fuso da loja; acima, 429
  `UPLOAD_QUOTA_EXCEEDED` com `Retry-After` ate a meia-noite. Cada URL autorizada fica em `ImageUploadGrant`
  (chave, tipo, tamanho declarado), mesmo que o arquivo nunca seja enviado. A tabela cresce sem limpeza:
  incluir no job diario a remocao de registros antigos (ex.: 30 dias) junto com a limpeza de orfaos abaixo.
- [ ] **Upload, imagens orfas:** cada envio grava uma chave nova e nada e apagado do bucket (troca de imagem,
  produto excluido, URL pedida e nunca gravada no recurso). Escolher antes de crescer: (a) enviar para um
  prefixo `tmp/` com regra de lifecycle do R2 (ex.: expira em 1 dia) e mover/copiar para `stores/...` ao
  gravar no recurso; ou (b) job de limpeza que compara `ImageUploadGrant` antigos com as URLs gravadas em
  `Store.logo_url`/`image_url` e apaga do bucket as nao usadas (e as dos recursos excluidos).
- [x] (F5) `imageUrl`/`logoUrl`: valor novo precisa ser https e, com `MEDIA_PUBLIC_BASE_URL` definido,
  comecar com `{MEDIA_PUBLIC_BASE_URL}/stores/{storeId}/`. Dado legado continua aceito: o valor atual do
  recurso e URLs ja usadas pela propria loja (ex.: imagem migrada do Firebase, duplicacao de produto). As
  imagens legadas continuam no dominio antigo ate uma migracao para o bucket (a CSP do front precisa liberar
  esse dominio em `CSP_IMG_ORIGINS` enquanto isso).
- [x] (F5) Prod exige o R2 completo ou nenhum: configuracao parcial falha no boot.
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
- [ ] `js_number` (quantidade como string) segue o `Number()` do JS para decimais, notacao cientifica,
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

## Clientes e pedidos (F3)

- [x] Rotas publicas `/public/stores/{storeId}/customers[...]` (lookup por telefone, criar, editar, enderecos),
  pedidos publicos (criar, listar por cliente) e painel (`/orders`, `/orders/changes`, `/orders/{id}`).
- [ ] **O telefone e a credencial do cliente publico:** nao ha token. Quem sabe um telefone obtem o
  `customerId` (lookup) e com ele le `.../customers/{id}/addresses` e `.../orders` e cria pedidos em nome
  dele. Risco aceito pelo plano. Mitigacao: lookup, `POST /customers` e `PATCH /customers/{id}` (telefone
  novo) dividem a cota `customer_lookup_phone` (10/min por loja + telefone), alem de `customer_lookup`
  (20/min por IP) e `customer_write` (10/min por IP); pedido: `order_create` 10/min por IP e
  `order_create_phone` 5/min por (loja + cliente, hash HMAC do `customerId`). Opcao futura: mascarar
  dados pessoais em `.../orders` e `.../addresses` (ex.: so rua/bairro) ou exigir um segundo fator.
- [ ] Front (F5): chamar o lookup so com o telefone completo e com debounce (cota de 10/min por telefone).
- [ ] `POST /customers` e find-or-create: 201 quando cria, 200 quando o telefone ja existe na loja (nome
  mantido). Troca de telefone para um ja usado: 409 `CUSTOMER_PHONE_IN_USE`.
- [ ] `customerId` e obrigatorio em todo pedido; a listagem de pedidos do cliente e limitada a 100.
- [ ] Pedido apagado (soft delete) continua segurando a chave de idempotencia; reenviar o mesmo
  `clientRequestId` responde 409 `ORDER_ALREADY_DELETED` (decisao do dono a confirmar; o backend antigo
  devolvia o pedido apagado com 201). O cliente deve gerar um novo `clientRequestId`.
- [ ] Sem limite de quantidade de enderecos por cliente nem de itens por cliente alem dos limites por pedido.
- [ ] `/orders/changes`: `since` exige fuso e no maximo 31 dias de retrocesso (mais antigo: 400; o front
  deve recarregar a lista). A resposta NAO tem limite de linhas nem `hasMore`: um cursor `(updated_at, id)`
  correto com a sobreposicao de 5 s e empates de timestamp ficou fora do escopo; o limite de 31 dias e o
  que contem o tamanho.
- [ ] Sabor sem `PizzaFlavorPrice` para o tamanho: 400 "Sabor indisponivel neste tamanho." (o backend
  antigo contava 0 e vendia de graca). Desvio consciente.
- [ ] Total do pedido acima de 2.147.483.647 centavos (int4): 400. `total` enviado gigante (int/float) vira
  `PRICE_CHANGED`; booleano, texto e nulo sao ignorados.
- [ ] `digest()` dos throttles e HMAC-SHA256 com a `SECRET_KEY`: trocar a chave zera as contagens ativas
  (inofensivo). Nenhuma variavel de ambiente nova.
- [ ] `IntegrityError` residual na gravacao do pedido (sem vencedor da idempotencia) responde 409
  "Conflito ao gravar o pedido" em vez de 500; o cliente pode tentar de novo.
- [ ] Indice parcial `ix_order_store_deleted` (loja, deleted_at) para o feed de removidos.
- [ ] Menores nao tratados: `PATCH` do painel de pedido sem teste de corrida; throttle por IP compartilha
  cota entre clientes atras do mesmo NAT; `CustomerOrderListView` usa a cota anonima geral (120/min) e
  devolve ate 100 pedidos completos (inclui endereco e telefone do pedido).
- [ ] Concorrencia de PATCH/DELETE de pedido tem so a garantia do UPDATE atomico (`touch_update`); sem teste
  de corrida proprio.
- [ ] Throttles publicos dependem de `NUM_PROXIES` correto (ver IP real atras do proxy).

## Billing, Mercado Pago e jobs (F4)

- [x] Rotas `GET /billing`, `GET /billing/invoices[/{id}]` (ETag/304), `POST /billing/invoices/generate`,
  `POST /billing/invoices/{id}/pix`, webhook `POST /webhooks/mercadopago`, `run_scheduled_jobs`,
  `/healthz/jobs`, comandos `generate_billing_invoices` e `expire_pix_invoices`.
- [ ] **VERIFICACAO OBRIGATORIA NO SANDBOX ANTES DO DEPLOY (webhook):**
  1. As notificacoes enviadas para a `notification_url` do PAGAMENTO chegam com `x-signature`? (A doc do MP
     garante a assinatura para a URL configurada no painel de Webhooks; para a `notification_url` por
     pagamento ha relatos de notificacoes no formato IPN sem assinatura.) Sem assinatura, toda notificacao
     vira 403 e nenhuma fatura e aprovada.
  2. Formato IPN `?id=<id>&topic=payment` (sem `data.id`): hoje o id so e lido de `data.id` (query) ou do
     corpo; uma notificacao IPN assinada cairia em "sem payment id".
  3. Retentativas do MP (ha relato de reenvio ~15 min depois) versus a janela de `ts` de 5 min: se o MP
     reaproveita a assinatura/`ts` original na retentativa, ela NUNCA passa. A janela ja e configuravel
     (`MERCADOPAGO_WEBHOOK_TOLERANCE_SECONDS`, padrao 300); aumentar alarga a janela de replay, que e
     mitigada pela dedupe por `(x-request-id, data.id)`.
  Alternativas se (1) ou (2) falharem: usar SO a URL do painel de Webhooks do MP (nao enviar
  `notification_url` no pagamento; deixar `MERCADOPAGO_NOTIFICATION_URL` apontando para a mesma URL e
  remover o envio no payload) ou usar `?source_news=webhooks` na `notification_url` para receber so o
  formato Webhooks (assinado), nunca IPN.
- [ ] Validade do Pix: padrao 30 min (`PIX_EXPIRATION_MINUTES`, opcional), pois a doc do MP sugere minimo de
  30 min para `date_of_expiration` em Pix; confirmar no sandbox (valor minimo aceito e se o MP respeita o
  horario enviado). Um Pix pendente que ainda vale por pelo menos `PIX_REUSE_MIN_REMAINING_MINUTES` (5) e
  reaproveitado em vez de criar outro.
- [ ] **Nao verificado com o Mercado Pago real:** criar Pix no sandbox (formato de `date_of_expiration`,
  metadata devolvida em snake_case com `store_id`, `currency_id` BRL) e webhook sandbox aprovando a fatura
  (formato real de `x-signature`/`x-request-id`). Os testes usam respostas montadas a partir da
  documentacao e do backend anterior.
- [ ] Dedupe/replay usa `(x-request-id, data.id)`. Confirmar no sandbox se o MP repete o `x-request-id` nas
  retentativas; se nao repetir, a dedupe so barra replay, e o processamento continua idempotente (fatura
  travada com `select_for_update`, aprovacao repetida nao muda nada).
- [ ] Conferencia do pagamento antes de qualquer mudanca: `metadata.store_id` igual a loja da fatura
  (obrigatorio; pagamento sem ele e ignorado), `transaction_amount` igual ao valor da fatura e
  `currency_id = BRL`. Divergencia responde 200 `processed:false` e fica no evento (`store_mismatch`,
  `amount_mismatch`, `currency_mismatch`).
- [ ] Desvios conscientes do backend anterior no webhook: resposta no envelope `{ok, data:{processed, ...}}`
  (o MP so olha o status); pagamento inexistente no MP (404) responde 200 ignorado em vez de 500; tipo
  diferente de `payment` e ignorado sem consultar o MP; `ts` ate 5 min no futuro tambem e aceito
  (relogio adiantado).
- [ ] Segundo Pix pago para fatura ja aprovada: mantem o primeiro pagamento e loga
  `mp_webhook_double_payment` (estorno manual). Estorno/chargeback (`refunded`, `charged_back`) de fatura
  aprovada e ignorado como notificacao antiga (comportamento herdado); avaliar reabrir a fatura.
- [ ] Throttle do webhook (120/min por IP, escopo `mp_webhook`) foi adicionado alem do plano (que previa
  sem throttle); o MP envia de poucos IPs.
- [x] Requisicoes recusadas (assinatura invalida/ausente/expirada, segredo ausente) NAO gravam uma linha por
  requisicao: contagem por janela de 5 min no cache, UMA linha de `MpWebhookEvent` por janela e motivo (a
  primeira) e log `mp_webhook_rejected` amostrado (1a, 2a, 4a, 8a... recusa da janela, com
  `count_in_window`). A contagem e aproximada (`DatabaseCache.incr` nao e atomico).
- [x] Criar Pix NAO segura lock nem transacao durante o HTTP ao MP: transacao curta para validar/ler, chamada
  fora de transacao e nova transacao curta que so grava se a fatura continua elegivel (aprovada no meio:
  409 e nada e sobrescrito; Pix valido gravado por outro clique no meio: devolve esse). O Pix criado e nao
  gravado fica orfao no MP e expira sozinho.
- [ ] Pior caso aproximado do POST de Pix: 2 x (3 s connect + 8 s read) + 0,3 s ~ 22 s (antes, com read de
  10 s, ~26 s, e nao ~20 s como estava escrito), dentro do `--timeout 30` do gunicorn, mas ocupa o worker.
  O webhook usa `SET LOCAL lock_timeout = '5s'` ao travar a fatura (estouro vira 500 e o MP reenvia).
  Throttle `pix_create` 10/min por usuario. MP fora do ar: 502 `MP_UNAVAILABLE`; 4xx do MP: 502
  `MP_REJECTED` (log com `error` e os `code` de `cause`, sem mensagem/descricao, que podem ecoar dados do
  pagador).
- [ ] Dois cliques simultaneos sem Pix valido podem criar dois pagamentos no MP (a fase 1 nao reserva nada);
  so um e gravado na fatura e o outro expira. Se isso incomodar, reservar a criacao (ex.: marca na fatura).
- [ ] Mensagens herdadas mantidas por paridade ("Billing nao encontrado para o restaurante.", "Conta em
  periodo de teste ate AAAA-MM-DD." etc.); "Fatura (billingInvoice) nao encontrada." virou "Fatura nao
  encontrada." e o erro do SDK nao vaza mais (502 generico).
- [ ] Front (F5): rotas novas; valores em centavos (`price`, `amount`); `paymentIdMP` mantido;
  `GET /billing` sem assinatura responde 404 (antes `data: null`); `POST /billing/invoices/generate`
  responde 201/200 com `invoiceId`; nao enviar `notificationUrl`; `payerEmail` opcional; resposta do Pix
  so em `data` (sem campos na raiz nem `message`); polling da fatura com `If-None-Match`.
- [x] Job diario com erro em algumas lojas termina `partial` (status novo de `core_job_run`): as lojas com
  falha ficam em `stats.failed_subscriptions` (ate 50) e o job NAO e retentado no mesmo dia; no dia
  seguinte elas sao tentadas de novo (o ciclo delas nao avancou). Falha do job inteiro (excecao) fica
  `error` e e retentada ate 6 vezes por dia (~30 min), depois desiste ate o dia seguinte. O comando sai
  != 0 em `partial` e `error`. `/healthz/jobs`: `partial` conta como execucao feita (`healthy`), mas o
  job fica `degraded: true` e o topo `status: "degraded"` com HTTP 200; `error` sem sucesso no dia fica
  503 (`stale`) apos a folga. Erro numa loja desfaz tambem o fim do trial dela (o backend anterior gravava
  o fim do trial mesmo se a fatura falhasse).
- [ ] `core_job_run` do job de 5 min: ~288 linhas/dia (~26 mil em 90 dias, removidas pela limpeza diaria).
- [ ] Fatura `rejected` (Pix expirado) continua bloqueando a loja apos 15 dias do vencimento original; o
  vencimento nao e renovado ao gerar outro Pix (herdado). D14 mantido: sem cobranca retroativa nem
  renovacao automatica.
- [ ] `/healthz/jobs` e publico (so nomes dos jobs, status e horarios); decidir junto com a exposicao de
  `/api/docs/` em producao. Resposta em cache por 30 s, throttle de 60/min por IP (`healthz`) e indice
  `(job_name, status, finished_at)` em `core_job_run`.
- [ ] Webhook: 404 do MP ao consultar o pagamento e tratado como definitivo (evento `processed`,
  `payment_not_found`, 200). Se o 404 for transitorio (ex.: pagamento recem-criado ainda nao propagado ou
  token de outro ambiente), a notificacao se perde; avaliar marcar como nao processado para a retentativa
  do MP retomar.
- [ ] Estorno/chargeback (`refunded`, `charged_back`, `cancelled` apos aprovado) sao ignorados como
  notificacao antiga: a fatura continua `approved` e a loja nao volta a dever. Definir a regra de negocio
  (reabrir a fatura? bloquear?).
- [x] `generate_billing_invoices` avulso so abre a transacao externa com `--dry-run`; no modo normal cada
  assinatura tem a propria transacao (como no cron).

## Front integrado e polling (F5)

- [ ] (Revisao item 11) Sem nenhuma aba do painel visivel, o polling de pedidos cai para 30 s: o alerta de
  pedido novo pode atrasar ate 30 s, contra a meta de 5 s da F5 (com alguma aba visivel, a aba lider usa 5 s).
- [ ] (Revisao item 11) Com varias abas do painel abertas, a impressao automatica (e o som) se repete em cada
  aba, como ja acontecia antes da migracao; a aba lider so centraliza a consulta, nao o alerta.
