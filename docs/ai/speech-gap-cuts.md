# Sugestões para reduzir pausas

No editor, uma transcrição existente pode ser agrupada em intervalos de fala separados por pausas acima de um limiar configurável. O ajuste padrão é 1,5 s; cada intervalo pode receber uma margem de contexto antes e depois. Os timestamps e o conteúdo dos grupos aparecem para revisão antes de adicionar os intervalos à fila de montagem.

A sugestão usa apenas o início e o fim dos segmentos de transcrição. Ela não analisa energia ou forma de onda do áudio e pode deixar de perceber pausas que a transcrição não registrou. Confira cada trecho no vídeo; ajuste o limiar, a margem ou os intervalos manualmente. A fonte não é alterada.

A montagem aceita até 30 intervalos. Se a transcrição produzir mais grupos, aumente o limiar para unir mais segmentos antes de adicionar à fila. Consulte também [transcrição local](transcription.md) e [edição de intervalos](../installation.md).
