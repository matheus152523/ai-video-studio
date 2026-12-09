# Estado do projeto

**Atualizado:** 2026-12-08 (America/Sao_Paulo)
**Repositório:** [matheus152523/ai-video-studio](https://github.com/matheus152523/ai-video-studio)
**Main:** `fd6f56b044448d99ad652fc1f22189b0efbf721f` — PR #28 integrado; inclui PR #27.
**Branch de trabalho:** `codex/windows-first-ci-focus`, baseada nesse SHA.
**Estado:** Windows First durante Creator Alpha/Beta; sem release público.

## Integrações confirmadas

- PR #23 foi integrado na `main` em `ffc0a827122394211fda3deb6c76b8df1262384e`.
- PR #27 foi integrado em `5b1dd9a0ff42db4c7a434dded8bed373a88d8793`; o merge commit inclui o commit de implementação `8ffa350447c47f9909349c8c8e9901057781259b`.
- PR #28 foi integrado em `fd6f56b044448d99ad652fc1f22189b0efbf721f` após aprovação e CI. A sincronização que o atualizou preservou os dois pais e não teve conflitos.

## Estratégia de validação Windows First

Durante Creator Alpha/Beta, Quality executa automaticamente API, desktop, Desktop Shell Windows, análise visual Windows e E2E Tauri/WebView2 Windows. SBOM e Agent Context Packs seguem ativos. A proveniência de artefato permanece condicionada a push para `main` e depende apenas de `desktop-shell-windows`. Shell Linux, shell macOS e análise visual macOS ficam disponíveis via `workflow_dispatch` com `run_cross_platform=true`. Nenhum alvo, configuração ou dependência multiplataforma foi removido.

O endpoint de branch protection não pôde ser consultado pela integração GitHub (HTTP 403); nenhuma regra foi alterada. O endpoint de rulesets retornou lista vazia; os checks obrigatórios, se configurados por outra política, precisam ser confirmados pelo mantenedor antes do merge.

A PR #29, sobre documentação de prontidão para validação real, permanece aberta e independente. Não há alterações pendentes desta tarefa de CI na `main`; a expansão de proveniência Linux/macOS fica suspensa conforme a prioridade Windows First.

## Correção de inicialização preservada

O PR #27 altera `apps/desktop/src-tauri/tauri.conf.json` para executar `npm run sidecar:build && npm run tauri:assets && npm run dev` em `beforeDevCommand`. Assim, os ícones são gerados de `src-tauri/app-icon.svg` ao iniciar em checkout limpo. O comando `beforeBuildCommand` também gera os assets. A documentação do desktop descreve esse comportamento. A sincronização de PR #28 manteve ambos os comandos.

## Reprodutibilidade

Runtimes fixados: Node.js 24.23.0 (`.nvmrc`), Python 3.13.17 (`services/api/.python-version`), Rust/Cargo 1.100.1 (`rust-toolchain.toml`) e uv 0.13.13 no workflow. Os locks versionados incluem `apps/desktop/package-lock.json`, `apps/desktop/e2e/package-lock.json`, `services/api/uv.lock`, exports pip com hashes e `apps/desktop/src-tauri/Cargo.lock`.

PR #28 substitui os três `npm install` restantes no workflow Quality por `npm ci`; não altera versões ou dependências. Os jobs E2E e de assinatura já usam `npm ci`.

## CI e testes — evidência por commit

Na main `5b1dd9a0ff42db4c7a434dded8bed373a88d8793`, Quality #542 [run 48200718700](https://github.com/matheus152523/ai-video-studio/actions/runs/48200718700), SBOM #358 [run 48200718677](https://github.com/matheus152523/ai-video-studio/actions/runs/48200718677) e Agent Context Packs #101 [run 48200718678](https://github.com/matheus152523/ai-video-studio/actions/runs/48200718678) passaram. Quality aprovou API, desktop, análise visual Windows/macOS, shells Windows/Linux/macOS, E2E WebView2 Windows e proveniência.

Depois da sincronização, o commit `89832e42732fa83e40820231e992f3202baef12c` passou Quality run [48206025895](https://github.com/matheus152523/ai-video-studio/actions/runs/48206025895), SBOM run [48206025858](https://github.com/matheus152523/ai-video-studio/actions/runs/48206025858) e Agent Context Packs run [48206025870](https://github.com/matheus152523/ai-video-studio/actions/runs/48206025870). No Quality passaram API, desktop, análise visual Windows/macOS, shells Windows/Linux/macOS e E2E Tauri/WebView2 Windows. `artifact-provenance` foi ignorado pela condição de evento de PR; isso não é falha. Esses resultados se referem apenas ao SHA `89832e4`; qualquer commit posterior precisa de seus próprios checks. A validação anterior no SHA `13fb4059dbc21f655bf1db1a5335d6a11871f605` passou Quality #541, SBOM #357 e Context Packs #100, mas também é histórica.

No checkout Windows isolado, após integrar a árvore atualizada, Node.js 24.23.0/npm 11.21.3: `npm ci`, `npm run tauri:assets`, `npm run build` e `npm test` passaram (**31 testes**); `npm audit --audit-level=high` reportou zero vulnerabilidades. O gerador criou os ícones Windows, macOS, Linux e Appx a partir do SVG. O sandbox impediu uma tentativa local de `npm ci` dentro do checkout principal com EPERM; a instalação e validação foram repetidas em cópia isolada. A tentativa local de instalar o lockfile E2E também teve EPERM no sandbox; o job E2E Windows da CI instalou as dependências e passou. `git diff --check` passou após a sincronização.

## Segurança e distribuição

O pipeline de assinatura continua separado do build sem credenciais e exige ambiente protegido, certificado válido e verificação Authenticode. Não foram usadas credenciais de assinatura, não houve publicação e os pacotes de CI continuam sendo candidatos internos sem assinatura. Atividades de validação prática em máquinas reais permanecem com o agente responsável; testes sintéticos não substituem essa validação.

## Verificação do PR #30 — Windows First

O PR #30 está aberto e mergeable, aguardando revisão humana. Quality aprovou API, desktop, Desktop Shell Windows, análise visual Windows e Tauri WebView2 E2E Windows. Desktop Shell Linux e macOS foram marcados como skipped no gatilho normal; a análise visual executada foi somente Windows. SBOM e Agent Context Packs passaram. A proveniência aparece como skipped em PRs por seu gatilho de push para `main`; ela depende apenas de `desktop-shell-windows`, sem dependência dos jobs multiplataforma.

Links de execução: [Quality](https://github.com/matheus152523/ai-video-studio/actions/runs/48215312940), [SBOM](https://github.com/matheus152523/ai-video-studio/actions/runs/48215312666), [Agent Context Packs](https://github.com/matheus152523/ai-video-studio/actions/runs/48215312543). Estes resultados pertencem ao SHA exibido em cada run. O PR permanece aberto; não houve merge nem release.

## Próxima tarefa

Revisão humana do PR #30. Para executar Linux/macOS manualmente, use Actions → Quality → Run workflow, selecione uma branch e habilite `run_cross_platform`. Para voltar à execução automática, abra um PR separado que altere as condições dos jobs e valide a nova matriz. Nenhum merge ou release sem autorização humana.


