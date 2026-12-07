# Sugestões para reduzir pausas

No editor, uma transcrição existente pode ser agrupada em intervalos de fala separados por pausas acima de um limiar configurável. O ajuste padrão é 1,5 s; cada intervalo pode receber uma margem de contexto antes e depois. Os timestamps e o conteúdo dos grupos aparecem para revisão antes de adicionar os intervalos à fila de montagem.

Sem análise de áudio, o agrupamento usa início e fim dos segmentos de transcrição, como referência. A ação **Medir energia e silêncios** executa FFmpeg local para calcular RMS e pico gerais e detectar intervalos abaixo do limiar dBFS durante a duração mínima escolhida. Com um resultado atual, uma divisão só é sugerida quando um silêncio medido cruza o espaço entre dois segmentos e supera o limiar de pausa. Isso compara a evidência acústica com a referência anterior por timestamps, sem alterar a fonte. RMS e pico são estatísticas do arquivo inteiro, não uma curva de energia por quadro.

A análise de energia e silêncio real é descrita em [análise local de energia](audio-energy-analysis.md). A montagem aceita até 30 intervalos. Se a transcrição produzir mais grupos, aumente o limiar para unir mais segmentos antes de adicionar à fila. Consulte também [transcrição local](transcription.md) e [edição de intervalos](../installation.md).
