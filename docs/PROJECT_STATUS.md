# Estado do projeto

**Atualizado:** 2026-12-08 (America/Sao_Paulo)
**Repositório:** [matheus152523/ai-video-studio](https://github.com/matheus152523/ai-video-studio)
**Main:** `5b1dd9a0ff42db4c7a434dded8bed373a88d8793` — PR #27 integrado.
**PR #28:** [reprodutibilidade e integração atualizada](https://github.com/matheus152523/ai-video-studio/pull/28), branch `codex/npm-ci-install-reproducibility`, base `main`.
**Estado:** Creator Alpha em validação interna; sem release público.

## Integrações confirmadas

- PR #23 foi integrado na `main` em `ffc0a827122394211fda3deb6c76b8df1262384e`.
- PR #27 foi integrado em `5b1dd9a0ff42db4c7a434dded8bed373a88d8793`; o merge commit inclui o commit de implementação `8ffa350447c47f9909349c8c8e9901057781259b`.
- PR #28 estava no SHA `13fb4059dbc21f655bf1db1a5335d6a11871f605`, baseado na main anterior `ffc0a82`. A branch foi atualizada por merge da main `5b1dd9a` na branch de trabalho. Os dois pais da sincronização são o HEAD anterior do PR #28 e o merge da PR #27. A integração não encontrou conflitos; nenhum commit foi descartado. O PR continua aberto e dirigido a `main`.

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

## Próxima tarefa

Aguardar e revisar todos os checks associados ao HEAD atual do PR #28. Manter o PR aberto para revisão humana. Não integrar à main nem publicar release sem autorização.

