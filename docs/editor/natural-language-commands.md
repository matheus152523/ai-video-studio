# Comandos naturais de edição local

O editor pode enviar uma instrução curta ao Ollama local e mostrar uma proposta antes de alterar o rascunho. É necessário configurar `AI_VIDEO_STUDIO_OLLAMA_MODEL` para um modelo que já esteja instalado no Ollama local. Sem o modelo, os controles manuais continuam disponíveis.

A proposta é limitada a estas ações:

- aumentar o tamanho da legenda em até 25 px;
- alterar a proporção para original, 9:16, 16:9 ou 1:1 e escolher Ajustar/Preencher;
- ativar destaque palavra por palavra quando a transcrição local tiver timestamps de palavras.

O modelo não executa a mudança. O usuário revisa a ação e escolhe **Aplicar proposta**. Pedidos fora da lista são apresentados como não suportados. Ações são verificadas por uma lista permitida e por limites antes de aparecer na interface.

A API local envia apenas o texto do comando ao Ollama em loopback e usa o mesmo limite de concorrência configurado para as demais tarefas de IA. Vídeo, áudio e transcrição não fazem parte do pedido. O processamento fica no dispositivo; nenhum serviço remoto é usado. As alterações aplicadas usam os controles e rascunhos existentes e podem ser revertidas manualmente.

Exemplos: “Aumente as legendas”, “Crie uma versão vertical em 9:16” e “Destaque as palavras faladas”. Pedidos como remover silêncios ou gerar outra versão ainda precisam ser feitos pelos controles existentes; o interpretador não os executa por comando.
