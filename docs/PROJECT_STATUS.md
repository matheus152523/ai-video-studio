# Estado do projeto

**Atualizado:** 2026-12-09 (America/Sao_Paulo)
**Repositório:** [matheus152523/ai-video-studio](https://github.com/matheus152523/ai-video-studio)
**Main:** `84ea51134a5678fdaf7e67bdeb4db7bb342704ee` — PRs #31 e #33 integrados; CI pós-merge aprovada nos checks Windows ativos.
**Branch de trabalho:** `codex/clip-intelligence-2-asr-metadata` — PR #34 aberto sobre a main acima; SHA e checks vigentes estão vinculados ao HEAD do PR.
**Estado:** Windows First durante Creator Alpha/Beta; Antigravity conduz validação instalada independentemente; sem release público.

## Persistência de metadados ASR — em revisão

- Faster Whisper está fixado em `1.2.1` por `services/api/uv.lock`. A implementação atual captura sinais de segmentos/palavras, tempos brutos no domínio de áudio da transcrição e parâmetros efetivos; não altera o ranker, os scores ou os fingerprints dos caches existentes.
- O envelope versionado fica em `transcriptions.asr_metadata_json`, coluna SQLite nullable aditiva; projetos e backups antigos restauram sem metadados. Edições mantêm a evidência ligada ao hash do texto ASR original; undo/redo recuperam palavras apenas quando o texto volta a corresponder.
- CI main Quality #567: API, Desktop, shell Windows, visual analysis Windows, WebView2 E2E Windows e artifact-provenance aprovados; Linux/macOS ficaram skipped pela estratégia Windows First. SBOM #383 e Agent Context Packs #126 passaram no SHA `84ea51134a5678fdaf7e67bdeb4db7bb342704ee`.
- Suíte completa local da API: 219 passed, 5 skipped, 1 aviso de depreciação. Os skips são 3 testes POSIX não aplicáveis no Windows, 1 teste opcional sem NumPy no ambiente de desenvolvimento isolado e 1 fixture de rotação não suportada pela compilação local do FFmpeg. Fixtures ASR são sintéticas; nenhum modelo ou mídia real foi usado. Quality run 571, SBOM 387 e Agent Context Packs 130 passaram no SHA a15bee028fe3deb59e237cfa2caa05268a3666b2. API, Desktop, shell Windows, análise visual Windows e WebView2 E2E passaram; Linux/macOS foram skipped pelo Windows First. A execução dos checks do HEAD documental atual está registrada no PR #34.

## Integrações confirmadas

- PR #23 foi integrado na `main` em `ffc0a827122394211fda3deb6c76b8df1262384e`.
- PR #27 foi integrado em `5b1dd9a0ff42db4c7a434dded8bed373a88d8793`; o merge commit inclui o commit de implementação `8ffa350447c47f9909349c8c8e9901057781259b`.
- PR #28 foi integrado em `fd6f56b044448d99ad652fc1f22189b0efbf721f` após aprovação e CI. A sincronização que o atualizou preservou os dois pais e não teve conflitos.
- PR #30 (Windows First) foi integrado em `c482448ea6fb0442f1faf4ba748b11c241fa4e61`.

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

O PR #30 foi integrado na `main` em `c482448ea6fb0442f1faf4ba748b11c241fa4e61`. Quality aprovou API, desktop, Desktop Shell Windows, análise visual Windows e Tauri WebView2 E2E Windows. Desktop Shell Linux e macOS ficaram como skipped no gatilho normal; a análise visual executada foi somente Windows. SBOM e Agent Context Packs passaram. A proveniência permanece condicionada a push para `main` e depende apenas de `desktop-shell-windows`.

Links de execução do PR #30: [Quality](https://github.com/matheus152523/ai-video-studio/actions/runs/48215312940), [SBOM](https://github.com/matheus152523/ai-video-studio/actions/runs/48215312666), [Agent Context Packs](https://github.com/matheus152523/ai-video-studio/actions/runs/48215312543).

## Validação real Creator Alpha (`antigravity/creator-alpha-real-world-qa`) — 2026-12-09

Branch independente sincronizada com `main` (`c482448ea6fb0442f1faf4ba748b11c241fa4e61`, preservando PRs #27, #28 e #30 Windows First) e mantendo intactas as evidências do PR #29. Relatório completo em [creator-alpha-real-world-validation.md](testing/creator-alpha-real-world-validation.md).

- Mídia real autorizada validada: gravação local de `10 min 19 s` (`160.457.673` bytes, `1920×1080`, `30 fps`, `h264`/`aac`, `619,46 s`) com `faster-whisper-small` em CPU INT8 (até 8 threads).
- Transcrição PT-BR concluída em `337,91 s` (`pt`, `p=0,9847`, `392` segmentos, `2.124` palavras, pico RSS `1.156,50 MiB`); após TTL de `120 s`, o RSS caiu de `398,72 MiB` para `137,47 MiB` (`-261,25 MiB`), comprovando devolução de memória no Windows.
- Cinco bugs reais identificados e corrigidos com testes sintéticos de regressão, além do atendimento integral aos achados P1/P2 da revisão independente do PR #32: decodificação WAV compatível com `av==19.0.2` com validação de truncamento por contagem de frames e leitura em blocos de 60 s in-place (redução medida de `-56,0 %` no pico do decodificador em fixture de 10 min), timestamps pontuais de palavras (`start == end`) no ranker determinístico, na restauração de backup ZIP (com defaults retrocompatíveis) e nas legendas ASS com destaque palavra a palavra (fallback integral sem omitir palavras), quebra e escala ASS validada em renderizações reais FFmpeg (`9:16`, `1:1`, `16:9`, `720p`/`1080p`), e contenção CSS da prévia inline de cortes na interface.
- Limitação editorial registrada para investigação posterior (sem alterar o ranker neste PR): um trecho com vozes sobrepostas/ruído gerou alucinação multilíngue na transcrição `small` e recebeu score `87` no `deterministic-ranker-v1` por densidade lexical artificial.

## Próxima tarefa

Revisão humana do PR de validação real (`antigravity/creator-alpha-real-world-qa`) contra `main` e acompanhamento da CI Windows First no HEAD final. Para executar Linux/macOS manualmente, use Actions → Quality → Run workflow, selecione uma branch e habilite `run_cross_platform`. Nenhum merge ou release sem autorização humana.
