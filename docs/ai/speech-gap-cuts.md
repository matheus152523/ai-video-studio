# Sugestões para reduzir pausas

No editor, uma transcrição existente pode ser agrupada em intervalos de fala separados por pausas acima de um limiar configurável. O ajuste padrão é 1,5 s; cada intervalo pode receber uma margem de contexto antes e depois. Os timestamps e o conteúdo dos grupos aparecem para revisão antes de adicionar os intervalos à fila de montagem.

Sem uma análise acústica atual, a sugestão usa apenas início e fim dos segmentos da transcrição, como no comportamento anterior. Com análise atual, uma separação exige que uma pausa detectada pelo FFmpeg se sobreponha ao espaço entre dois segmentos e ultrapasse o limiar. O FFmpeg analisa a primeira faixa de áudio sem downmix e considera pausa apenas quando todos os canais ficam abaixo do limiar configurado. Os timestamps são preservados na linha do tempo da mídia.

Uma pausa acústica não prova que não há fala: voz baixa pode ficar abaixo do limiar e ruído ou música podem impedir sua detecção. A análise não classifica eventos e seus valores globais de RMS/pico não dizem onde a energia varia. Confira os intervalos no vídeo; ajuste parâmetros ou grupos manualmente. A fonte não é alterada.

A montagem aceita até 30 intervalos. Se a transcrição produzir mais grupos, aumente o limiar para unir mais segmentos antes de adicionar à fila. Consulte também [transcrição local](transcription.md), [análise de energia e silêncio](audio-energy-analysis.md) e [edição de intervalos](../installation.md).
