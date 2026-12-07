# Análise local de energia e silêncio

A análise usa FFmpeg instalado no sistema. O filtro `silencedetect` procura trechos abaixo de um limiar dBFS por uma duração mínima; `astats` mede RMS e pico gerais. O processamento é local, sem modelo de IA ou serviço remoto. O resultado é armazenado em cache pela mídia, versão do analisador, limiar e duração mínima. Cada tarefa pode ser cancelada, inclusive enquanto FFmpeg está decodificando. Arquivos sem faixa de áudio são rejeitados antes de iniciar.

A análise de energia se combina com os timestamps de uma transcrição existente para revisar sugestões de corte. Um intervalo só é separado no modo de áudio quando há silêncio medido no espaço entre dois segmentos e esse silêncio supera o limiar de pausa configurado. Sem resultado atual, o editor mantém o agrupamento anterior baseado somente nos timestamps.

A medição informa RMS e pico para o arquivo inteiro, não uma curva de energia temporal. Ela detecta silêncio acústico, mas não classifica fala, risadas, música ou outros eventos. Um limiar inadequado pode interpretar áudio muito baixo como silêncio; revise cada intervalo antes de enviar à montagem. A fonte original não é alterada.

Parâmetros suportados: limiar de -80 a -10 dBFS (padrão -42 dBFS) e duração mínima de 0,1 a 30 s (padrão 0,25 s). O CI verifica a detecção com uma forma de onda sintética e exercita cache, cancelamento e ausência de áudio.
