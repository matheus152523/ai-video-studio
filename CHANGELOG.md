# Changelog

Mudanças relevantes do AI Video Studio.

## Ainda sem versão publicada — estado atual em desenvolvimento

### Adicionado
- Biblioteca local de projetos, importação de arquivos, prévia e exportação de cortes MP4.
- Transcrição opcional com faster-whisper instalado localmente, revisão de segmentos e exportação de SRT/VTT.
- Pesquisa literal em transcrições já processadas e sugestões experimentais explicadas por regras de texto.
- Diagnóstico informativo de CPU, memória, disco e GPUs NVIDIA detectadas.
- Rascunhos locais de intervalos de corte com salvamento automático.
- Formatos de saída original, vertical 9:16, horizontal 16:9 e quadrado 1:1.
- Builds CI dos instaladores Debian, MSI e DMG, com verificação de pacote.
- Análise contextual opcional de transcrições com Ollama local, tarefas canceláveis e cache reutilizável sem o modelo ativo.
- Exportação SRT/VTT alinhada ao intervalo e ao tempo de cada corte.

### Limitações conhecidas
- Formatos diferentes do original usam ajuste central proporcional com barras pretas; não há rastreamento de rosto nem reposicionamento inteligente.
- A triagem por regras é experimental; o ranking contextual opcional analisa texto com um modelo local. Nenhum deles analisa áudio ou imagem nem prevê viralidade.
- A pesquisa é literal, não semântica.
- Não há importação por URL, OAuth de Twitch/Kick/YouTube, captura de lives, timeline multipista, plugins ou automações visuais.
- Não existe release público ou instalador assinado. Builds de CI são artefatos temporários de revisão; o app instalado não passou por teste GUI em máquinas reais.
- FFmpeg/ffprobe e pesos do modelo são instalados separadamente.
