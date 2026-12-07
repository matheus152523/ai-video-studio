# Pacotes de contexto para agentes

O workflow Agent Context Packs gera cinco arquivos Markdown e um manifesto JSON a partir do commit efetivamente selecionado. Não envia arquivos para serviços de IA. Não usa modelos, GPU, APIs pagas ou dados locais de projetos.

## Uso

Após aprovação e integração do PR, abra Actions > Agent Context Packs, escolha a execução bem-sucedida mais recente da main e baixe o artifact agent-context-packs. Extraia o ZIP e anexe o Markdown correspondente à tarefa #7, #8, #9 ou #10. PROJECT_CONTEXT.md é o contexto geral (#11). Também é possível usar Run workflow. Artifacts expiram em sete dias.

Localmente, na raiz do clone: python scripts/generate_agent_context.py --output agent-context-output

Testes: python -m unittest discover -s scripts -p test_generate_agent_context.py

## Limites e segurança

Somente blobs de texto rastreados no commit, em caminhos selecionados; não inclui alterações locais, links simbólicos, arquivos binários, modelos, mídia ou diretórios de dados. O filtro de possíveis segredos é heurístico e não garante ausência de credenciais ou dados pessoais. Revise o conteúdo antes de compartilhar. Os pacotes têm limite de 1,5 MB e arquivos individuais de 400 KB; o manifesto registra arquivos incluídos, omissões por tamanho ou conteúdo e SHA-256. Arquivos fora do perfil não aparecem como omissões. Limites de contexto das IAs podem ser menores.

O SHA identifica a versão do código, não o estado atual das issues ou PRs. Consulte os links antes de editar; se não houver acesso, peça ao coordenador o estado atualizado. Entregue patches e testes, sem merge ou release. A transferência às IAs permanece manual. Não publique dados de usuários no repositório.
