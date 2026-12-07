# ADR 0002: Análise local de energia e silêncio

- Status: Aceita
- Data: 2026-12-07

## Contexto

As sugestões existentes agrupam segmentos pela diferença entre timestamps da transcrição. Essa diferença não prova que houve silêncio. A primeira unidade acústica deve complementar o fluxo atual sem exigir modelo ou dependência Python adicional, preservando a linha do tempo e canais da mídia.

## Decisão

Usar filtros nativos do FFmpeg já instalado pelo usuário: silencedetect para períodos abaixo do limiar dBFS e astats para métricas globais e por janelas. Analisar a primeira faixa de áudio sem downmix, exigir silêncio em todos os canais e manter os timestamps do arquivo com -copyts. As métricas globais são preservadas; RMS e pico por janela são evidências de amplitude, sem classificar fala ou eventos. A janela é configurável de 0,25 a 5 s (padrão 1 s), com piso de -120 dBFS para silêncio digital. Variações de pelo menos 6 dB são descritas como aumento ou queda, sem alegação de calibração editorial.

Executar como tarefa local cancelável, usar protocolos restritos, timeout proporcional, captura de log limitada a 8 MiB e no máximo 20 mil intervalos. Guardar até 10 variantes recentes por mídia em cache SQLite, identificadas por conteúdo, versão e configuração; se um resultado antigo for removido, uma nova solicitação o calcula novamente. Incrementar a versão do analisador quando semântica de timestamps, canais ou métricas mudar. Com resultado atual, combinar intervalos medidos com os timestamps existentes; sem ele, manter o agrupamento por timestamps.

## Consequências e limites

Não é introduzido pacote de análise de áudio adicional. Uma faixa estéreo não é reduzida a mono; ainda assim, o limiar não distingue fala, música ou eventos. As curvas temporais não foram avaliadas em gravações reais e não comprovam relevância editorial. Ruído, faixa de áudio com atraso ou duração diferente da imagem e timestamps incomuns exigem revisão visual. Resultados são revisáveis e não alteram a fonte.
