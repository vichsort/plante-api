# TODO — PlantE API

O que falta fazer. O histórico está no git e nos PRs; as regras, no `ARCHITECTURE.md` e nos
READMEs dos módulos; o passo a passo do servidor, em `docs/deployment.md`; as decisões de produto
e as ideias descartadas, em `docs/decisions/`.

Cada item diz se é **problema** (algo quebrado, faltando ou arriscado, que precisa ser resolvido) ou
**recomendação** (melhora a segurança, a credibilidade ou o alcance, mas o projeto funciona sem).

Contexto: primeiro num servidor caseiro (PC antigo), API usada pelo site pessoal com captcha,
pouquíssimas requisições por mês; AWS no futuro; possível projeto de pesquisa para a Latinoware.

## 1. Antes de publicar no site

### Problemas

- [ ] **CORS ausente.** A API não tem `CORSMiddleware`. Se o site chamar a API pelo navegador a
  partir de outra origem (ex.: `planteai.org` → `api.planteai.org`), o navegador bloqueia toda
  requisição, inclusive o cadastro. Duas saídas:
  - `CORSMiddleware` com a origem do site numa variável (ex.: `CORS_ORIGINS`), sem `*` (o token
    vai no header `Authorization`, então não precisa de `allow_credentials`);
  - ou servir site e API sob o mesmo domínio pelo proxy (ex.: `planteai.org/api/*`), sem CORS.
- [ ] **Versão:** `pyproject.toml` está em `0.1.3` e o OpenAPI em `0.0.0` (`src/main.py`). Subir
  para `0.2.0` no release, de preferência lendo a versão do pacote em vez de repetir o número.
- [ ] **Docker sem permissão de escrita:** a imagem roda como `plante`, que não escreve em `/app`.
  Quebra o armazenamento local (`/app/data/images`) e o arquivo de agenda do beat
  (`celerybeat-schedule`, no diretório de trabalho). Volume com o dono certo e `--schedule`
  apontando para uma pasta gravável.
- [ ] **Migrations em produção:** nada roda `alembic upgrade head`. Um passo do deploy ou um serviço
  de uma vez só no compose, antes da API subir.
- [ ] **Logs sem configuração:** `structlog.configure` nunca é chamado, então os logs saem no
  formato padrão (texto, não JSON) e sem filtro de nível. Configurar na composição (API e workers),
  JSON em produção. Sem isso, os logs de que o código depende (`provider.misconfigured`,
  `quota.refund_failed`, `account.photos_not_deleted`…) ficam difíceis de achar.
- [ ] **Proxy reverso** (Caddy/nginx ou o Tunnel):
  - limite do corpo (~16 MB): a API recusa foto acima de 15 MB, mas só depois de o Starlette gravar
    o corpo inteiro em disco; só o proxy corta antes;
  - `/health/*` só na rede interna;
  - `FORWARDED_ALLOW_IPS` com o IP do proxy (ou do `cloudflared`). Errado, o rate limit vê todo
    mundo com o IP do proxy, e um usuário bloqueia todos.
- [ ] **Backup:** nada copia o banco nem a pasta de imagens. Ali tem dado pessoal (e-mails, fotos) e
  o dataset de treino inteiro; um disco do PC velho que morre leva tudo. Backup diário do
  `pg_dump` e da pasta, para fora da máquina.
- [ ] **Validar com as chaves reais:**
  - testes de contrato (`docs/development.md`, ~2 créditos do Kindwise);
  - um `/identify` real com o armazenamento escolhido, incluindo a cópia de treino e abrir o
    `image_url` devolvido;
  - a `main` (`v0.1.x`) lê a chave do Kindwise de `PLANT_ID_API_KEY`; a `develop` lê
    `KINDWISE_API_KEY` (com `PLANT_ID_API_KEY` como nome antigo).
