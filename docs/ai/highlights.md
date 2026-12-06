# Análise de trechos

## Triagem por regras, sem modelo

A interface sempre pode mostrar até cinco segmentos com sinais simples de texto: pontuação de pergunta/ênfase e uma lista pequena de expressões em português, inglês e espanhol. É uma triagem transparente, não um modelo treinado nem uma previsão de desempenho.

## Ranking contextual opcional com Ollama local

A pessoa pode configurar um modelo que já esteja instalado no Ollama e iniciar uma análise da transcrição guardada localmente. O app consulta a lista de modelos locais e envia os segmentos ao serviço em 127.0.0.1:11434. A funcionalidade não baixa modelos, não chama APIs remotas e continua opcional. Use um modelo que esteja realmente instalado no computador e revise a origem, licença e requisitos dele. Veja a documentação oficial da [API do Ollama](https://github.com/ollama/ollama/blob/main/docs/api.md): a análise usa a lista local de modelos e chat com saída estruturada.

Antes de iniciar a API, defina a variável de ambiente com o nome/tag local:

~~~powershell
$env:AI_VIDEO_STUDIO_OLLAMA_MODEL = "nome-do-modelo:tag"
~~~

Reinicie a API se alterar essa variável. O nome configurado precisa aparecer entre os modelos locais do Ollama. O app nunca puxa o modelo automaticamente.

O trabalho aparece na fila local e pode ser cancelado; o cancelamento é verificado entre trechos enviados ao modelo, então a solicitação atual pode terminar primeiro. Resultados são guardados no SQLite local por hash da transcrição, digest do modelo e versão do analisador. O app tenta carregar o resultado guardado antes de iniciar outro pedido ao modelo, então é possível rever o cache com Ollama desligado. Editar um segmento remove o cache antigo. Excluir o projeto remove os registros em cascata.

A análise recebe transcrições em lotes com sobreposição para manter algum contexto entre limites. Ela retorna até cinco sugestões deduplicadas. Cada resultado mostra trecho, categoria, estimativa editorial de 0–100 e justificativa curta. Os índices e timestamps são validados contra a transcrição; sugestões inválidas são descartadas. A pontuação é a avaliação do modelo, não uma medida de retenção, viralidade ou qualidade garantida. A ação “Adicionar à sequência” coloca a sugestão na fila do editor; segmentos individuais da transcrição também podem ser adicionados para montar uma sequência, com o conteúdo entre eles omitido.

O sistema envia texto da transcrição ao servidor Ollama local. A aplicação não faz requisição externa para esta análise; confirme, porém, que o serviço configurado e o modelo são locais antes de enviar texto. Modelos variam em qualidade, idioma, memória e licença. Saídas podem errar, perder contexto ou sugerir cortes inadequados; confira o trecho no vídeo e ajuste o intervalo manualmente.

## Cache, privacidade e limitações

- Cache isolado por transcrição, conteúdo, digest do modelo e versão do analisador.
- Alteração de texto invalida o cache correspondente.
- Os resultados ficam no banco local do projeto e não são publicados.
- Não há análise de áudio, imagem, rosto, emoção ou gameplay nesta etapa.
- Transcrição longa pode levar minutos e depender de memória/velocidade do computador.
- O serviço Ollama precisa estar rodando em loopback; modelo não configurado, ausente ou indisponível produz erro visível e não recorre a serviços remotos.
