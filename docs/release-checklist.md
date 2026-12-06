# Checklist de preparação de release

Este checklist registra itens que precisam estar resolvidos antes de publicar um release ou binário. Marcar uma implementação como pronta não significa que ela já foi validada em todas as plataformas.

## Produto

- [ ] Confirmar nome do produto com a comunidade e revisar disponibilidade de marca/domínio.
- [ ] Escolher e confirmar a licença do repositório antes de adicionar o arquivo `LICENSE`.
- [ ] Definir plataformas e versões suportadas com base em builds e testes reais.
- [ ] Documentar instalação, diretório de dados, backup, exclusão e recuperação.
- [ ] Revisar acessibilidade, teclado, telas estreitas e estados de erro no runtime empacotado.

## Dependências e cadeia de distribuição

- [ ] Gerar SBOM e inventário de dependências diretas/transitivas com versão, origem e licença.
- [ ] Fixar e documentar os builds de FFmpeg/ffprobe; revisar configuração, codecs e obrigações de distribuição.
- [ ] Para cada modelo, registrar origem, checksum, licença, tamanho e restrições. Não incluir pesos sem autorização.
- [ ] Verificar assinaturas, checksums e processo de atualização dos instaladores.

## Verificação

- [ ] Passar workflow [Quality](../.github/workflows/quality.yml) em cada plataforma alvo.
- [ ] Testar importação, renderização, interrupção e recuperação com mídia sintética e casos autorizados.
- [ ] Executar transcrição real com modelos locais identificados e registrar requisitos medidos de RAM/tempo.
- [ ] Fazer revisão de segurança e confirmar que logs e telemetria não contêm conteúdo do usuário.
- [ ] Revisar changelog, limitações conhecidas e instruções para relatar problemas.

## Estado atual

A shell Tauri e o sidecar local da API estão integrados; o CI compila Linux sem gerar instalador. O repositório ainda não está pronto para release binário: faltam validação do instalador Linux, builds/testes de Windows e macOS, licença confirmada e inventário/SBOM. A política inicial está em [SECURITY.md](../SECURITY.md), mas o canal privado de reporte e o processo de resposta ainda precisam ser confirmados. A exportação MP4 depende do FFmpeg instalado no sistema. A transcrição requer modelos locais externos e ainda não foi medida com um modelo real no CI.