- [ ] **Configuração ainda não decidida** (passo a passo em `docs/deployment.md`):
  - armazenamento: `local` ou R2;
  - e-mail: publicar sem provedor (`EMAIL_VERIFICATION_REQUIRED=false`) ou ligar um (Resend,
    Brevo). Sem e-mail não existe "esqueci a senha": quem esquecer perde a conta;
  - captcha: criar o widget do Turnstile;
  - termos: escrever o texto e publicar no site (posso rascunhar para revisão);
  - créditos do Kindwise: a chave tem 10 identificações por mês. Comprar créditos (menor pacote
    ~€50 / 1000) e escolher `PROVIDER_DAILY_LIMIT` de acordo.
- [ ] **Release `v0.2.0`** (`develop` → `main`): ok do usuário de que está "redondinho".

### Recomendações

- [ ] **Teto de gasto nos próprios provedores, não só no código.** O `PROVIDER_DAILY_LIMIT` protege
  contra abuso pela API, mas não contra uma chave vazada usada fora dela. Limite mensal no painel do
  Kindwise; cota e alerta de orçamento do Gemini no Google; o PlantNet já tem o limite diário do
  plano gratuito. Com isso, o pior caso tem teto mesmo com chave vazada ou bug.
- [ ] **Cloudflare Tunnel** em vez de abrir porta no roteador: não expõe o IP de casa e já resolve
  o TLS.
- [ ] **Chaves:** `.env` com permissão `600`, dono o usuário do serviço; nunca no git (já está no
  `.gitignore`); uma lista curta de "se vazar, troca": `SECRET_KEY` (derruba todas as sessões e
  links de imagem), Kindwise, PlantNet, Gemini, SMTP, Turnstile.
- [ ] **Servidor caseiro:** máquina dedicada, atualizações automáticas de segurança, SSH só por
  chave, disco criptografado se der (há dado pessoal).
- [ ] **Alerta mínimo:** saber quando a API cai ou o teto diário estoura (ex.: um monitor externo
  no `/health/liveness` e o `PLANTE_4251` nos logs).

## 2. Código

### Problemas

- [ ] **Teste de contrato do health:** o identification tem (`tests/contract/test_providers.py`);
  falta um para a avaliação de saúde do Kindwise.
- [ ] **Dependências sem uso:** `celery-pool-asyncio`, `aiofiles` e `tenacity` (tirar também da
  lista do import-linter).
- [ ] **`is_first_plant=False` fixo** no `PlantIdentifiedEvent` (`identify_plant.py`). Ninguém
  consome o evento hoje; calcular de verdade ou tirar o campo quando as conquistas chegarem.
- [ ] **Imagem de referência `user_confirmed` e a exclusão de conta:** a FK `user_id` é `SET NULL`,
  mas a entidade exige `user_id` nesse tipo; excluir a conta deixaria uma linha que quebra ao ser
  lida. Hoje nada cria `user_confirmed`. Decidir antes de criar (apagar junto, ou anonimizar e
  relaxar a regra).

### Recomendações

- [ ] **Inglês em tudo** até a `v1.0.0`: os docs já estão; faltam comentários e docstrings. Aos
  poucos, texto novo já sai em inglês.
- [ ] **Análise profunda pela metade** (decidir depois da `v0.2.0`):
  `ISpeciesEnricher.enrich_nutritional`, `PlantNutritional` (e o repositório) e
  `IHealthEnricher.analyze_disease` existem sem uso. Sugestão: tirar a parte nutricional/medicinal.
  Se a feature entrar (rota, use case no módulo da tela, cobrança), regra proposta:
  `PlantSpecies.apply_enrichment` só preenche campos vazios (o Gemini nunca sobrescreve dado dos
  provedores); nomes populares unidos, provedores primeiro; falha → `FAILED` e sem cobrança.
- [ ] **Conquistas:** regra de concessão (consumir os eventos que hoje ninguém consome).

## 3. Dataset e provedores

O plano inteiro (fontes de rótulo, termos, engine, exportação e etapas do modelo) está em
`docs/dataset-and-model.md`; aqui ficam só as tarefas. Hoje o repositório só **coleta**: não há
exportação, engine nem código de treino.

