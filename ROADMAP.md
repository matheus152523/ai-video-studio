# Roadmap

Estado revisado em 2026-12-08. O produto segue em desenvolvimento; fases descrevem capacidades verificadas no repositório e trabalho restante, não uma promessa de prazo.

## Estratégia de validação — Windows First

Durante Creator Alpha e Creator Beta, o fluxo automatizado padrão concentra-se em Windows: API, desktop, empacotamento Windows, análise visual Windows e E2E Tauri/WebView2. Proveniência do artefato Windows permanece habilitada em pushes para `main`; SBOM e Agent Context Packs permanecem ativos. Os jobs de shell Linux/macOS e análise visual macOS não são removidos: podem ser executados manualmente no workflow Quality, marcando `run_cross_platform`. O código, os lockfiles e os alvos de build dessas plataformas são preservados. Para retomar execução automática, altere os `if` dos jobs em `.github/workflows/quality.yml` para incluir `push`/`pull_request`, valide a nova matriz e submeta um PR separado.

## Fase A — Auditoria e estabilização

**Concluída.** O PR #1 foi incorporado à `main` por squash no commit `174c4bf2e652d9e559c41f853e6ec07236239740`. A unidade acústica mantém auditoria de cancelamento, cache, timestamps/canais, limites e restauração de resultados. O [Quality 415](https://github.com/matheus152523/ai-video-studio/actions/runs/47764602068) da `main` e o SBOM 300 passaram.

## Fase B — Inteligência multimodal

**Parcial.** Há análise de transcrição por regras e ranking contextual opcional com Ollama local. A unidade acústica está incorporada: RMS/pico globais, silêncios locais, cache limitado e cancelável e comparação revisável com transcrição. A unidade visual inicial usa FFmpeg `scdet` em tarefa local cancelável, configura sensibilidade/espaçamento, normaliza timestamps, persiste resultados em cache e permite navegar pelos eventos no player. É experimental: qualidade editorial, falsos positivos/negativos, transições graduais e benchmarks em computadores de referência ainda precisam de validação. Não classificar cenas como interessantes nem chamar pontuações de previsão de viralidade.

### AI Clip Intelligence 2.0 — etapa inicial

Implementados nesta branch: contrato de tempo de mídia com offsets explícitos, métricas temporais de avaliação e harness para o ranking atual. Ainda não há conjunto humano anotado; não há resultados de qualidade. Próximo: medir offsets de áudio/vídeo/transcrição em mídia sintética, persistir e validar offsets reais em fixtures multimodais; a API já expõe RMS/pico por janelas locais, e o próximo passo é integrar essa evidência à geração e avaliação de candidatos, com ablação antes de alterar o ranking.

## Fase C — Reenquadramento inteligente

**Parcial.** Ajuste e preenchimento com foco manual estão disponíveis. Detecção/rastreamento temporal de pessoas, suavização e layouts dinâmicos ainda não existem; avaliar licença, privacidade, desempenho e testes multiplataforma antes de escolher modelos.

## Fase D — Editor profissional

**Parcial.** Cortes, montagens ordenáveis, divisão, rascunhos, reenquadramento manual, áudio adicional e dissolvência estão disponíveis. Timeline multipista, keyframes, ripple edit, proxies e efeitos continuam pendentes.

## Fase E — Legendas e conteúdo

**Parcial.** Transcrição local opcional, revisão, histórico, SRT/VTT, legendas ASS, presets e metadados revisáveis estão implementados. Tradução local, diarização e edição avançada sincronizada à timeline continuam pendentes.

## Fase F — Automação e integrações

**Parcial.** Comandos naturais limitados e validados com Ollama local estão disponíveis. Workflows visuais e integrações oficiais com YouTube, Twitch, Kick e OBS não foram implementados; exigem APIs, escopo e autorização adequados.

## Fase G — Modelos e desempenho

**Parcial.** Diagnóstico informativo, limite de concorrência, cache de buscas/análises e cancelamento existem. Model Manager, seleção ampla de dispositivos, checkpoints e benchmarks comparativos ainda faltam.

## Fase H — Extensibilidade

**Pendente.** Plugins, SDK, permissões e isolamento ainda não existem.

## Fase I — Polimento e distribuição

**Em andamento.** A infraestrutura continua capaz de construir e verificar pacotes Debian, MSI e DMG. Na fase Windows First, o CI automático executa o pacote Windows; Linux/macOS permanecem disponíveis no despacho manual. SBOM continua ativo. Revisão humana de dependências/licenças, acessibilidade em runtime, testes em máquinas reais, assinaturas e atualização continuam no [checklist de release](docs/release-checklist.md).

## Próximo incremento recomendado

Durante Alpha/Beta, manter a matriz Windows First, observar a estabilidade do fluxo importação→transcrição→edição→exportação e executar Linux/macOS manualmente quando necessário. Reativar esses jobs automaticamente por PR revisado quando a capacidade de validação voltar a ser prioridade; manter o roadmap multimodal e multiplataforma completo.

