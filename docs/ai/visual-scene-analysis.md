# Análise local de mudanças de cena

## Estado e limites

Funcionalidade experimental. O motor usa o filtro `scdet` do FFmpeg para localizar mudanças visuais abruptas. Cada evento é uma fronteira candidata com intensidade de diferença entre frames; ele não indica relevância, qualidade, fala, emoção ou potencial de viralização. A revisão e a decisão de corte continuam com a pessoa editora.

O motor recebe o vídeo local sem enviar mídia pela rede. Analisa o primeiro stream de vídeo (`0:v:0`), aplica autorrotação padrão do FFmpeg, limita a imagem a 640×360 antes da detecção e processa frames em fluxo. O `setpts=PTS-STARTPTS` define o timestamp do primeiro frame decodificado como zero; os PTS dos frames seguintes são mantidos, inclusive para vídeo com FPS variável. Esses segundos são relativos ao início visual usado pelo player. Áudio, faixas de vídeo posteriores e seus offsets em relação à primeira faixa não alteram os marcadores. Arquivos com timestamps inconsistentes precisam ser conferidos no player.

`scdet` retorna score de mudança em porcentagem. O contrato entrega `intensity` normalizado para 0–1. Sensibilidade (0,1–0,9; padrão 0,6) mapeia para threshold FFmpeg `24 − 25 × sensitivity`; valor maior baixa o threshold. O intervalo mínimo (0,1–30 s; padrão 1 s) junta ocorrências próximas e preserva a de maior intensidade. Os tempos são arredondados para milissegundos. Eventos são `scene_change`; durações de transições graduais não são inferidas.

Movimento, animação, flashes e iluminação podem produzir falsos positivos; dissolvências e transições lentas podem não aparecer. Não há benchmark executado neste ambiente nem validação de precisão em mídia real. Veja o [ADR 0003](../architecture/adr/0003-local-visual-scene-analysis.md).

## API local

- `POST /api/v1/projects/{project_id}/media/{media_id}/visual-analysis` — body opcional: `{"sensitivity": 0.6, "minimum_event_gap_seconds": 1.0}`; responde `202` com o registro da tarefa. A mesma tarefa ativa com igual conteúdo/configuração é reutilizada.
- `GET /api/v1/tasks/{task_id}` — estado e progresso real de decodificação.
- `GET /api/v1/tasks/{task_id}/visual-analysis` — contrato `VisualAnalysisTaskRead`; resultado aparece quando a tarefa conclui.
- `POST /api/v1/tasks/{task_id}/cancel` — cancela uma tarefa em espera ou interrompe o subprocesso FFmpeg em execução.

Formato do resultado: identificador da mídia, versão/configuração do analisador, duração, lista de eventos (`timestamp_seconds`, `event_type`, `intensity`, `duration_seconds`), método/faixa/base temporal em `evidence`, limitações e sinal `cached`. Erros não incluem caminho local.

## Persistência, cache e recursos

As tabelas SQLite `visual_analysis_jobs` e `visual_analysis_cache` são criadas sem alterar tabelas existentes. A chave de cache contém identidade/hash do conteúdo, versão do analisador, sensibilidade e intervalo mínimo. Até 10 variantes recentes são retidas por mídia; exclusão do projeto/mídia apaga os resultados relacionados. Se uma variante foi removida, a solicitação recalcula.

O motor usa o scheduler local compartilhado, FFmpeg como lista de argumentos sem shell e whitelist de protocolos `file,pipe,crypto,data`. O log temporário tem limite de 8 MiB, o resultado tem limite de 20 mil eventos e o timeout varia de 5 a 60 minutos conforme a duração. Escala limitada e fluxo incremental evitam manter todos os frames na memória. Cancelamento envia terminate e escala para kill após 3 segundos. Um reinício marca a tarefa em execução como interrompida; resultados completos em cache podem ser reabertos.

## Testes e benchmark

O teste automatizado gera mídia FFV1 sintética local para cortes de cores, três cenas, cena preta estática, padrão em movimento pequeno, FPS/resolução distintos, PTS variáveis e deslocados, cache e validação de parâmetros. Também verifica arquivo sem stream de vídeo e cancelamento real do subprocesso.

Para registrar benchmark reproduzível, use Python 3.11+, FFmpeg com `libx264` e `scdet`, execute a partir de `services/api`:

```powershell
python ../../scripts/benchmark_visual_analysis.py
```

O script gera padrões sintéticos de 15 e 60 segundos em 1280×720 e 1920×1080 e reporta sistema operacional, Python, tamanho do arquivo, tempo de análise, fator de tempo real e eventos. Compare resultados apenas em hardware/versões de FFmpeg anotados. A matriz sintética mede custo e não qualidade editorial.

O workflow Quality executa esse script após a suíte API; a saída JSON fica no log do job `api`. Essa medida descreve apenas o runner Ubuntu hospedado pelo GitHub. Compare também em computadores de referência Windows/macOS/Linux antes de usar o resultado para dimensionar recursos do produto.

Pendências: rodar e publicar resultados em hardware de referência Windows/macOS/Linux, medir falso positivo/negativo com exemplos anotados, verificar filtro em builds FFmpeg sem `scdet`, exercitar VFR/rotação e offsets multimídia em amostras dedicadas e avaliar detecção gradual antes de prometer suporte.

