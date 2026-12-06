# Requisitos para integrações de plataforma

Nenhuma conta de plataforma está conectada. A revisão das APIs oficiais encontrou limites diferentes para obter os bytes de vídeo. A ingestão integrada fica desativada até existir um fluxo permitido pela plataforma e credenciais de desenvolvedor aprovadas. O fluxo funcional atual é baixar a própria gravação pela interface oficial quando permitido e importar o arquivo local.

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

## Capacidades oficiais verificadas (2026-12-06)

| Plataforma | O que a API oficial permite | Caminho oficial para arquivo do próprio dono | Estado neste projeto |
|---|---|---|---|
| YouTube | Data API lista vídeos/metadados; OAuth é necessário para dados privados da conta e para upload. | YouTube Studio permite baixar vídeos enviados pela própria conta. | O app não baixa conteúdo via YouTube API; o usuário pode baixar seu próprio vídeo no Studio e importar o arquivo local. |
| Twitch | Helix Get Videos lista VODs, highlights e uploads por ID/canal; exige app ou user access token. Não fornece um endpoint documentado de transferência dos bytes do VOD. | Video Producer permite ao broadcaster rever e baixar os próprios VODs. | A API pode sustentar descoberta de metadados no futuro; a transferência para o app continua manual pelo fluxo oficial. |
| Kick | Não foi verificado um endpoint oficial documentado para transferir bytes de VOD ao aplicativo. | Creator Dashboard > Studio > VODs permite baixar VODs do próprio canal. | Usar o download do dashboard e importar o arquivo local; não automatizar o dashboard nem aceitar download de VOD de terceiros. |

A política da YouTube API proíbe que um cliente baixe, importe, faça backup, armazene em cache ou guarde cópias de conteúdo audiovisual do YouTube sem autorização escrita prévia. Portanto, uma API key ou consentimento OAuth comum não autoriza a ingestão de mídia pelo AI Video Studio. Se a plataforma aprovar outro uso por escrito no futuro, revisar a política e registrar o escopo antes de codificar.

O fluxo de arquivo local preserva a verificação do formato, metadados, checksum e armazenamento local existentes. Um link de vídeo público, sozinho, não prova que a pessoa tenha direito de baixar ou processar aquele conteúdo.

### Instruções legítimas para processar uma gravação própria

1. Baixe a gravação pela interface oficial da conta que controla o conteúdo:
   - [YouTube Studio: baixar vídeos enviados pela própria conta](https://support.google.com/youtube/answer/56100)
   - [Twitch Video Producer e VODs](https://help.twitch.tv/s/article/video-on-demand)
   - [Kick Creator Dashboard e VODs](https://help.kick.com/en/articles/7832538-how-to-download-your-kick-vod)
2. Aguarde o download terminar e confirme que há espaço livre para a mídia e os arquivos derivados.
3. No AI Video Studio, abra um projeto, escolha **Importar arquivo de vídeo** e selecione o arquivo obtido.
4. Processe apenas material que você possui ou tem autorização para usar.

Esses passos são manuais; não há login OAuth, busca remota de VODs nem transferência de arquivo de plataforma implementados no aplicativo. Não mostrar controles de conexão ou importação por URL até que a API, credenciais, política de armazenamento e teste de revogação estejam implementados.
