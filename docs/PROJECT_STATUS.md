# Estado do projeto

**Atualizado:** 2026-12-08 (America/Sao_Paulo)
**Repositório:** [matheus152523/ai-video-studio](https://github.com/matheus152523/ai-video-studio)
**Main:** `5dddea3969ee3111cc99c590bc92fce8f3317b77` — base conhecida após PR #14.
**PR #23:** integração Creator Alpha, branch base de trabalho; HEAD conhecido `d6d6199464f0d9cfd7ac116f9a38c7d8586322ec`.
**PR #25:** [Reprodutibilidade e estabilidade Creator Alpha](https://github.com/matheus152523/ai-video-studio/pull/25), branch `codex/creator-alpha-stability-locks`, aberta, sem merge. HEAD verificado antes desta atualização: `8d81fc14c612737c7135ca90c097587bde1efa3d`.
**Estado:** desenvolvimento ativo; sem release público.

## Escopo do PR #25

O PR #25 está empilhado sobre o PR #23 e não altera `main`. Ele fixa runtimes, versiona lockfiles de Python/npm/Cargo, torna a geração do SBOM reproduzível, adiciona auditoria de licenças e vulnerabilidades, ajusta a etapa de assinatura Windows para separar build sem credenciais da assinatura protegida, melhora instruções de instalação e adiciona cache com expiração para o modelo Faster Whisper.

Arquivos centrais incluem `.nvmrc`, `rust-toolchain.toml`, `services/api/.python-version`, `services/api/uv.lock`, exports pip com hashes, `apps/desktop/package-lock.json`, `apps/desktop/src-tauri/Cargo.lock`, workflows de CI/SBOM/assinatura, `services/api/app/transcription.py`, testes de cache e `docs/installation.md`.

## CI e artefatos

No HEAD `8d81fc14c612737c7135ca90c097587bde1efa3d`, estão em fila e ainda sem conclusão:

- Quality run [48112942113](https://github.com/matheus152523/ai-video-studio/actions/runs/48112942113), sete jobs.
- SBOM run [48112942173](https://github.com/matheus152523/ai-video-studio/actions/runs/48112942173).
- Agent Context Packs run [48112942444](https://github.com/matheus152523/ai-video-studio/actions/runs/48112942444).

Esses checks são anteriores à atualização documental atual; confirmar novas execuções no HEAD resultante antes de declarar a validação concluída. Execuções anteriores em outros SHAs não representam o HEAD deste PR. Não há resultado CI final registrado nesta atualização. O fluxo de assinatura protegida não foi executado com certificado/segredos reais; nenhum instalador assinado ou release foi produzido por esta tarefa.

O workflow SBOM deve arquivar lockfiles, relatórios de auditoria, SBOM, versões de ferramentas e manifesto com hashes coerentes. O CycloneDX pode conter componentes sem metadados de licença upstream; o relatório suplementar de licenças precisa concluir na CI antes de registrar seus totais finais.

## Transcrição, recursos e Issue #10

O trabalho recebido de DeepSeek não estava disponível para aplicação. Foi implementado um cache local conservador do modelo Faster Whisper: uma instância reutilizada sob o lock de inferência, chaveada pelo diretório/model files e com expiração por inatividade, liberando referência e solicitando coleta de lixo. Foram adicionados testes para reutilização, invalidação por alteração dos pesos e expiração. A inferência segue no modo CPU/int8 existente e com limite de threads existente.

Ainda não há benchmark real no Ryzen 7 5800X/GTX 1660/16 GB. Nenhum ganho de RAM, CPU ou GPU deve ser afirmado. GPU não foi habilitada nem validada; impacto do temporizador/expiração e recuperação sob uso prolongado dependem dos testes CI e validação manual.

## Segurança e distribuição

A compilação do candidato Windows foi separada das etapas que usam o ambiente protegido de assinatura. Isso não torna um binário sem assinatura confiável pelo SmartScreen. Nenhuma proteção do Windows foi desativada, nenhum certificado foi comprado/criado e nenhuma aplicação foi enviada a programas externos. Alternativas gratuitas dependem de elegibilidade ou distribuição por canal oficial, sem aceitação ou reputação garantidas: [opções de assinatura Microsoft](https://learn.microsoft.com/windows/apps/package-and-deploy/code-signing-options) e [SignPath Foundation](https://signpath.org/).

As instruções [installation.md](installation.md) explicam runtimes fixos, instalação via locks e verificação SHA-256 do instalador contra o manifesto. Hash confirma integridade em relação ao manifesto obtido; não prova autoria se o próprio manifesto não vier de canal confiável.

## Creator Alpha e validação pendente

O fluxo existente tem cobertura automatizada sintética para importação, transcrição simulada, ranking determinístico sem Ollama, preview/limites temporais e exportação MP4. Isso não substitui uma sessão manual da interface com Faster Whisper e mídia do usuário. FFmpeg/ffprobe e pesos locais continuam necessários para os recursos de mídia/transcrição.

- Copilot mantém a responsabilidade pelos testes E2E de Tauri/WebView2 conforme Issue #11; este trabalho não duplica essa suíte.
- Restam validação manual do instalador em Windows limpo, fluxo de ponta a ponta com mídia autorizada, reprodução/GUI e observação de recursos em hardware de referência.
- Dependências, licenças e vulnerabilidades devem ser reportadas a partir dos checks do SHA final, sem extrapolar relatórios de outros commits.
- PR #25 permanece aberto para revisão; não foi feito merge nem release.

## Próxima tarefa exata

Aguardar os checks de Quality, SBOM e Agent Context Packs do HEAD final do PR #25. Corrigir falhas reais sem contornar proteções. Confirmar integridade do artefato/manifesto e registrar conclusões finais na Issue #10 e na Issue #11. Manter o PR #25 aberto para revisão humana; qualquer merge/release requer autorização separada.

## Comandos para retomar

API, a partir de `services/api`:

```powershell
uv sync --locked --group dev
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