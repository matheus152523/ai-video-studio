# Estado do projeto

**Atualizado:** 2026-12-08 (America/Sao_Paulo)
**Repositório:** [matheus152523/ai-video-studio](https://github.com/matheus152523/ai-video-studio)
**Main:** `5dddea3969ee3111cc99c590bc92fce8f3317b77` — PR #14 integrado.
**Estado:** desenvolvimento ativo; sem release público.
**Branch candidata interna:** `codex/creator-alpha-internal-candidate`, reunindo patches dos PRs #15–18 para executar CI integrada e produzir um MSI de avaliação. Branch não mesclada.

## Creator Alpha — estado de integração

A CI pós-merge da main foi verificada: Quality run [#473](https://github.com/matheus152523/ai-video-studio/actions/runs/47971638997) passou nos 7 jobs; SBOM run [#306](https://github.com/matheus152523/ai-video-studio/actions/runs/47971639038) e Agent Context Packs run [#24](https://github.com/matheus152523/ai-video-studio/actions/runs/47971639204) também passaram.

Correções em análise, todas em branches fora de main:

- PR [#15 — Segurança da API local](https://github.com/matheus152523/ai-video-studio/pull/15), branch `codex/local-api-security-alpha`, HEAD `aed230fec8bee3c14670e77954ec3bbf61d7c5da`: token aleatório por execução, autenticação Bearer nas mutações empacotadas, PUT no CORS e testes de regressão. CI para este HEAD está em execução. O HEAD anterior `d47627490ce173a538edd481c8e37c79c7e76e9c` passou 7/7, mas não valida o HEAD atual.
- PR [#16 — Exportação em lote e sugestões sem Ollama](https://github.com/matheus152523/ai-video-studio/pull/16), branch `codex/creator-alpha-batch-export`, HEAD `c328717b8e4883957dcc16509ddbf469126f0c1f`: preserva as configurações da fila no payload de exportação, cobre o payload com testes Node e informa que o ranking determinístico padrão não requer Ollama. Quality run 47973782434 passou 7/7; API 138 passed/1 skipped; Node 22 passed; builds desktop e verificações de instaladores passaram.
- PR [#17 — Guia Windows](https://github.com/matheus152523/ai-video-studio/pull/17), branch `codex/creator-alpha-install-guide`: orienta instalação/verificação do FFmpeg e configuração de pesos locais do faster-whisper. Os checks do HEAD anterior `7e9e2d15c790e81420ba6e5525d35bb0c75d7b39` passaram 7/7. Esta atualização do status altera o HEAD; aguardar a nova CI.
- PR [#18 — Preservar mídia original](https://github.com/matheus152523/ai-video-studio/pull/18), branch `codex/creator-alpha-source-preservation`, HEAD `d8e14b21c7abc55b3d4453ecca2d6301db3c6d42`: adiciona verificação SHA-256 da fonte ao teste integrado importação → transcrição simulada → ranking determinístico real → exportação MP4. CI está em execução.

Os PRs #15–18 permanecem sem merge; nenhuma alteração foi aplicada diretamente à main. A branch candidata acima combina os arquivos revisados para testar o conjunto e gerar um instalador único. O PR da candidata será aberto como rascunho; ele não substitui a revisão dos PRs originais. Nenhum release foi publicado.

## Fluxo e testes existentes

O teste `test_offline_ranker_import_transcription_to_mp4_export` cria mídia sintética via FFmpeg, importa pela API, simula a transcrição local, executa o ranking determinístico real sem resolver Ollama, valida `player_presentation_seconds` e os limites da duração da mídia, exporta MP4 e confere a duração efetiva. O PR #18 acrescenta hash e existência da fonte após exportar.

Há testes de restauração/backup de projetos e de importação/exportação na suíte da API. Os workflows usam FFmpeg em Linux/Windows/macOS; o workflow desktop constrói e instala/remove MSI em runner descartável. Isso não comprova desempenho real do faster-whisper nem teste manual da GUI em hardware de usuário.

## Artefatos e configuração

O workflow da main publicou o artefato `ai-video-studio-windows-x86_64` para o SHA `5dddea3969ee3111cc99c590bc92fce8f3317b77`; ele corresponde ao código integrado após PR #14. O PR #16 também publicou MSI de revisão para o SHA `c328717b8e4883957dcc16509ddbf469126f0c1f`, que contém sua correção de lote, mas não a alteração de segurança do PR #15. Os artefatos são temporários (14 dias), sem assinatura de release; não misturar os SHAs.

FFmpeg/ffprobe e pesos do modelo não são incluídos. Veja [instalação local](installation.md) e [transcrição](ai/transcription.md). O ranking determinístico não precisa de Ollama. A transcrição exige faster-whisper e pesos locais configurados; o CI não baixa modelos.

## Limitações e riscos

- Segurança do PR #15: as mutações do sidecar empacotado exigem token; leituras permanecem abertas ao cliente local por compatibilidade com o player. O token não isola a API de outros processos do mesmo usuário. Modo direto de desenvolvimento sem token deve permanecer em loopback.
- O ranking determinístico e os testes de mídia são verificados com fixtures sintéticas; a qualidade editorial em gravações reais e o desempenho em hardware de referência continuam sem medição.
- O patch esperado para otimizações de transcrição (#10) não estava disponível. Nenhuma otimização de cache/transcrição foi feita sem benchmark real e validação de cancelamento/integridade.
- Instalação em máquina pessoal, configuração de FFmpeg/modelo e fluxo completo com mídia autorizada ainda precisam de validação manual na máquina alvo.

## Próxima tarefa exata

Aguardar o Quality completo do PR rascunho da branch `codex/creator-alpha-internal-candidate`, confirmar os sete jobs no SHA mais recente e verificar o artefato MSI gerado. Se houver falha real, corrigir e repetir. Registrar SHA, estado do artefato e limitações na Issue #11. Não mesclar nem publicar sem autorização explícita.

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