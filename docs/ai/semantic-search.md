# Busca semântica local

A busca semântica é opcional e complementa a pesquisa literal. Ela localiza segmentos com significado semelhante mesmo quando não compartilham as mesmas palavras.

## Configuração

Instale e inicie o Ollama localmente. Baixe ou instale pelo Ollama um modelo de embeddings compatível e defina a variável antes de iniciar a API:

~~~powershell
$env:AI_VIDEO_STUDIO_OLLAMA_EMBED_MODEL = "nome-do-modelo:tag"
~~~

O modelo deve aparecer na lista de modelos instalados do Ollama. O AI Video Studio não baixa nem atualiza modelos. A primeira busca semântica cria embeddings dos segmentos já transcritos e os salva no banco SQLite local. As seguintes reutilizam o cache quando o texto e o digest do modelo coincidem. A pesquisa continua sem Ollama no modo literal.

## Privacidade e limites

- A comunicação de embeddings usa somente `127.0.0.1:11434`; vídeos e áudio nunca são enviados pelo recurso.
- O cache local é invalidado pelo hash do texto, digest do modelo e versão do mecanismo; excluir a transcrição remove os vetores associados.
- A primeira indexação pode demorar e usar memória e processamento do computador. Ela roda como tarefa cancelável; o progresso aparece na interface.
- Similaridade ordena resultados, mas não garante que o trecho responda à consulta. Abra o timestamp e revise o contexto.
- Modelos podem ter licenças e requisitos diferentes; revise-os antes do uso. A busca literal permanece disponível sem modelos externos.
