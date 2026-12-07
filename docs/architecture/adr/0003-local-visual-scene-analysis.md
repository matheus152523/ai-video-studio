# ADR 0003: Análise local de mudanças de cena

- Status: aceita para a primeira unidade experimental
- Data: 2026-12-07

## Contexto

O editor já depende do FFmpeg externo para mídia; a primeira análise visual precisa ser local, incremental, cancelável, multiplataforma e não adicionar um pacote Python grande sem ganho demonstrado. A unidade detecta fronteiras visuais e as apresenta na timeline da fonte; não decide se um momento é interessante.

## Opções avaliadas

| Opção | Precisão e sinais | CPU/memória | Licença e dependências | Compatibilidade e manutenção |
|---|---|---|---|---|
| FFmpeg `scdet` | MAFD entre frames com limiar configurável e score por frame; direto para cortes abruptos. Pode reagir a movimento/iluminação e não oferece um detector gradual confiável por si só. | Decodifica frame a frame; o pipeline limita o quadro de análise a 640×360 e só registra os frames aprovados. Custo real depende do codec, resolução, FPS e build. | Nenhum pacote adicional. A licença aplicável é a da build do FFmpeg instalada pelo usuário (LGPL/GPL conforme configuração). | Já é requisito do produto e possui builds nas plataformas-alvo; ainda depende de `scdet` estar incluído na build. Argumentos são executados como lista sem shell. |
| PySceneDetect | `ContentDetector` compara mudanças de conteúdo (incluindo diferenças HSV); oferece detector de transições graduais e limiares adaptativos com controles mais ricos. A precisão deve ser medida no corpus do produto. | Processa frames em fluxo e permite redução de resolução; adiciona overhead Python e do backend de vídeo. Não há benchmark comparável neste repositório. | BSD-3-Clause; requer pacote Python e backend, normalmente OpenCV ou PyAV, aumentando instalação e inventário. | APIs multiplataforma; mais dependências nativas e combinações de backend para manter/testar. |
| OpenCV | Biblioteca de visão geral; a aplicação teria de implementar e validar seu próprio detector por diferença/histograma ou algoritmo equivalente. | Decodifica em fluxo e dispõe de operações otimizadas; uso de CPU/RAM dependeria do algoritmo e backend escolhidos. Sem benchmark neste produto. | Apache-2.0 nas versões 4.5+; adiciona wheel/binários nativos e respectivas dependências. | Amplo suporte de plataforma, mas o detector e a manutenção ficariam sob responsabilidade do projeto. |

Fontes primárias: [filtros FFmpeg `scdet`](https://ffmpeg.org/ffmpeg-filters.html#scdet), [PySceneDetect API](https://www.scenedetect.com/docs/latest/api.html), [licença PySceneDetect](https://www.scenedetect.com/copyright/), [licença OpenCV](https://opencv.org/license/), [licenciamento FFmpeg](https://ffmpeg.org/legal.html).

## Decisão

Usar `scdet` do FFmpeg existente para cortes abruptos, sem nova dependência. Aplicar escala limitada antes da detecção; selecionar o primeiro stream de vídeo; usar timestamps de apresentação após normalizar o primeiro frame decodificado para zero; mapear sensibilidade de 0,1–0,9 a um threshold FFmpeg de 21,5–1,5; unir eventos dentro do intervalo mínimo e manter o de maior intensidade. Guardar resultados por hash, versão e configuração, com até 10 variantes por mídia. Tarefas são limitadas pelo scheduler, apresentam progresso, têm timeout, limite de log/resultados e cancelamento do subprocesso.

A primeira versão não tenta detectar dissolvências ou classificar interesse. A interface apresenta evidência revisável e permite navegar no player; eventos visuais podem ser consultados ao lado de silêncios medidos e segmentos transcritos, sem ranking multimodal.

## Validação e consequências

Testes sintéticos verificam cortes, ausência de mudança em cena estática/movimento pequeno, múltiplos eventos, offset temporal, cache, parâmetros inválidos e cancelamento. O script `scripts/benchmark_visual_analysis.py` gera uma matriz de durações/resoluções para registrar tempo real em hardware documentado. Benchmarks não foram executados no ambiente desta implementação; não há alegação de precisão editorial ou de desempenho em gravações reais.

Se `scdet` não existir na build instalada, a tarefa falha com mensagem acionável. Sensibilidade é uma relação prática com o threshold do FFmpeg, não uma garantia de precisão. Mudanças de iluminação, animações e movimento podem gerar falsos positivos; transições graduais podem gerar falsos negativos. O resultado permanece experimental até medir falsos positivos/negativos em mídia anotada, validar builds com/sem `scdet` e executar benchmarks em Windows, macOS e Linux.

