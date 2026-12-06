# Segurança

O AI Video Studio é um aplicativo local em desenvolvimento. A API deve permanecer limitada a loopback; modo de rede e acesso remoto não são suportados.

## Relatar um problema

Não publique detalhes de uma vulnerabilidade ainda não corrigida em issue pública. Use o canal privado de segurança do GitHub para este repositório. Inclua versões afetadas, passos mínimos para reproduzir e impacto observado. Não anexe arquivos de mídia privados, tokens ou dados pessoais.

## Limites conhecidos

- A proteção de origem da API não substitui isolamento de rede; não exponha a porta local a redes públicas.
- FFmpeg processa arquivos complexos e deve ser mantido atualizado pelo sistema operacional ou pelo mantenedor do build utilizado.
- O app não baixa modelos, importa URLs nem integra contas de plataformas.
- O CI usa vídeos sintéticos e simula o modelo de transcrição; ele não é uma auditoria de segurança, licença ou qualidade de IA.

## Práticas para quem desenvolve

- Nunca registrar conteúdo audiovisual, transcrições ou credenciais em logs.
- Validar caminhos e parâmetros, usar argumentos de processo separados e aplicar limites de arquivo.
- Não armazenar segredos no repositório; usar o armazenamento protegido da plataforma quando integrações futuras forem aprovadas.
- Avaliar dependências e permissões antes de habilitar uma integração externa.