### Problemas

- [ ] **Não se sabe se o dataset pode usar as respostas do Kindwise como rótulo.** O T&C 17.3.3
  proíbe usar o serviço para desenvolver um sistema "baseado no mesmo princípio". Se a resposta for
  não, o rótulo muda de base (feedback dos usuários, PlantNet, fontes abertas). Esta é a pergunta
  central do e-mail; as imagens similares são secundárias.
- [ ] **Antes de mandar os e-mails** (`docs/decisions/provider-emails.md`): e-mail do projeto
  (ex.: contato@planteai.org) e página "Sobre" no site.

### Recomendações

- [ ] **Mandar os dois e-mails** (custo: uma hora). No Kindwise, além do 17.3.3, perguntar por
  programa acadêmico ou sem fins lucrativos com créditos, hoje o maior gargalo. O PlantNet é um
  consórcio de pesquisa, mais alinhado a um dataset aberto.
- [ ] **Modelo próprio, depois de o site estar no ar** (etapas na seção "Model roadmap" do doc):
  1. conjunto de avaliação: ~30 espécies comuns em casas brasileiras, ~10 fotos reais de cada,
     rótulo conferido à mão;
  2. testar modelos abertos já publicados (pesos do Pl@ntNet-300K, BioCLIP), sem treinar;
  3. fine-tuning só se o passo 2 não bastar;
  4. se acertar tanto quanto um serviço comercial, entra como terceiro provedor no consenso.
- [ ] **Engine de confiança do rótulo e exportação**, depois das respostas dos provedores:
  1. guardar URL + licença de cada imagem de referência, por sugestão, nos sinais da amostra (hoje
     a licença é descartada e só a sugestão vencedora é guardada);
  2. v1: engine (só identificação, regras da tabela, N = 10), exportação versionada e relatório;
  3. quando houver ~200 amostras: página de revisão do conjunto de referência.

## 4. Credibilidade e alcance

Diagnóstico (2026-12-01): o repositório tem 0 estrelas, 0 forks e uma issue, aberta pelo autor.
Não é falta de qualidade, é falta de visibilidade: ninguém acha o projeto, e só o backend, sem nada
no ar, não deixa ninguém usar. Quem contribui quase sempre usou antes.

### Problemas

- [ ] **GitHub sem apresentação:** a descrição está em português ("PlantE - Mais que no solo!
  (v1)"), sem tópicos e sem link para o site. Descrição curta em inglês, tópicos
  (`plant-identification`, `fastapi`, `open-dataset`, `privacy`, `brazil`…) e o `planteai.org` como
  homepage.
- [ ] **Nada no ar para experimentar:** publicar no site (seção 1) é o que destrava o resto.

### Recomendações

- [ ] **Contar a história certa:** o diferencial não é identificar plantas (outros apps já fazem,
  e aqui é uma camada sobre Kindwise e PlantNet); é o **dataset aberto e anônimo de plantas
  domésticas brasileiras** e a engine de confiança do rótulo. A página "Sobre" e o README dizem
  isso.
- [ ] **Página de transparência** (doações entram, custos saem, a meta coletiva), como em
  `docs/decisions/funding-and-quota.md`.
- [ ] **Portas de entrada para contribuir:** 3 ou 4 issues `good first issue` bem descritas (ex.:
  teste de contrato do health, configurar o structlog, tirar as dependências sem uso) e um
  `CONTRIBUTING.md` curto apontando para `docs/development.md` e o `ARCHITECTURE.md`.
- [ ] **Divulgar o desenho:** um post sobre o dataset anônimo por construção (separação na
  gravação, o que nunca entra, modelo de ameaça) em Python Brasil, dev.to ou similar; proposta de
  palestra na Latinoware.
- [ ] **Escopo:** o projeto já tem infraestrutura de sobra para o número de usuários. Até o
  primeiro uso real, priorizar o que leva ao ar (seção 1) sobre polimento interno.
