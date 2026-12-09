# Assinatura e distribuição segura no Windows

## Estado atual

Os artefatos Windows do workflow Quality são somente para avaliação interna. A CI verifica que o MSI, o executável desktop instalado e o sidecar não têm assinatura Authenticode e publica o arquivo com o rótulo `unsigned-internal`. O manifesto SHA-256 registra tamanho, hash e commit/workflow; a verificação rejeita arquivo alterado, ausente, extra ou caminho inseguro.

O manifesto e o nome do artefato não são prova criptográfica por si só. O hash detecta alteração apenas quando comparado a um manifesto obtido por um canal confiável; não prova que o programa é seguro ou livre de malware. A atestação GitHub, quando gerada em push confiável à `main`, liga hash e proveniência do build ao repositório e workflow. Ela não assina Authenticode, não cria reputação SmartScreen e não é um antivírus.

A CI exige `NotSigned` para MSI, executável e sidecar internos. Não tente instalar certificados próprios no Windows do usuário nem alterar SmartScreen, Defender, Smart App Control ou políticas do sistema.

## Priorização temporária Windows First

Durante Creator Alpha e Creator Beta, o workflow Quality executa automaticamente API, desktop, build/instalação Windows, análise visual Windows e E2E Tauri/WebView2 Windows. SBOM e Agent Context Packs continuam nos gatilhos normais. A proveniência do artefato Windows continua ativa em push para `main` e depende somente de `desktop-shell-windows`; suspender os jobs Linux/macOS não bloqueia a atestação do MSI.

`desktop-shell-linux`, `desktop-shell-macos` e a instância macOS de `visual-analysis-cross-platform` são preservados, mas só rodam quando o workflow é iniciado manualmente com `run_cross_platform=true`. Para fazê-lo após a alteração chegar à branch padrão:

1. Abra **Actions → Quality → Run workflow**.
2. Selecione a branch a validar e marque **Run Linux and macOS shell builds plus macOS visual-analysis tests** (`run_cross_platform`).
3. Inicie o workflow. Os jobs API/desktop/Windows também executam, permitindo comparar uma rodada completa.

O input desligado (padrão) mantém a execução Windows First. Para reativar Linux/macOS automaticamente em pushes e pull requests, faça um PR alterando as condições `if` dos três jobs no workflow Quality para incluir os eventos desejados. Preserve as definições de runner, steps, locks e testes, confirme checks obrigatórios sem modificar as regras de proteção, e aguarde a CI completa do novo HEAD.

## Auditoria de dependências

O scan inicial do PR encontrou pytest 8.4.2 afetado por CVE-2025-71176 (GHSA-6w46-j5rx-g56g), vulnerabilidade local de tratamento de diretório temporário em Unix. O intervalo de teste foi atualizado para exigir pytest 9.0.3, primeira versão corrigida indicada pela base de advisories. A análise agora resolve as dependências de terceiros diretamente do pyproject.toml, sem tentar procurar o pacote local da API no PyPI. O resultado completo, incluindo npm e Rust, depende da execução final da CI.

## Opções gratuitas consideradas

