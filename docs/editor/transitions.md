# Transições da montagem

Montagens podem usar corte seco ou dissolvência entre intervalos. Corte seco é o padrão. A dissolvência usa FFmpeg local e sobrepõe os últimos/primeiros quadros e o áudio dos intervalos adjacentes; duração permitida: 0,05 a 1 segundo, sempre menor que cada intervalo. A sobreposição é subtraída da duração final. Legendas queimadas e SRT/VTT usam os mesmos offsets. Não há transições configuráveis por par de intervalos nem efeitos adicionais.
