# Velocidade de reprodução

Cortes e montagens podem ser exportados entre 0,5× e 2× da velocidade original. O processamento ocorre localmente pelo FFmpeg. Vídeo, áudio original, faixa adicional mixada e legendas queimadas são ajustados juntos, preservando a sincronização. A exportação SRT/VTT do corte também recalcula os timestamps. A duração exibida no app corresponde ao arquivo exportado. O player da mídia original acompanha a velocidade selecionada para facilitar a revisão.

Em montagens, todos os itens da fila precisam usar a mesma velocidade. A faixa permitida evita valores extremos e corresponde ao intervalo aceito pelo filtro de áudio do FFmpeg usado pelo aplicativo. A velocidade não altera a mídia fonte. A prévia altera apenas a reprodução no player; o arquivo original continua intacto.