- **GitHub Artifact Attestations:** disponível sem custo em repositórios públicos nos planos atuais. Fornece proveniência verificável do build; não é assinatura de código Windows. A permissão OIDC é concedida apenas ao job de atestação em push para `main`, nunca a builds de pull request. Veja [GitHub Docs](https://docs.github.com/en/actions/how-tos/secure-your-work/use-artifact-attestations/use-artifact-attestations).
- **Microsoft Store com MSIX:** o novo fluxo de cadastro pelo `storedeveloper.microsoft.com` informa não cobrar taxa para contas individuais ou de empresa. A conta individual exige verificação de identidade (documento oficial com foto e selfie); a publicação ainda exige preparar o pacote e passar pela certificação/revisão da Store. A assinatura da Store para MSIX não é uma assinatura Authenticode para um MSI/EXE distribuído por fora. Isso não garante aceitação nem elimina avisos de reputação do SmartScreen. Nada foi cadastrado ou enviado pelo projeto. Consulte [cadastro atual do Partner Center](https://learn.microsoft.com/en-us/windows/apps/publish/partner-center/open-a-developer-account) e [opções de assinatura](https://learn.microsoft.com/windows/apps/package-and-deploy/code-signing-options).
- **SignPath Foundation:** oferece assinatura gratuita para alguns projetos open source aprovados, sujeita a critérios, revisão e disponibilidade. A política consultada exige, entre outras condições, projeto elegível e já lançado; o AI Video Studio ainda não tem release público. Nenhuma candidatura foi enviada. Veja [critérios](https://signpath.org/terms).
- **Certificado autoassinado:** gratuito apenas para desenvolvimento/teste em máquinas que confiam explicitamente nele. Não estabelece confiança pública e não deve ser usado para apresentar o instalador como confiável.
- **Assinatura Authenticode direta:** não há certificado público gratuito configurado para este projeto. O Artifact Signing da Microsoft e certificados de autoridades públicas têm custo ou requisitos de elegibilidade. Não houve compra.

## Pipeline de candidata assinada

`.github/workflows/windows-signed-build.yml` é manual, limitado à `main`, exige confirmação explícita e usa o ambiente `windows-release-signing`. Antes de compilar, falha se faltarem certificado PFX, senha, publisher esperado ou URL RFC 3161. O mantenedor ainda precisa cadastrar essas credenciais como segredos do ambiente e configurar revisores obrigatórios/proteção nas configurações do GitHub; o nome do ambiente no YAML sozinho não cria aprovação.

O pipeline importa temporariamente um certificado de assinatura de código válido, verifica EKU, validade e cadeia, assina o sidecar, configura a assinatura Tauri para SHA-256 e timestamp, constrói MSI e exige assinaturas válidas, publisher esperado e timestamp em MSI, executável e sidecar. Gera manifesto `signed-candidate`, atesta a proveniência e guarda artefato temporário de Actions. Não cria tag, GitHub Release, publicação na Store nem release pública. A configuração não pode ser considerada validada até ser executada com certificado real aprovado e ambiente protegido.

Qualquer erro de segredo, certificado, cadeia, timestamp ou verificação Authenticode interrompe o pipeline. Segredos só existem no ambiente protegido e não são expostos a pull requests. O certificado e a senha não são escritos em arquivos do repositório nem registrados em logs.

## SmartScreen e distribuição

A assinatura válida identifica o publicador e preserva integridade desde a assinatura, mas não garante que SmartScreen deixe de mostrar aviso. Arquivos e certificados novos podem não ter reputação; a Store é a alternativa gratuita que assina MSIX após certificação. Um aviso do Windows não é resolvido por checksum ou atestação de build.

Fontes: [SmartScreen e reputação](https://learn.microsoft.com/windows/apps/package-and-deploy/smartscreen-reputation), [opções de assinatura Windows](https://learn.microsoft.com/windows/apps/package-and-deploy/code-signing-options), [assinatura MSIX](https://learn.microsoft.com/en-us/windows/msix/package/signing-package-overview), [guia de assinatura Tauri](https://v2.tauri.app/distribute/sign/windows/).


## Revisão dos parâmetros de assinatura

A ação de atestação está fixada em `actions/attest@508db95dd578ae2727ebd6217d5ba78e4fbda05d` (v4.2.1); seu parâmetro `subject-path` aceita uma lista de arquivos, permitindo atestar o MSI e o manifesto juntos. O workflow usa os campos Tauri v2 `certificateThumbprint`, `digestAlgorithm` e `timestampUrl`. O sidecar é verificado imediatamente depois da assinatura, antes do empacotamento. A limpeza do runner remove certificados importados durante a execução mesmo se a importação do PFX falhar parcialmente. A assinatura com certificado real permanece sem validação até haver credenciais legítimas e ambiente protegido aprovado.


## Reprodutibilidade do inventário

A `main` versiona `services/api/uv.lock`, os exports Python com hashes, `apps/desktop/package-lock.json`, `apps/desktop/e2e/package-lock.json` e `apps/desktop/src-tauri/Cargo.lock`. A CI do desktop usa `npm ci`; Python instala a partir dos locks com hashes e Rust utiliza `--locked` quando instala ferramentas. O workflow SBOM arquiva os locks, versões de ferramenta, relatórios, CycloneDX e manifesto SHA-256 vinculados ao commit/run. Isso fixa a resolução declarada das dependências, mas não promete builds binário-a-binário idênticos: imagens hosted, SDKs, toolchains indiretos, timestamps e ações referenciadas por tags ainda podem variar entre execuções.

O Quality run [48154935447](https://github.com/matheus152523/ai-video-studio/actions/runs/48154935447) no commit `ffc0a827122394211fda3deb6c76b8df1262384e` publicou o MSI explicitamente `unsigned-internal`. O ZIP do artefato teve digest `sha256:85a136a721c8a48034f5251c67981b3bfd40fc6a681a09d5c21a1d7a03999725`; o manifesto interno declara `sha256:c0b276fca9d97b65a471a64454ae1009f3355315592603a54966d27a5dd90ff0` para o MSI (110.735.360 bytes), commit, run, branch e workflow. A checagem local do ZIP e do hash extraído do MSI coincidiu com esses valores. O job `artifact-provenance` terminou com sucesso e atestou MSI e manifesto. A verificação Authenticode confirmou que são unsigned; estes hashes/proveniência não indicam que o aplicativo foi analisado como livre de malware nem que terá reputação SmartScreen.

