# Estado do projeto

**Atualizado:** 2026-12-08 (America/Sao_Paulo)
**Repositório:** [matheus152523/ai-video-studio](https://github.com/matheus152523/ai-video-studio)
**Main:** `5dddea3969ee3111cc99c590bc92fce8f3317b77` — base conhecida após PR #14.
**PR #23:** integração Creator Alpha, branch base de trabalho; HEAD conhecido `d6d6199464f0d9cfd7ac116f9a38c7d8586322ec`.
**PR #25:** [Reprodutibilidade e estabilidade Creator Alpha](https://github.com/matheus152523/ai-video-studio/pull/25), branch `codex/creator-alpha-stability-locks`, aberta, sem merge. HEAD verificado: `027c313f8db1db20d51a1a3cafb9ee399ec8fecf`.
**Estado:** desenvolvimento ativo; sem release público.

## Integração atual — PRs #24 e #25

Branch independente: `codex/creator-alpha-integrated-validation`, criada a partir do HEAD `d6d6199464f0d9cfd7ac116f9a38c7d8586322ec` do PR #23. Reúne o E2E Tauri/WebView2 do PR #24 (`397b33f442f8401223af26703bb470b9d1b59fae`) e os lockfiles/cache/benchmark do PR #25 (`027c313f8db1db20d51a1a3cafb9ee399ec8fecf`). Nenhuma alteração foi feita em `main`. O [PR #26](https://github.com/matheus152523/ai-video-studio/pull/26) está aberto para revisão contra `codex/creator-alpha-integration`; a CI do HEAD final do PR precisa ser confirmada antes de declarar aprovação.

A integração preserva a correção CORS para respostas de autenticação, o middleware de autenticação local, o teste E2E Windows, os locks Python/npm/Cargo, cache e cancelamento Faster Whisper e o benchmark visual obrigatório. O conflito no SBOM foi resolvido mantendo os pins por arquivo (`.nvmrc`, `.python-version`, `rust-toolchain.toml`), o audit do lock E2E e a instalação Python com hashes. O E2E agora usa os mesmos pins Node/Python/Rust do restante da CI.

Validação local no checkout Windows: API **172 passed, 4 skipped**; desktop `npm run build` aprovado e `npm test` **31 passed**; `npm ci` do app e do pacote E2E aprovados; `npm audit` do app e E2E encontrou **0 vulnerabilidades**; os workflows Quality, SBOM e assinatura carregaram como YAML válido. Não foi repetido o E2E real local nesta integração; a execução Windows do PR #24 passou e o novo PR deve repeti-la no SHA integrado.

CI dos PRs de origem, apenas como contexto: no PR #24, Quality run [48132317078](https://github.com/matheus152523/ai-video-studio/actions/runs/48132317078) passou API, E2E Windows, desktop e empacotamento Windows/Linux; `desktop-shell-macos` e `Visual analysis (macos-15)` foram cancelados. A API de logs respondeu 404 para ambos, sem causa observável; não são classificados como falhas funcionais. No PR #25, SBOM/Agent Context Packs passaram; Quality run [48135437611](https://github.com/matheus152523/ai-video-studio/actions/runs/48135437611) passou builds Windows/macOS/Linux, API e análise visual Windows, mas `Visual analysis (macos-15)` ainda aparecia enfileirado na última consulta. Esses resultados não substituem a CI da nova branch.

Após publicar o PR independente, registrar o SHA final e confirmar todos os checks desse mesmo SHA, incluindo análise visual macOS. Não declarar a CI completa enquanto algum job estiver em execução, cancelado ou na fila.

## Escopo do PR #25

O PR #25 está empilhado sobre o PR #23 e não altera `main`. Ele fixa runtimes, versiona lockfiles de Python/npm/Cargo, torna a geração do SBOM reproduzível, adiciona auditoria de licenças e vulnerabilidades, ajusta a etapa de assinatura Windows para separar build sem credenciais da assinatura protegida, melhora instruções de instalação e adiciona cache com expiração para o modelo Faster Whisper.

Arquivos centrais incluem `.nvmrc`, `rust-toolchain.toml`, `services/api/.python-version`, `services/api/uv.lock`, exports pip com hashes, `apps/desktop/package-lock.json`, `apps/desktop/src-tauri/Cargo.lock`, workflows de CI/SBOM/assinatura, `services/api/app/transcription.py`, testes de cache e `docs/installation.md`.

## CI e artefatos

No HEAD `8d81fc14c612737c7135ca90c097587bde1efa3d`, estão em fila e ainda sem conclusão:

- Quality run [48112942113](https://github.com/matheus152523/ai-video-studio/actions/runs/48112942113), sete jobs.
- SBOM run [48112942173](https://github.com/matheus152523/ai-video-studio/actions/runs/48112942173).
- Agent Context Packs run [48112942444](https://github.com/matheus152523/ai-video-studio/actions/runs/48112942444).

Esses checks são anteriores à atualização documental atual; confirmar novas execuções no HEAD resultante antes de declarar a validação concluída. Execuções anteriores em outros SHAs não representam o HEAD deste PR. Não há resultado CI final registrado nesta atualização. O fluxo de assinatura protegida não foi executado com certificado/segredos reais; nenhum instalador assinado ou release foi produzido por esta tarefa.

O workflow SBOM deve arquivar lockfiles, relatórios de auditoria, SBOM, versões de ferramentas e manifesto com hashes coerentes. O CycloneDX pode conter componentes sem metadados de licença upstream; o relatório suplementar de licenças precisa concluir na CI antes de registrar seus totais finais.

## Transcrição, recursos e Issue #10

O trabalho recebido de DeepSeek não estava disponível para aplicação. Foi implementado um cache local conservador do modelo Faster Whisper: uma instância reutilizada sob o lock de inferência, chaveada pelo diretório/model files e com expiração por inatividade, liberando referência e solicitando coleta de lixo. Foram adicionados testes para reutilização, invalidação por alteração dos pesos e expiração. A inferência segue no modo CPU/int8 existente e com limite de threads existente.

Ainda não há benchmark real no Ryzen 7 5800X/GTX 1660/16 GB. Nenhum ganho de RAM, CPU ou GPU deve ser afirmado. GPU não foi habilitada nem validada; impacto do temporizador/expiração e recuperação sob uso prolongado dependem dos testes CI e validação manual.

## Segurança e distribuição

A compilação do candidato Windows foi separada das etapas que usam o ambiente protegido de assinatura. Isso não torna um binário sem assinatura confiável pelo SmartScreen. Nenhuma proteção do Windows foi desativada, nenhum certificado foi comprado/criado e nenhuma aplicação foi enviada a programas externos. Alternativas gratuitas dependem de elegibilidade ou distribuição por canal oficial, sem aceitação ou reputação garantidas: [opções de assinatura Microsoft](https://learn.microsoft.com/windows/apps/package-and-deploy/code-signing-options) e [SignPath Foundation](https://signpath.org/).

As instruções [installation.md](installation.md) explicam runtimes fixos, instalação via locks e verificação SHA-256 do instalador contra o manifesto. Hash confirma integridade em relação ao manifesto obtido; não prova autoria se o próprio manifesto não vier de canal confiável.

## Creator Alpha e validação pendente

O fluxo existente tem cobertura automatizada sintética para importação, transcrição simulada, ranking determinístico sem Ollama, preview/limites temporais e exportação MP4. Isso não substitui uma sessão manual da interface com Faster Whisper e mídia do usuário. FFmpeg/ffprobe e pesos locais continuam necessários para os recursos de mídia/transcrição.

- Copilot mantém a responsabilidade pelos testes E2E de Tauri/WebView2 conforme Issue #11; este trabalho não duplica essa suíte.
- Restam validação manual do instalador em Windows limpo, fluxo de ponta a ponta com mídia autorizada, reprodução/GUI e observação de recursos em hardware de referência.
- Dependências, licenças e vulnerabilidades devem ser reportadas a partir dos checks do SHA final, sem extrapolar relatórios de outros commits.
- PR #25 permanece aberto para revisão; não foi feito merge nem release.

## Próxima tarefa exata

Aguardar os checks de Quality, SBOM e Agent Context Packs do HEAD final do PR #25. Corrigir falhas reais sem contornar proteções. Confirmar integridade do artefato/manifesto e registrar conclusões finais na Issue #10 e na Issue #11. Manter o PR #25 aberto para revisão humana; qualquer merge/release requer autorização separada.

## Comandos para retomar

API, a partir de `services/api`:

```powershell
uv sync --locked --extra dev
uv run --locked pytest
uv run --locked pytest tests/test_transcription_model_cache.py
```

Desktop, a partir de `apps/desktop`:

```powershell
npm ci
npm run build
npm test
npm run sidecar:build
npm run tauri:build
```

Confirme a versão selecionada por `.python-version`, `.nvmrc` e `rust-toolchain.toml`. Para validação de mídia, instale FFmpeg/ffprobe e confirme com `ffmpeg -version` e `ffprobe -version`.

## Validação local do PR #25 — 2026-12-08

A preparação foi executada em checkout Windows isolado. O código da correção da fixture foi testado no commit `52e1385223cc332b9027731e517c5cee1bce6314`; esta atualização documental não altera esse código.

- Python gerenciado pelo uv: 3.13.17; Node portátil oficial: 24.23.0; uv: 0.13.13; Rust/Cargo já instalados: 1.100.1.
- API: `uv run --locked --python <python-3.13.17> python -m pytest` — 170 aprovados, 4 ignorados, 0 falhas.
- Regressão de cancelamento e cache: 4 aprovados.
- Desktop: `npm test` — 31 aprovados; `npm run build` — aprovado.
- Segurança Python: `pip-audit` sem vulnerabilidades conhecidas; projeto local não publicado no PyPI foi excluído da auditoria.
- Segurança Node: `npm audit --audit-level=high` — 0 vulnerabilidades.
- Empacotamento do sidecar PyInstaller e verificação de disponibilidade do runtime Faster Whisper — aprovados; nenhum peso de modelo foi baixado.
- Smoke test do sidecar empacotado — health respondeu e mutações sem autenticação ou só com token de bootstrap retornaram HTTP 401.
- Aplicação Windows Tauri compilada em release. A geração MSI parou nas validações ICE do WiX porque o serviço Windows Installer não estava acessível neste ambiente isolado; nenhum serviço ou política foi alterado.
- A instalação local de `cargo-audit` foi bloqueada ao compilar a dependência AWS-LC por erros de includes C; portanto não há resultado de auditoria Cargo local. A CI SBOM permanece a fonte para essa verificação.
- O instalador oficial do Python retornou acesso negado (código Win32 5). O interpretador isolado do uv funcionou diretamente, sem registro global. O Rust fixo foi selecionado sem alterar a instalação local.

No commit testado `52e1385`, Agent Context Packs concluiu com sucesso; Quality e SBOM ainda estavam em execução na última consulta. A atualização documental cria um novo HEAD, então a aprovação final depende dos checks desse novo HEAD. Resultados locais não substituem CI nem validação E2E Tauri/WebView2, que segue atribuída ao Copilot.

## Validação real Creator Alpha (`antigravity/creator-alpha-real-world-qa`) — 2026-12-09

Branch independente criada a partir da `main` (`5b1dd9a0ff42db4c7a434dded8bed373a88d8793`), preservando o PR #28 (Codex) e as evidências do PR #29 (Copilot). Relatório completo em [creator-alpha-real-world-validation.md](testing/creator-alpha-real-world-validation.md).

- Mídia autorizada validada: `broxada.mp4` (`160.457.673` bytes, `1920×1080`, `30 fps`, `619,46 s`) com `faster-whisper-small` em CPU INT8 (até 8 threads).
- Transcrição PT-BR concluída em `337,91 s` (`pt`, `p=0,9847`, `392` segmentos, `2.124` palavras, pico RSS `1.156,50 MiB`); após TTL de `120 s`, o RSS caiu de `398,72 MiB` para `137,47 MiB` (`-261,25 MiB`), comprovando devolução de memória no Windows.
- Cinco bugs reais identificados e corrigidos com testes sintéticos de regressão: decodificação WAV compatível com `av==19.0.2`, timestamps pontuais de palavras (`start == end`) no ranker determinístico e na restauração de backup ZIP (além da preservação de `playback_speed`/`quality_preset`/`transition`), quebra e escala ASS em `9:16`, e contenção CSS da prévia inline de cortes na interface.
- Verificação final após correções: API `python -m pytest` — **177 passed, 4 skipped**; desktop `npm run build` aprovado e `npm test` — **31 passed**.
