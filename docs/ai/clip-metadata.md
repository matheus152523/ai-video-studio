# Metadados locais para cortes

A partir de uma sugestão contextual da transcrição, escolha um intervalo e gere três títulos alternativos, descrição curta, hashtags, palavras-chave, classificação e uma ideia de thumbnail. Estilos disponíveis: claro, curiosidade sem clickbait, informativo e leve quando o conteúdo permitir.

A geração usa o modelo Ollama configurado para a análise contextual, já instalado e executado em 127.0.0.1:11434. O texto usado é somente o dos segmentos que cruzam o intervalo escolhido, com limites de tamanho. O adaptador instrui o modelo a tratar a transcrição como dado não confiável, preservar o contexto e não inventar nomes, fatos ou resultados. A resposta estruturada é validada antes de ser armazenada. Nenhuma proposta é publicada automaticamente.

Antes de usar os resultados, confira o texto e compare com o vídeo. O modelo pode produzir títulos imprecisos, hashtags pouco úteis ou ideias de thumbnail inadequadas. As propostas ficam em cache local por conteúdo da transcrição, modelo, intervalo e estilo; editar a transcrição invalida o cache daquele conteúdo. A resposta pode demorar, pois a inferência acontece no dispositivo.

A funcionalidade não analisa imagem para thumbnails, não cria a imagem da thumbnail, não traduz metadados nem publica em plataformas. É uma sugestão textual para revisão. Veja também [análise local de trechos](highlights.md) e [limites das integrações oficiais](../integrations/README.md).
