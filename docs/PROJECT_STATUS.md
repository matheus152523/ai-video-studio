# Estado do projeto

**Atualizado:** 2026-12-07  
**Repositório:** [matheus152523/ai-video-studio](https://github.com/matheus152523/ai-video-studio)  
**Estado:** desenvolvimento ativo; sem release público.

## Arquitetura e capacidades

Shell Tauri/Rust, interface React/TypeScript e API local FastAPI/Python. SQLite armazena projetos, mídia, tarefas, transcrições, cache e exports. FFmpeg/ffprobe são instalados separadamente. faster-whisper e Ollama são integrações opcionais locais; não há upload obrigatório nem download silencioso de modelos.

O produto já oferece importação local, transcrição e revisão, busca, sugestões de trechos, cortes e montagens, legendas, reenquadramento manual, mixagem de áudio adicional, dissolvência, velocidade/perfis H.264, biblioteca, coleções e backup ZIP. Veja o [README](../README.md) e o [changelog](../CHANGELOG.md).

## Auditoria acústica — PR #1

O [PR #1](https://github.com/matheus152523/ai-video-studio/pull/1) na branch `codex/audio-silence-analysis` está pronto para revisão humana e não foi mesclado. A revisão encontrou riscos de timestamp ao redefinir PTS/downmix de estéreo, corrida entre tarefa enfileirada e cancelamento, logs sem limite, cache sem limite por configuração e resultados concluídos que não eram restaurados ao reabrir projeto.

Correções aplicadas:
- Analisa a primeira faixa de áudio sem downmix e preserva PTS da linha do tempo com `-copyts`; silenciamento exige todos os canais abaixo do limiar.
- Limita logs temporários a 8 MiB, saída a 20.000 intervalos e timeout a 5–60 minutos; cancela FFmpeg com terminate e escalada para kill.
- Serializa o início e o cache fast path com `BEGIN IMMEDIATE`, evitando que uma tarefa cancelada volte a executar; preserva o estado cancelado em falhas.
- Versão do analisador `ffmpeg-silencedetect-v2` invalida o cache antigo; mantém até 10 configurações por mídia.
- Ao reabrir um projeto, restaura resultados concluídos disponíveis; impede chamadas duplicadas no início da análise.
- Aumenta a cobertura sintética para silêncio total, intervalos iniciais/intermediários/finais, tom, ruído, estéreo, duração divergente, offset de timestamps, concorrência, cache, restart e cancelamento.

## Verificação

O [Quality, run 413](https://github.com/matheus152523/ai-video-studio/actions/runs/47759207129) passou em todos os jobs: 78 testes API, 15 testes Node, build do desktop e builds/verificações de pacote Linux, macOS e Windows. O teste de cancelamento do FFmpeg real usa sinalização POSIX no job de API; os testes de pacote confirmam instalação/sidecar em cada sistema. O pytest reportou um aviso de depreciação de integração Starlette/httpx; não causou falha.

Nenhum pacote Python ou npm foi adicionado. Não foram medidos benchmarks de desempenho nem testada qualidade editorial em gravações reais ou em computadores físicos. Esses resultados automatizados não substituem tais avaliações.

## Limitações e riscos restantes

- Silêncio acústico não prova ausência de fala; voz baixa pode ficar abaixo do limiar e música/ruído podem impedir a detecção.
- RMS e pico são globais para a faixa selecionada, não uma curva temporal nem classificação de evento.
- Só a primeira faixa de áudio é analisada; faixas posteriores não participam.
- O cache mantém 10 variantes por mídia; tarefas mais antigas cujos resultados foram removidos respondem que o resultado expirou, e podem ser recalculadas.
- Tarefas ativas são marcadas como interrompidas se a API reiniciar; resultados completos permanecem reutilizáveis.
- Qualidade em mídia real, consumo de hardware, acessibilidade em runtime, revisão humana de SBOM/licenças, assinatura e atualização de instaladores seguem pendentes.
- Análise visual, fusão multimodal, reenquadramento automático, timeline multipista, plugins e integrações externas não estão implementados.

## Aprovação necessária e próxima tarefa

Manter o PR em revisão até conclusão de auditoria e documentação. O merge do PR #1 exige autorização humana explícita. Só depois do merge autorizado atualizar `main` e criar a branch `codex/visual-scene-analysis` para a primeira unidade de mudanças de cena local; não desenvolver essa etapa na main nem misturá-la ao PR #1.
