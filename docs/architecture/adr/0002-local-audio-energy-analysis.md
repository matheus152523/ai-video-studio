# ADR 0002: Análise local de energia e silêncio

- Status: Aceita
- Data: 2026-12-07

## Contexto

As sugestões existentes agrupam segmentos pela diferença entre timestamps da transcrição. Elas podem sugerir intervalos longos quando o áudio contém fala baixa ou ruído e não oferecem evidência acústica. A primeira unidade multimodal precisa complementar o fluxo atual sem exigir modelo ou dependência Python adicional.

## Decisão

Usar filtros nativos do FFmpeg instalado pelo usuário: `silencedetect` para localizar períodos abaixo de um limiar dBFS e `astats` para RMS e pico gerais. Executar em tarefa local cancelável, limitar protocolos de entrada, guardar resultados em cache SQLite pela mídia e configuração, e combinar silêncios com os timestamps existentes somente na camada de sugestões. Sem resultado acústico atual, manter o agrupamento anterior.

## Consequências e limites

Não é introduzido pacote de análise de áudio adicional. O cálculo não classifica fala, música ou eventos e as medidas RMS/pico são globais; não há curva temporal por janela. A detecção depende do limiar escolhido. A mídia sem faixa de áudio é rejeitada. Os resultados são revisáveis e não alteram a fonte.
