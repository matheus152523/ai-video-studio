# Estado do projeto

**Atualizado:** 2026-12-08 (America/Sao_Paulo)
**Repositório:** [matheus152523/ai-video-studio](https://github.com/matheus152523/ai-video-studio)
**Main:** `ffc0a827122394211fda3deb6c76b8df1262384e` — PR #23 integrado.
**Estado:** Creator Alpha integrada para validação; não há release público.

## Integração na main

O [PR #23](https://github.com/matheus152523/ai-video-studio/pull/23) foi integrado no commit acima. O código resultante inclui o E2E Tauri/WebView2, lockfiles dos ecossistemas, auditorias/SBOM, cache Faster Whisper com invalidação/expiração, benchmark visual obrigatório, autenticação local e correção CORS.

## CI e artefatos na main

O Quality run [#537](https://github.com/matheus152523/ai-video-studio/actions/runs/48154935447), no SHA `ffc0a827122394211fda3deb6c76b8df1262384e`, teve oito jobs aprovados e o job `desktop-shell-macos` cancelado antes das etapas. Solicitei a reexecução; o runner iniciou e o job passou. O resultado final do run ficou aprovado, com os nove jobs concluídos. Os logs do job cancelado inicial retornaram 404; o motivo não pôde ser recuperado, portanto ele é classificado como cancelamento de runner/infraestrutura, sem evidência de falha do código.

Também passaram SBOM run [#353](https://github.com/matheus152523/ai-video-studio/actions/runs/48154935372) e Agent Context Packs run [#96](https://github.com/matheus152523/ai-video-studio/actions/runs/48154935618). No Quality: API, desktop, análise visual Windows/macOS, build/instalação Linux, build/instalação MSI Windows, E2E WebView2 Windows e proveniência do artefato foram aprovados. A proveniência foi criada para o MSI e `artifact-manifest.json`; isso não assina o instalador nem atesta segurança contra malware.

O MSI Windows está rotulado `unsigned-internal`, expira em 14 dias e não é release. O digest do ZIP (`sha256:85a136a721c8a48034f5251c67981b3bfd40fc6a681a09d5c21a1d7a03999725`) foi comparado ao arquivo baixado. O SHA-256 do MSI extraído (`c0b276fca9d97b65a471a64454ae1009f3355315592603a54966d27a5dd90ff0`, 110.735.360 bytes) coincidiu com o `artifact-manifest.json`, que aponta commit, run #48154935447, branch `main` e workflow `Quality`. O MSI e os executáveis foram verificados pela CI como sem assinatura Authenticode. A etapa de atestação do MSI e manifesto terminou com sucesso; não foi executada uma verificação independente com `gh attestation verify` neste ambiente.

Os ZIPs Debian e macOS também foram comparados aos digests SHA-256 publicados pelo serviço de artifacts: `2de7e891a7709cff52eab54419fb8be4fcb6dd2619855dee0b78bc50a44b2c9b` e `29e901b8fb2ebac83b5798719779e0c22d5877297ec2c1a5b73adda53e11922f`. O job Linux instalou e removeu o `.deb`; o job macOS executou `hdiutil verify` e montou o `.dmg` para conferir a presença do app. Diferente do MSI, esses dois pacotes não têm manifesto interno nem atestação de proveniência nesta execução; a associação a `main` e ao commit vem dos metadados do run/artifact. Não há atestação Authenticode ou análise antimalware desses pacotes.

## Reprodutibilidade e cache integrados

Os runtimes são fixados por `.nvmrc`, `services/api/.python-version` e `rust-toolchain.toml`. Python usa `uv.lock` e exports com hashes; npm usa lockfiles desktop e E2E; Rust usa `Cargo.lock`. A SBOM arquiva locks e resultados de auditoria. A resolução de dependências é reproduzível; os binários não são garantidamente idênticos bit a bit entre imagens hosted diferentes.

O PR [#28](https://github.com/matheus152523/ai-video-studio/pull/28) substitui os três `npm install` restantes por `npm ci` com o lockfile desktop existente; as dependências não mudam. A CI do HEAD validado `a28556bb56916d04dd688050d3b5edfe4f292bd1` passou no Quality [#540](https://github.com/matheus152523/ai-video-studio/actions/runs/48195707840), SBOM [#356](https://github.com/matheus152523/ai-video-studio/actions/runs/48195707831) e Agent Context Packs [#99](https://github.com/matheus152523/ai-video-studio/actions/runs/48195708008): API, desktop, shells Linux/macOS/Windows, análise visual Windows/macOS e E2E WebView2 Windows aprovados. `artifact-provenance` foi ignorado pela condição do workflow para eventos de PR; esse job só executa em push para `main`. Testes locais com Node 24.23.0 passaram em `npm ci`, build, 31 testes e auditoria sem vulnerabilidades.

## Transcrição, recursos e Issue #10

O trabalho recebido de DeepSeek não estava disponível para aplicação. Foi implementado um cache local conservador do modelo Faster Whisper: uma instância reutilizada sob o lock de inferência, chaveada pelo diretório/model files e com expiração por inatividade, liberando referência e solicitando coleta de lixo. Foram adicionados testes para reutilização, invalidação por alteração dos pesos e expiração. A inferência segue no modo CPU/int8 existente e com limite de threads existente.

Ainda não há benchmark real no Ryzen 7 5800X/GTX 1660/16 GB. Nenhum ganho de RAM, CPU ou GPU deve ser afirmado. GPU não foi habilitada nem validada; impacto do temporizador/expiração e recuperação sob uso prolongado dependem dos testes CI e validação manual.

## Segurança e distribuição

O workflow de candidata assinada separa build sem credenciais e assinatura em job posterior sob o ambiente protegido `windows-release-signing`. O YAML exige certificado PFX, senha, publisher e URL RFC 3161, valida cadeia/EKU/assinaturas e atesta o MSI e manifesto. O ambiente protegido só é efetivo se aprovadores e segredos estiverem configurados no GitHub; o fluxo ainda não foi executado com credenciais reais. Nenhuma proteção do Windows foi desativada nem compra/cadastro externo realizado.

Alternativas gratuitas: as [GitHub Artifact Attestations](https://docs.github.com/en/actions/how-tos/secure-your-work/use-artifact-attestations/use-artifact-attestations) dão proveniência, não Authenticode ou reputação SmartScreen; a [Microsoft Store](https://learn.microsoft.com/en-us/windows/apps/publish/partner-center/open-a-developer-account) informa cadastro gratuito pelo novo fluxo de Partner Center, mas exige verificação de identidade e revisão do app/MSIX; a [SignPath Foundation](https://signpath.org/terms) aceita projetos OSS elegíveis, com critérios incluindo lançamento existente e aprovação. O AI Video Studio ainda não tem release público. Nenhuma candidatura/cadastro foi enviada.

As instruções [installation.md](installation.md) explicam runtimes fixos, instalação via locks e verificação SHA-256 do instalador contra o manifesto. Hash confirma integridade em relação ao manifesto obtido; não prova autoria se o próprio manifesto não vier de canal confiável.

## Creator Alpha e validação pendente

O fluxo existente tem cobertura automatizada sintética para importação, transcrição simulada, ranking determinístico sem Ollama, preview/limites temporais e exportação MP4. Isso não substitui uma sessão manual da interface com Faster Whisper e mídia do usuário. FFmpeg/ffprobe e pesos locais continuam necessários para os recursos de mídia/transcrição.

- O E2E Tauri/WebView2 de CI passou; testes práticos de reprodução e edição em máquinas reais continuam atribuídos ao Copilot conforme Issue #11.
- Restam validação manual do instalador em Windows limpo, fluxo de ponta a ponta com mídia autorizada, reprodução/GUI e observação de recursos em hardware de referência.
- Dependências, licenças e vulnerabilidades devem ser reportadas a partir dos checks do SHA final, sem extrapolar relatórios de outros commits.
- CI sintética não substitui avaliação manual de mídia autorizada nem validação em hardware de referência.

## Próxima tarefa exata

Revisar o PR de reprodutibilidade aberto por esta auditoria e aguardar a respectiva CI. Depois, concluir os testes práticos de Creator Alpha em Windows sem usar mídia sem autorização. A assinatura real continua bloqueada até existirem credenciais legítimas e aprovação do ambiente; nenhum merge adicional ou release deve ocorrer sem autorização.

## Comandos para retomar

API, a partir de `services/api`:

```powershell
uv sync --locked --extra dev
uv run --locked pytest
uv run --locked pytest tests/test_transcription_model_cache.py
```

Desktop, a partir de `apps/desktop`:

```powershell
npm ci
npm run build
npm test
npm run sidecar:build
npm run tauri:build
```

Confirme a versão selecionada por `.python-version`, `.nvmrc` e `rust-toolchain.toml`. Para validação de mídia, instale FFmpeg/ffprobe e confirme com `ffmpeg -version` e `ffprobe -version`.

## Registro histórico da preparação local do PR #25 — 2026-12-08

Os resultados abaixo são anteriores à integração do PR #23 na `main` e descrevem somente o SHA local indicado; não substituem a CI posterior do commit `ffc0a827122394211fda3deb6c76b8df1262384e` registrada acima.

A preparação foi executada em checkout Windows isolado. O código da correção da fixture foi testado no commit `52e1385223cc332b9027731e517c5cee1bce6314`; esta atualização documental não altera esse código.

- Python gerenciado pelo uv: 3.13.17; Node portátil oficial: 24.23.0; uv: 0.13.13; Rust/Cargo já instalados: 1.100.1.
- API: `uv run --locked --python <python-3.13.17> python -m pytest` — 170 aprovados, 4 ignorados, 0 falhas.
- Regressão de cancelamento e cache: 4 aprovados.
- Desktop: `npm test` — 31 aprovados; `npm run build` — aprovado.
- Segurança Python: `pip-audit` sem vulnerabilidades conhecidas; projeto local não publicado no PyPI foi excluído da auditoria.
- Segurança Node: `npm audit --audit-level=high` — 0 vulnerabilidades.
- Empacotamento do sidecar PyInstaller e verificação de disponibilidade do runtime Faster Whisper — aprovados; nenhum peso de modelo foi baixado.
- Smoke test do sidecar empacotado — health respondeu e mutações sem autenticação ou só com token de bootstrap retornaram HTTP 401.
- Aplicação Windows Tauri compilada em release. A geração MSI parou nas validações ICE do WiX porque o serviço Windows Installer não estava acessível neste ambiente isolado; nenhum serviço ou política foi alterado.
- A instalação local de `cargo-audit` foi bloqueada ao compilar a dependência AWS-LC por erros de includes C; portanto não há resultado de auditoria Cargo local. A CI SBOM permanece a fonte para essa verificação.
- O instalador oficial do Python retornou acesso negado (código Win32 5). O interpretador isolado do uv funcionou diretamente, sem registro global. O Rust fixo foi selecionado sem alterar a instalação local.

No commit testado `52e1385`, Agent Context Packs concluiu com sucesso; Quality e SBOM ainda estavam em execução na última consulta daquele momento. Essa pendência histórica foi superada pelos resultados do run #537 no SHA integrado descritos acima. Resultados locais não substituem CI nem validação E2E Tauri/WebView2 em máquinas reais.
