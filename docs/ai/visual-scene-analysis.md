# Análise local de mudanças de cena

## Estado e limites

Funcionalidade experimental. O motor usa o filtro `scdet` do FFmpeg para localizar mudanças visuais abruptas. Cada evento é uma fronteira candidata com intensidade de diferença entre frames; ele não indica relevância, qualidade, fala, emoção ou potencial de viralização. A revisão e a decisão de corte continuam com a pessoa editora.

O motor recebe o vídeo local sem enviar mídia pela rede. Analisa o primeiro stream de vídeo (`0:v:0`), aplica autorrotação padrão do FFmpeg, limita a imagem a 640×360 antes da detecção e processa frames em fluxo. O `setpts=PTS-STARTPTS` define o timestamp do primeiro frame decodificado como zero; os PTS dos frames seguintes são mantidos, inclusive para vídeo com FPS variável. Esses segundos são relativos ao início visual usado pelo player. Áudio, faixas de vídeo posteriores e seus offsets em relação à primeira faixa não alteram os marcadores. Arquivos com timestamps inconsistentes precisam ser conferidos no player.

`scdet` retorna score de mudança em porcentagem. O parser associa cada score ao registro do mesmo frame, descarta PTS negativos, inválidos, fora da duração ou fora de ordem e conserva eventos em ordem cronológica. O contrato entrega `intensity` normalizado para 0–1. Sensibilidade (0,1–0,9; padrão 0,6) mapeia para threshold FFmpeg `24 − 25 × sensitivity`; valor maior baixa o threshold. O intervalo mínimo (0,1–30 s; padrão 1 s) junta ocorrências próximas e preserva a de maior intensidade. Os tempos são arredondados para milissegundos. Eventos são `scene_change`; durações de transições graduais não são inferidas.

Movimento, animação, flashes e iluminação podem produzir falsos positivos; dissolvências e transições lentas podem não aparecer. Não há benchmark executado neste computador nem validação de precisão em gravações reais. A CI mede tempo em vídeo sintético e contém um fixture visual anotado com fronteiras esperadas; esses resultados não substituem avaliação independente em material real. Veja o [ADR 0003](../architecture/adr/0003-local-visual-scene-analysis.md).

## API local

- `POST /api/v1/projects/{project_id}/media/{media_id}/visual-analysis` — body opcional: `{"sensitivity": 0.6, "minimum_event_gap_seconds": 1.0}`; responde `202` com o registro da tarefa. A mesma tarefa ativa com igual conteúdo/configuração é reutilizada.
- `GET /api/v1/tasks/{task_id}` — estado e progresso real de decodificação.
- `GET /api/v1/tasks/{task_id}/visual-analysis` — contrato `VisualAnalysisTaskRead`; resultado aparece quando a tarefa conclui.
- `POST /api/v1/tasks/{task_id}/cancel` — cancela uma tarefa em espera ou interrompe o subprocesso FFmpeg em execução.

Formato do resultado: identificador da mídia, versão/configuração do analisador, duração, lista de eventos (`timestamp_seconds`, `event_type`, `intensity`, `duration_seconds`), método/faixa/base temporal em `evidence`, limitações e sinal `cached`. Erros não incluem caminho local.

## Persistência, cache e recursos

As tabelas SQLite `visual_analysis_jobs` e `visual_analysis_cache` são criadas sem alterar tabelas existentes. A chave de cache contém identidade/hash do conteúdo, versão do analisador, sensibilidade e intervalo mínimo. Até 10 variantes recentes são retidas por mídia; exclusão do projeto/mídia apaga os resultados relacionados. Se uma variante foi removida, a solicitação recalcula.

O motor usa o scheduler local compartilhado, FFmpeg como lista de argumentos sem shell e whitelist de protocolos `file,pipe,crypto,data`. O log temporário tem limite de 8 MiB, o resultado tem limite de 20 mil eventos e o timeout varia de 5 a 60 minutos conforme a duração. Escala limitada e fluxo incremental evitam manter todos os frames na memória. Cancelamento e falhas durante o acompanhamento encerram o processo com terminate e escalam para kill após 3 segundos. Um reinício marca a tarefa em execução como interrompida; resultados completos em cache podem ser reabertos.

## Testes e benchmark

Os testes automatizados geram mídia FFV1 sintética local para cortes de cores, três cenas, cena preta estática, padrão em movimento pequeno, FPS/resolução distintos, PTS variáveis e deslocados, múltiplos streams, cache e validação de parâmetros. Um fixture anotado usa vermelho→azul→verde, com fronteiras esperadas em 1 e 2 s; calcula falsos positivos/falsos negativos com tolerância de 0,15 s e exige 0/0 neste fixture sintético simples. No run 420, outro fixture curto vermelho→verde→azul→branco deixou de detectar a fronteira vermelho→verde mesmo com sensibilidade 0,9 (1 falso negativo e 0 falso positivo); esse resultado isolado não é uma taxa geral, mas permanece como limitação observada, sem alegação de precisão em gravações. Também se verifica mídia somente de áudio, arquivo corrompido, cancelamento real, encerramento do processo se o callback falhar, timestamps inválidos e rotação quando a build FFmpeg consegue escrever o fixture. O teste de rotação pula explicitamente se o FFmpeg não preservar os metadados.

