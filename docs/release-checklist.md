# Checklist de preparação de release

Este checklist registra itens que precisam estar resolvidos antes de publicar um release ou binário. Marcar uma implementação como pronta não significa que ela já foi validada em todas as plataformas.

## Produto

- [ ] Confirmar nome do produto com a comunidade e revisar disponibilidade de marca/domínio.
- [x] Escolher a licença AGPL-3.0-or-later e adicionar seu texto ao repositório; revisar o inventário transitivo do SBOM antes de cada release.
- [ ] Definir plataformas e versões suportadas com base em builds e testes reais.
- [ ] Documentar instalação, diretório de dados, backup, exclusão e recuperação. Backup e restauração ZIP por projeto estão implementados e cobertos no CI; falta validar recuperação completa em máquinas reais, projetos grandes e interrupções durante a cópia.
- [ ] Revisar acessibilidade, teclado, telas estreitas e estados de erro no runtime empacotado.

## Dependências e cadeia de distribuição

- [ ] Revisar os resultados da auditoria de advisories Python/npm/Rust e o SBOM após mudanças de dependências. Os workflows resolvem versões no momento da execução; os lockfiles ainda não são versionados, então resultados podem variar.
- [ ] Até existir certificado público de assinatura aprovado e ambiente protegido configurado, usar somente artefatos `unsigned-internal` para avaliação; a CI confirma MSI, executável e sidecar como não assinados.
- [ ] Para uma candidata assinada, exigir Authenticode válido para MSI, executável e sidecar, publisher esperado, cadeia válida e timestamp confiável. O pipeline manual não cria tag ou GitHub Release.
- [ ] Comparar o manifesto SHA-256 com o artefato e, quando disponível, verificar a atestação GitHub de proveniência. Hash não é uma avaliação de malware; atestação não é assinatura Authenticode.
- [ ] Considerar MSIX via Microsoft Store somente após autorização do proprietário, cadastro gratuito no Partner Center, pacote compatível e certificação. Não foi feito cadastro nem envio nesta tarefa.


- [ ] Revisar o SBOM CycloneDX produzido pelo workflow [SBOM](../.github/workflows/sbom.yml), incluindo dependências diretas/transitivas, versões, origem e licença.
- [ ] Fixar e documentar os builds de FFmpeg/ffprobe; revisar configuração, codecs e obrigações de distribuição.
- [ ] Para cada modelo, registrar origem, checksum, licença, tamanho e restrições. Não incluir pesos sem autorização.
- [ ] Verificar assinaturas, checksums e processo de atualização dos instaladores.

O workflow SBOM resolve dependências Python, Node e Rust e exige mais de um componente no resultado. Ele gera um artefato CycloneDX em pushes para `main` e por execução manual. O artefato fica disponível por 14 dias; não é enviado automaticamente a releases e ainda precisa de revisão humana antes de servir como inventário aprovado. Modelos e FFmpeg instalados separadamente não fazem parte desse inventário.

## Verificação

- [x] Passar workflow [Quality](../.github/workflows/quality.yml) em cada plataforma alvo no CI. O [run 404](https://github.com/matheus152523/ai-video-studio/actions/runs/47741951100) passou API, desktop, Debian, DMG e MSI; inclui dissolvência com imagem, áudio e legendas sincronizados, duração reduzida e rejeição de sobreposição inválida. O [SBOM run 298](https://github.com/matheus152523/ai-video-studio/actions/runs/47741951219) também passou; a revisão humana do inventário segue pendente.
- [ ] Testar importação, renderização, interrupção e recuperação com mídia sintética e casos autorizados.
- [ ] Executar transcrição real com modelos locais identificados e registrar requisitos medidos de RAM/tempo.
- [ ] Validar diagnóstico de hardware em máquinas reais, incluindo GPU não NVIDIA, disponibilidade de CUDA e armazenamento restrito; o relatório atual é informativo e não ajusta paralelismo ou uso de GPU.
- [ ] Fazer revisão de segurança e confirmar que logs e telemetria não contêm conteúdo do usuário.
- [ ] Revisar changelog, limitações conhecidas e instruções para relatar problemas.

## Estado atual

A shell Tauri e o sidecar local da API estão integrados. A CI Quality constrói e instala/remove o pacote Debian e constrói/verifica/monta o MSI Windows e o DMG macOS; também valida o runtime de transcrição empacotado e a API local em cada sistema. Isso valida os artefatos, não uma execução GUI instalada. O repositório ainda não está pronto para release binário: a licença AGPL-3.0-or-later está registrada; a revisão humana de cada SBOM de release continua pendente. A política inicial está em [SECURITY.md](../SECURITY.md), mas o canal privado de reporte e o processo de resposta ainda precisam ser confirmados. A exportação MP4 depende do FFmpeg instalado no sistema. A transcrição requer modelos locais externos e ainda não foi medida com um modelo real no CI.
