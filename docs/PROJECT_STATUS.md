# Estado do projeto

**Atualizado:** 2026-12-08 (America/Sao_Paulo)
**Repositório:** [matheus152523/ai-video-studio](https://github.com/matheus152523/ai-video-studio)
**Main:** `5dddea3969ee3111cc99c590bc92fce8f3317b77` — PR #14 integrado.
**Estado:** desenvolvimento ativo; sem release público.
**Branch candidata interna:** `codex/creator-alpha-internal-candidate`, reunindo patches dos PRs #15–18 para executar CI integrada e produzir um MSI de avaliação. Branch não mesclada.

## Creator Alpha — estado de integração

A CI pós-merge da main foi verificada: Quality run [#473](https://github.com/matheus152523/ai-video-studio/actions/runs/47971638997) passou nos 7 jobs; SBOM run [#306](https://github.com/matheus152523/ai-video-studio/actions/runs/47971639038) e Agent Context Packs run [#24](https://github.com/matheus152523/ai-video-studio/actions/runs/47971639204) também passaram.

Correções em análise, todas em branches fora de main:

- PR [#15 — Segurança da API local](https://github.com/matheus152523/ai-video-studio/pull/15), branch `codex/local-api-security-alpha`, HEAD `aed230fec8bee3c14670e77954ec3bbf61d7c5da`: token aleatório por execução, autenticação Bearer nas mutações empacotadas, PUT no CORS e testes de regressão. Quality run 47974154470 passou 7/7 neste HEAD; API 142 passed/1 skipped e Node 20/20.
- PR [#16 — Exportação em lote e sugestões sem Ollama](https://github.com/matheus152523/ai-video-studio/pull/16), branch `codex/creator-alpha-batch-export`, HEAD `c328717b8e4883957dcc16509ddbf469126f0c1f`: preserva as configurações da fila no payload de exportação, cobre o payload com testes Node e informa que o ranking determinístico padrão não requer Ollama. Quality run 47973782434 passou 7/7; API 138 passed/1 skipped; Node 22 passed; builds desktop e verificações de instaladores passaram.
- PR [#17 — Guia Windows](https://github.com/matheus152523/ai-video-studio/pull/17), branch `codex/creator-alpha-install-guide`: orienta instalação/verificação do FFmpeg e configuração de pesos locais do faster-whisper. Quality run 47975096832 passou 7/7 neste HEAD.
- PR [#18 — Preservar mídia original](https://github.com/matheus152523/ai-video-studio/pull/18), branch `codex/creator-alpha-source-preservation`, HEAD `d8e14b21c7abc55b3d4453ecca2d6301db3c6d42`: adiciona verificação SHA-256 da fonte ao teste integrado importação → transcrição simulada → ranking determinístico real → exportação MP4. Quality run 47974431868 passou 7/7 neste HEAD; API 138 passed/1 skipped e Node 20/20.

Os PRs #15–18 permanecem sem merge; nenhuma alteração foi aplicada diretamente à main. A branch candidata acima combina os arquivos revisados para testar o conjunto e gerar um instalador único. O PR #19 foi aberto como rascunho para validar o conjunto e gerar o MSI; não substitui a revisão dos PRs originais. Quality run 47976002745 passou 7/7 para o SHA `82350e44574b860498393e915f8528056eabe702`, com API 142 passed/1 skipped, Node 22/22 e instalação/remoção do MSI Windows. Esta atualização do status cria um HEAD novo; confirmar os checks do HEAD atualizado antes de usar o artefato. Nenhum release foi publicado.

## Fluxo e testes existentes

O teste `test_offline_ranker_import_transcription_to_mp4_export` cria mídia sintética via FFmpeg, importa pela API, simula a transcrição local, executa o ranking determinístico real sem resolver Ollama, valida `player_presentation_seconds` e os limites da duração da mídia, exporta MP4 e confere a duração efetiva. O PR #18 acrescenta hash e existência da fonte após exportar.

Há testes de restauração/backup de projetos e de importação/exportação na suíte da API. Os workflows usam FFmpeg em Linux/Windows/macOS; o workflow desktop constrói e instala/remove MSI em runner descartável. Isso não comprova desempenho real do faster-whisper nem teste manual da GUI em hardware de usuário.

## Artefatos e configuração

O workflow da main publicou MSI para o SHA `5dddea3969ee3111cc99c590bc92fce8f3317b77` (base após PR #14). O PR #16 publicou MSI para `c328717b8e4883957dcc16509ddbf469126f0c1f` (lote, sem segurança do PR #15). O candidato integrado #19 publicou MSI de avaliação para `82350e44574b860498393e915f8528056eabe702`, artefato `ai-video-studio-windows-x86_64` ID `16129483993`, SHA-256 `41937c4e7ac74d62348037c24e2619d915424fa2826ae5568129c43ba062b2a8`, expirando em 2026-12-22. Esse MSI passou instalação/remoção em runner Windows. O commit documental desta atualização inicia novos checks e gera outro artefato se passar. Todos são ZIPs de artefatos temporários, sem assinatura de release; não confundir os SHAs.

FFmpeg/ffprobe e pesos do modelo não são incluídos. Veja [instalação local](installation.md) e [transcrição](ai/transcription.md). O ranking determinístico não precisa de Ollama. A transcrição exige faster-whisper e pesos locais configurados; o CI não baixa modelos.

## Limitações e riscos

- Segurança do PR #15: as mutações do sidecar empacotado exigem token; leituras permanecem abertas ao cliente local por compatibilidade com o player. O token não isola a API de outros processos do mesmo usuário. Modo direto de desenvolvimento sem token deve permanecer em loopback.
- O ranking determinístico e os testes de mídia são verificados com fixtures sintéticas; a qualidade editorial em gravações reais e o desempenho em hardware de referência continuam sem medição.
- O patch esperado para otimizações de transcrição (#10) não estava disponível. Nenhuma otimização de cache/transcrição foi feita sem benchmark real e validação de cancelamento/integridade.
- Instalação em máquina pessoal, configuração de FFmpeg/modelo e fluxo completo com mídia autorizada ainda precisam de validação manual na máquina alvo.

## Próxima tarefa exata

Aguardar a CI completa para o HEAD documental atualizado da branch `codex/creator-alpha-internal-candidate`. Confirmar 7/7 jobs, obter o MSI ligado exatamente ao SHA aprovado pela CI, registrar SHA/artifact na Issue #11 e encaminhar o PR #19 à revisão humana. Não mesclar nem publicar sem autorização explícita.

## Comandos para retomar

API, a partir de `services/api`:

```powershell
python -m pip install -e ".[dev]"
python -m pytest
python -m pytest tests/test_local_ai.py -k offline_ranker_import_transcription_to_mp4_export
```

Desktop, a partir de `apps/desktop`:

```powershell
npm install
npm run build
npm test
npm run sidecar:build
npm run tauri:build
```

FFmpeg/ffprobe são necessários para os testes de mídia e para importação/preview/exportação local. Verifique a disponibilidade com `ffmpeg -version` e `ffprobe -version`.