Para registrar benchmark reproduzível, use Python 3.11+, FFmpeg com `libx264` e `scdet`, execute a partir de `services/api`:

```powershell
python ../../scripts/benchmark_visual_analysis.py
```

O script gera padrões `testsrc2` sintéticos de 15 e 60 segundos em 1280×720 e 1920×1080 a 30 FPS, codificados com H.264/libx264, preset ultrafast e CRF 30. Reporta sistema operacional, processador informado pelo sistema, Python, FFmpeg, codec, preset, CRF, FPS, resolução, duração, tamanho do arquivo, tempo de análise e eventos. Compare resultados apenas em hardware/versões de FFmpeg anotados. A matriz sintética mede custo e não qualidade editorial.

O workflow Quality executa esse script após a suíte API; a saída JSON fica no log do job `api`. Essa medida descreve apenas o runner Ubuntu hospedado pelo GitHub. Compare também em computadores de referência Windows/macOS/Linux antes de usar o resultado para dimensionar recursos do produto.

### Baseline CI histórica — run 419

Execução em 2026-12-07, [Quality run 419](https://github.com/matheus152523/ai-video-studio/actions/runs/47769773208), runner Ubuntu 26.04 hospedado pelo GitHub, kernel Linux 7.0.0-1020-azure x86_64, Python 3.11.18 e FFmpeg 8.0.1-3ubuntu2. O runner não informou modelo de CPU (`platform.processor()` veio vazio). Medida de parede para somente a análise, após gerar cada arquivo sintético `testsrc2` e codificá-lo como H.264 ultrafast:

| Duração | Resolução | Tamanho gerado | Tempo de análise | Fator tempo real | Eventos |
|---:|---:|---:|---:|---:|---:|
| 15 s | 1280×720 | 8.686.731 bytes | 0,431 s | 34,831× | 0 |
| 15 s | 1920×1080 | 17.900.396 bytes | 0,625 s | 24,001× | 0 |
| 60 s | 1280×720 | 34.853.096 bytes | 1,169 s | 51,313× | 0 |
| 60 s | 1920×1080 | 71.738.768 bytes | 1,990 s | 30,158× | 0 |

Os padrões contêm movimento sintético simples e nenhuma mudança abrupta; os quatro resultados sem eventos são esperados. Esses tempos medem somente esse runner e codec/padrão altamente compressível; não predizem desempenho em gravações reais, codecs diferentes ou computadores do usuário. O benchmark não mede RSS/memória.

### Baseline CI atualizada — run 422

Execução em 2026-12-07, [Quality run 422](https://github.com/matheus152523/ai-video-studio/actions/runs/47773294483), runner Ubuntu 26.04.1 hospedado pelo GitHub, kernel Linux 7.0.0-1020-azure x86_64, Python 3.11.18 e FFmpeg 8.0.1-3ubuntu2. O campo de CPU permaneceu vazio (`platform.processor()`); RSS/memória não foi medida. Os padrões `testsrc2` foram codificados em H.264/libx264, 30 FPS, preset ultrafast e CRF 30. Tempos de parede medem somente a etapa de análise:

| Duração | Resolução | Codec / FPS | Tamanho gerado | Tempo de análise | Fator tempo real | Eventos |
|---:|---:|---|---:|---:|---:|---:|
| 15 s | 1280×720 | H.264 / 30 | 8.686.731 bytes | 0,466 s | 32,182× | 0 |
| 15 s | 1920×1080 | H.264 / 30 | 17.900.396 bytes | 0,700 s | 21,420× | 0 |
| 60 s | 1280×720 | H.264 / 30 | 34.853.096 bytes | 1,381 s | 43,439× | 0 |
| 60 s | 1920×1080 | H.264 / 30 | 71.738.768 bytes | 2,304 s | 26,047× | 0 |

São vídeos artificiais curtos com nenhum corte esperado; os quatro resultados com zero eventos são esperados. Isso é custo de análise neste runner, não uma previsão para mídia real nem uma medição em computador físico.

Pendências: rodar e publicar resultados em computadores de referência Windows/macOS/Linux; avaliar falsos positivos e negativos em gravações anotadas e autorizadas; verificar builds FFmpeg sem `scdet`; e avaliar detecção gradual antes de prometer suporte. Rotação, VFR, offset, streams múltiplos e ausência de vídeo têm cobertura sintética na CI, mas não validação abrangente em formatos reais de câmera.
