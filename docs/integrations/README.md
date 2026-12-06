# Requisitos para integrações de plataforma

Nenhuma plataforma de publicação está conectada ainda. A implementação de uma integração começa depois de escolher um destino e confirmar que existe uma API oficial adequada.

## Regras para qualquer adaptador

- Usar somente API oficial e fluxo OAuth documentado; nunca pedir senha da conta, reutilizar cookies, automatizar a interface, fazer scraping ou contornar limites.
- Solicitar apenas escopos necessários para a ação pedida. Mostrar à pessoa qual conta será usada e o que será enviado.
- Separar exportação local de publicação: gerar um arquivo não publica. Publicar exige ação explícita na tela final e confirmação do destino.
- Preferir rascunho quando a plataforma oferece essa opção. Nunca publicar durante importação, transcrição ou renderização.
- Guardar tokens no cofre de credenciais do sistema operacional. Nunca no SQLite, logs, arquivos de projeto ou telemetria.
- Permitir desconectar/revogar a integração e explicar como apagar tokens locais.
- Tratar limites, expiração de token, cota, falha de rede e revisão/moderação com mensagens claras. Não repetir uma publicação automaticamente após resultado ambíguo.

## Contrato sugerido

Um adaptador deve declarar plataforma, escopos, suporte a upload de rascunho/publicação, limites de formato e versão da API. As ações devem receber um arquivo exportado explicitamente escolhido, validar o destino e retornar um identificador/status remoto sem salvar conteúdo do usuário fora do necessário.

A interface de adaptador deve ser assíncrona e isolada do núcleo; ausência de credenciais ou conectividade não pode bloquear projetos, cortes, legendas ou exportação local.

## Verificação antes de habilitar um destino

- Revisar os termos atuais e a documentação oficial da plataforma.
- Confirmar elegibilidade do app, processo de aprovação, quotas, formatos, tamanhos e limites regionais.
- Definir armazenamento e revogação de tokens compatíveis com cada sistema operacional suportado.
- Testar OAuth, cancelamento, upload, resposta ambígua, retries seguros e revogação com contas de teste.
- Manter publicação desativada até esses checks passarem.
