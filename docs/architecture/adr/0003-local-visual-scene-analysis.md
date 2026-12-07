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

Usar `scdet` do FFmpeg existente para cortes abruptos, sem nova dependência. Aplicar escala limitada antes da detecção; selecionar o primeiro stream de vídeo; usar timestamps de apresentação após normalizar o primeiro frame decodificado para zero; mapear sensibilidade de 0,1–0,9 a um threshold FFmpeg de 21,5–1,5; associar score ao registro do mesmo frame, ignorar PTS inválidos/negativos/fora de ordem, unir eventos dentro do intervalo mínimo e manter o de maior intensidade. Guardar resultados por hash, versão e configuração, com até 10 variantes por mídia. Tarefas são limitadas pelo scheduler, apresentam progresso, têm timeout, limite de log/resultados e encerram o subprocesso também após erro de acompanhamento.

A primeira versão não tenta detectar dissolvências ou classificar interesse. A interface apresenta evidência revisável e permite navegar no player; eventos visuais podem ser consultados ao lado de silêncios medidos e segmentos transcritos, sem ranking multimodal.

## Validação e consequências

O Quality run 422 passou na suíte API (98 aprovados, 1 skip), testes visuais Windows/macOS (20 aprovados, 1 skip por plataforma), testes Node (15) e build desktop; empacotamentos/instalações Debian, MSI e DMG também passaram. O benchmark sintético no runner Ubuntu (Python 3.11.18, FFmpeg 8.0.1, H.264/libx264, 30 FPS, preset ultrafast, CRF 30) mediu 0,466–2,304 s para padrões `testsrc2` de 15/60 s em 720p/1080p. O runner não reportou modelo de CPU; RSS não foi medido. É uma observação de custo sintético, sem extrapolação para mídia real ou máquinas físicas.

A suíte verifica VFR, PTS deslocados, primeiro de múltiplos streams, áudio sem vídeo, rotação quando suportada, cancelamento/encerramento de subprocesso e um fixture anotado simples com 0 falsos positivos/0 falsos negativos na tolerância definida. Um fixture vermelho→verde mais curto, contudo, teve 1 falso negativo em duas sensibilidades; não há estimativa geral de precisão. A CI não prova precisão editorial nem substitui testes em gravações autorizadas e computadores físicos.

Se `scdet` não existir na build instalada, a tarefa falha com mensagem acionável. Sensibilidade é uma relação prática com o threshold do FFmpeg, não uma garantia de precisão. Mudanças de iluminação, animações e movimento podem gerar falsos positivos; transições graduais podem gerar falsos negativos. O resultado permanece experimental até avaliações em gravações anotadas e autorizadas e benchmarks em computadores de referência Windows, macOS e Linux. A execução CI em plataformas hospedadas não substitui testes do app instalado em máquinas reais.
