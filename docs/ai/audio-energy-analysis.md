# Análise local de energia e silêncio

A análise usa FFmpeg instalado no sistema e lê a primeira faixa de áudio do arquivo. O filtro silencedetect localiza períodos em que todos os canais dessa faixa ficam abaixo do limiar pelo tempo mínimo; o áudio não é convertido para mono. astats retorna RMS e pico gerais da faixa, não uma curva por janela. A taxa é reduzida a 8 kHz para a análise. Os timestamps do áudio são preservados na linha do tempo do arquivo (-copyts) e limitados à duração da mídia.

O processamento é local, sem modelo ou serviço remoto. Cada tarefa pode ser cancelada; subprocessos recebem terminate e, se necessário, kill. A captura de log temporária tem limite de 8 MiB e o resultado aceita no máximo 20 mil intervalos. Uma análise que ultrapasse esses limites falha com mensagem clara, em vez de guardar logs ou resultados sem limite. O tempo limite é proporcional à duração, com mínimo de cinco minutos e máximo de uma hora.

O cache é identificado pelo conteúdo da mídia, versão do analisador, limiar e duração mínima. A versão atual é ffmpeg-silencedetect-v2, que invalida resultados da versão anterior. A inicialização do banco continua idempotente; tarefas que estavam em execução quando a API reinicia são marcadas como interrompidas, e o próximo pedido pode reutilizar o cache concluído.

As pausas são combinadas com timestamps de uma transcrição existente para revisar sugestões de corte. Uma separação no modo acústico exige uma pausa detectada no espaço entre dois segmentos acima do limiar de pausa configurado. Sem análise atual, o editor mantém o agrupamento anterior baseado apenas nos timestamps. Ao reabrir um projeto, o editor restaura a análise concluída mais recente disponível.

Silêncio acústico não significa ausência de fala. Ruído de fundo pode evitar a detecção; áudio baixo pode ficar abaixo do limiar; música e efeitos também afetam os resultados. A faixa de áudio selecionada, seus canais e seus timestamps podem divergir da imagem. RMS e pico globais não localizam intensidade no tempo nem classificam fala, risadas, música ou eventos. Revise os intervalos antes de enviá-los à montagem; a fonte original não é alterada.

Parâmetros suportados: limiar de -80 a -10 dBFS (padrão -42 dBFS) e duração mínima de 0,1 a 30 s (padrão 0,25 s). Os testes automatizados usam áudio sintético para cobrir tom, silêncio total, pausas iniciais/intermediárias/finais, ruído, estéreo, deslocamento temporal, cache, concorrência, cancelamento e falhas.
