# Estado do projeto

**Atualizado:** 2026-12-07  
**Repositório:** [matheus152523/ai-video-studio](https://github.com/matheus152523/ai-video-studio)  
**Estado:** desenvolvimento ativo; sem release público.

## Continuidade — AI Clip Intelligence 2.0 / PR #3

**Branch:** `codex/clip-intelligence-v2`  \
**Commit funcional revisado:** `a9a02c7e41d0eccd3acce9575803b78fe3a0bb08`  \
**PR:** [#3 — Start AI Clip Intelligence 2.0 foundations](https://github.com/matheus152523/ai-video-studio/pull/3), aberto e em rascunho. Sem merge ou release.

### Implementado nesta branch
- Contrato puro `TimelineAlignment` com conversões explícitas e recusa de offsets desconhecidos; ainda não mede nem persiste os offsets.
- Harness local de avaliação para `context-ranker-v1`, com IoU e Precision/Recall@K. Não há dataset humano autorizado; não há resultado editorial comparativo publicado.
- Métricas locais de RMS/pico por janela (0,25–5 s), mudança descritiva de 6 dB, timestamps PTS, cache versionado, migração SQLite e limites de saída/log.
- Chave do cache usa agora a representação exata dos parâmetros; teste cobre janelas 0,5001 s e 0,5004 s para evitar colisões por arredondamento.
- Teste de silêncio sintético exige RMS abaixo de -70 dBFS e confirma o intervalo detectado. O parser unitário mantém a conversão de `-inf` para piso -120 dBFS.
- Ranking existente não foi substituído; não há fusão multimodal nem gráfico de energia no editor.

### CI
O [Quality 429](https://github.com/matheus152523/ai-video-studio/actions/runs/47876339392) passou nos 7 jobs no commit funcional acima: API **113 passed, 1 skipped**; testes de análise em Windows **36 passed, 4 skipped** e macOS **39 passed, 1 skipped**; desktop e empacotamentos Debian/MSI/DMG concluídos com sucesso. A suíte API reportou um aviso de depreciação do TestClient/httpx. A atualização documental deste status é um commit posterior; confira os checks do HEAD atual antes de concluir a revisão do PR.

Na tentativa anterior Quality 427, o job macOS foi cancelado duas vezes após fila sem runner e zero etapas; o Quality 429 adquiriu o runner e passou, sem alteração de código para contornar a infraestrutura.

### Pendências e riscos conhecidos
- Offsets de áudio/vídeo/transcrição ainda não são extraídos nem persistidos. Não alinhar nem fundir timestamps de modalidades até validar seus referenciais.
- `probe_video` salva duração/dimensões/codecs, mas não início/time-base de cada stream; vídeo visual usa primeira faixa e normaliza pelo primeiro frame; Whisper recebe WAV mono reamostrado com origem zero; áudio usa primeira faixa e `-copyts`.
- Ainda faltam testes ponta a ponta que provem a relação entre PTS dos streams e `HTMLMediaElement.currentTime`, inclusive offset, VFR, múltiplas faixas, rotação e durações distintas.
- O corte de 6 dB não é calibração editorial; os sinais RMS/pico não identificam fala, emoção ou relevância. O resíduo observado em silêncio digital depende da cadeia de reamostragem.
- Não há gravações autorizadas anotadas, avaliação humana, curva acústica no editor ou benchmark em máquinas físicas. O benchmark existente é sintético e não representa mídia real.
- A documentação não declara qualidade editorial nem suporte validado em máquinas reais.

### Próxima tarefa exata
Verificar todos os checks do HEAD após esta atualização de status. Se todos passarem, revisar o diff final e a descrição do PR, atualizar o PR para revisão humana e mantê-lo sem merge. Após merge autorizado e confirmado, criar a branch de alinhamento temporal indicada no `ROADMAP.md`.

### Comandos locais de retomada
```powershell
Set-Location services/api
python -m pytest

Set-Location ../../apps/desktop
npm run build
npm test
```

## Arquitetura e capacidades

Shell Tauri/Rust, interface React/TypeScript e API local FastAPI/Python. SQLite armazena projetos, mídia, tarefas, transcrições, cache e exports. FFmpeg/ffprobe são instalados separadamente. faster-whisper e Ollama são integrações opcionais locais; não há upload obrigatório nem download silencioso de modelos.

O produto já oferece importação local, transcrição e revisão, busca, sugestões de trechos, cortes e montagens, legendas, reenquadramento manual, mixagem de áudio adicional, dissolvência, velocidade/perfis H.264, biblioteca, coleções e backup ZIP. Veja o [README](../README.md) e o [changelog](../CHANGELOG.md).

## Auditoria acústica — PR #1

O [PR #1](https://github.com/matheus152523/ai-video-studio/pull/1) foi incorporado por squash à `main` em `174c4bf2e652d9e559c41f853e6ec07236239740`. A revisão encontrou e corrigiu riscos de timestamp, canais, corrida entre tarefa enfileirada e cancelamento, logs/cache sem limites e restauração de resultados.

Correções aplicadas:
- Analisa a primeira faixa de áudio sem downmix e preserva PTS da linha do tempo com `-copyts`; silenciamento exige todos os canais abaixo do limiar.
- Limita logs temporários a 8 MiB, saída a 20.000 intervalos e timeout a 5–60 minutos; cancela FFmpeg com terminate e escalada para kill.
- Serializa o início e o cache fast path com `BEGIN IMMEDIATE`, evitando que uma tarefa cancelada volte a executar; preserva o estado cancelado em falhas.
- Versão do analisador `ffmpeg-silencedetect-v2` invalida o cache antigo; mantém até 10 configurações por mídia.
- Ao reabrir um projeto, restaura resultados concluídos disponíveis; impede chamadas duplicadas no início da análise.
- Aumenta a cobertura sintética para silêncio total, intervalos iniciais/intermediários/finais, tom, ruído, estéreo, duração divergente, offset de timestamps, concorrência, cache, restart e cancelamento.

## AI Clip Intelligence 2.0 — etapa inicial

Branch `codex/clip-intelligence-v2`, baseada no `main` após merge do PR #2 (`e212be8`). A auditoria confirmou que o ranking `context-ranker-v1` chama Ollama local e usa as pontuações editoriais do modelo; a análise acústica anterior retornava RMS/pico globais; o vídeo normaliza ao primeiro frame; e a extração para Whisper cria WAV sem preservar PTS, usando origem zero.

Esta branch adiciona `TimelineAlignment`, um harness local para a baseline com IoU e Precision/Recall@K e métricas RMS/pico por janelas de 0,25–5 s (padrão 1 s). A diferença de RMS entre janelas é descritiva; o limiar de 6 dB não foi calibrado editorialmente. A saída é cacheada por versão/resolução, com migração SQLite e limites de log/resultado. Os testes incluem parser, fixtures de sinal sintéticas, cache e migração; CI passou a incluir os testes de áudio também nos jobs Windows/macOS.

Ainda não existe conjunto humano anotado e autorizado no repositório; portanto, nenhuma métrica editorial ou comparação entre algoritmos é publicada. Os offsets reais não são medidos nem persistidos, então fusão temporal automática não está implementada. Precisamos validar a linha do tempo com arquivos-container deslocados/multifaixas e avaliar desempenho em gravações de 30 minutos, 1 hora e hardware físico.

## Verificação

O [Quality, run 414](https://github.com/matheus152523/ai-video-studio/actions/runs/47760325074) passou em API, desktop e verificações de pacote Linux, macOS e Windows. Após o squash, a [Quality 415](https://github.com/matheus152523/ai-video-studio/actions/runs/47764602068) da `main` e o SBOM 300 também passaram.

Nenhum pacote Python ou npm foi adicionado. Não foram medidos benchmarks de desempenho nem testada qualidade editorial em gravações reais ou em computadores físicos. Esses resultados automatizados não substituem tais avaliações.

## Limitações e riscos restantes

- Silêncio acústico não prova ausência de fala; voz baixa pode ficar abaixo do limiar e música/ruído podem impedir a detecção.
- RMS/pico globais e métricas por janela estão disponíveis; ainda não classificam fala ou eventos nem demonstram qualidade editorial.
- Só a primeira faixa de áudio é analisada; faixas posteriores não participam.
- O cache mantém 10 variantes por mídia; tarefas mais antigas cujos resultados foram removidos respondem que o resultado expirou, e podem ser recalculadas.
- Tarefas ativas são marcadas como interrompidas se a API reiniciar; resultados completos permanecem reutilizáveis.
- Qualidade editorial em mídia real, consumo em computadores de referência, acessibilidade em runtime, revisão humana de SBOM/licenças, assinatura e atualização de instaladores seguem pendentes.

## Análise visual — experimental

A branch `codex/visual-scene-analysis` adiciona detecção local de mudanças de cena com o filtro `scdet` já disponível no FFmpeg. O worker analisa o primeiro stream de vídeo, reduz a imagem para no máximo 640×360, preserva ordem/timestamps de apresentação com normalização do primeiro frame, limita logs a 8 MiB, resultado a 20.000 eventos, concorrência via scheduler, cache a 10 variantes por mídia e timeout entre 5 e 60 minutos. Tarefas mostram progresso de decodificação e podem ser canceladas. A interface oferece sensibilidade, intervalo mínimo e navegação dos eventos no player; resultados podem ser comparados com silêncios medidos e segmentos da transcrição.

O [Quality run 422](https://github.com/matheus152523/ai-video-studio/actions/runs/47773294483) passou em API (98 testes aprovados, 1 skip), testes visuais em Windows e macOS (20 aprovados, 1 skip por plataforma), Node (15 testes) e build desktop. Os instaladores Debian, DMG e MSI também foram gerados e verificados pela CI. O runner Ubuntu 26.04.1 executou o benchmark sintético com Python 3.11.18 e FFmpeg 8.0.1; padrões H.264/libx264 de 15/60 s, 30 FPS e 720p/1080p levaram 0,466–2,304 s (21,4×–43,4× tempo real). O modelo da CPU não foi informado e não foi medida memória. Consulte as [duas tabelas e limitações](ai/visual-scene-analysis.md#baseline-ci-histórica--run-419); esses resultados não representam máquina física ou mídia real.

Um fixture anotado sintético vermelho→azul→verde, com cortes aos 1 e 2 s, mediu 0 falsos positivos e 0 falsos negativos com tolerância de 0,15 s no run 422. Em explorações anteriores, a mudança vermelho→verde num fixture mais curto ficou sem detecção (1 falso negativo, 0 falsos positivos) tanto com a sensibilidade 0,6 como 0,9. O primeiro resultado não estima precisão geral; o segundo registra uma limitação observada. Rotação, VFR, offsets, múltiplos streams, mídia sem vídeo e métricas anotadas são verificações sintéticas; qualidade em gravações reais e máquinas físicas segue pendente. Mudanças de iluminação e movimento podem gerar falsos positivos; transições graduais não são consideradas validadas.

## Próxima tarefa recomendada

Revisar o PR rascunho, aguardar a CI e executar o benchmark em computadores de referência. Depois, avaliar precisão/falsos positivos com amostras sintéticas anotadas e gravações autorizadas antes de considerar suporte validado ou estudar transições graduais.
