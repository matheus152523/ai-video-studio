# Estado do projeto

**Atualizado:** 2026-12-07  
**Repositório:** [matheus152523/ai-video-studio](https://github.com/matheus152523/ai-video-studio)  
**Estado:** desenvolvimento ativo; sem release público.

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

## Verificação

O [Quality, run 414](https://github.com/matheus152523/ai-video-studio/actions/runs/47760325074) passou em API, desktop e verificações de pacote Linux, macOS e Windows. Após o squash, a [Quality 415](https://github.com/matheus152523/ai-video-studio/actions/runs/47764602068) da `main` e o SBOM 300 também passaram.

Nenhum pacote Python ou npm foi adicionado. Não foram medidos benchmarks de desempenho nem testada qualidade editorial em gravações reais ou em computadores físicos. Esses resultados automatizados não substituem tais avaliações.

## Limitações e riscos restantes

- Silêncio acústico não prova ausência de fala; voz baixa pode ficar abaixo do limiar e música/ruído podem impedir a detecção.
- RMS e pico são globais para a faixa selecionada, não uma curva temporal nem classificação de evento.
- Só a primeira faixa de áudio é analisada; faixas posteriores não participam.
- O cache mantém 10 variantes por mídia; tarefas mais antigas cujos resultados foram removidos respondem que o resultado expirou, e podem ser recalculadas.
- Tarefas ativas são marcadas como interrompidas se a API reiniciar; resultados completos permanecem reutilizáveis.
- Qualidade editorial em mídia real, consumo em computadores de referência, acessibilidade em runtime, revisão humana de SBOM/licenças, assinatura e atualização de instaladores seguem pendentes.

## Análise visual — experimental

A branch `codex/visual-scene-analysis` adiciona detecção local de mudanças de cena com o filtro `scdet` já disponível no FFmpeg. O worker analisa o primeiro stream de vídeo, reduz a imagem para no máximo 640×360, preserva ordem/timestamps de apresentação com normalização do primeiro frame, limita logs a 8 MiB, resultado a 20.000 eventos, concorrência via scheduler, cache a 10 variantes por mídia e timeout entre 5 e 60 minutos. Tarefas mostram progresso de decodificação e podem ser canceladas. A interface oferece sensibilidade, intervalo mínimo e navegação dos eventos no player; resultados podem ser comparados com silêncios medidos e segmentos da transcrição.

O [Quality run 419](https://github.com/matheus152523/ai-video-studio/actions/runs/47769773208) passou no HEAD `9de8a78`: suíte API (93 testes), testes visuais sintéticos em Linux/Windows/macOS, Node, build desktop e empacotamentos Linux/macOS/Windows. O benchmark naquele runner Ubuntu reportou 0,431–1,990 s em padrões H.264 sintéticos de 15/60 s, 720p/1080p (24,0×–51,3× tempo real); Python 3.11.18 e FFmpeg 8.0.1. O runner não informou modelo de CPU e não foi medida memória. Consulte a [tabela e limitações](ai/visual-scene-analysis.md#baseline-ci-registrada); esses números não representam máquina física ou mídia real.

Após o run 419, o [Quality run 420](https://github.com/matheus152523/ai-video-studio/actions/runs/47772062257), no HEAD `4ac3f05`, executou novas regressões e mostrou 0 falsos positivos e 1 falso negativo para vermelho→verde em fixture curto, tanto na sensibilidade 0,6 quanto em 0,9. A suíte API teve ainda 97 testes aprovados e 1 skip. O fixture anotado foi alinhado às regressões já aprovadas (vermelho→azul→verde, cortes de 1 s; duas fronteiras esperadas), e a CI do HEAD atual ainda precisa confirmar seus erros de detecção. O run 421 também falhou no build desktop porque `App.tsx` foi transferido como arquivo binário inválido; o arquivo está sendo restaurado do commit íntegro e será reenviado em UTF-8. Não declarar a CI atual aprovada até todas as verificações do novo HEAD terminarem. Run 419 não valida alterações posteriores. Rotação, VFR, offsets, múltiplos streams, mídia sem vídeo e métricas anotadas continuam sintéticas; qualidade em gravações reais e máquinas físicas segue pendente. Mudanças de iluminação e movimento podem gerar falsos positivos; transições graduais não são consideradas validadas.

## Próxima tarefa recomendada

Revisar o PR rascunho, aguardar a CI e executar o benchmark em computadores de referência. Depois, avaliar precisão/falsos positivos com amostras sintéticas anotadas e gravações autorizadas antes de considerar suporte validado ou estudar transições graduais.
