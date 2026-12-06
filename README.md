# AI Video Studio

Plataforma open source e local-first para transformar vídeos autorizados em cortes curtos, com análise assistida por IA e edição não destrutiva.

## Estado

- Fase 1 — planejamento técnico: arquitetura e escopo em [docs/architecture/phase-1.md](docs/architecture/phase-1.md).
- Fase 2 — design: identidade, navegação e estados em [docs/design/phase-2.md](docs/design/phase-2.md); tokens em [apps/desktop/src/styles/tokens.css](apps/desktop/src/styles/tokens.css).
- Fase 3 — fundação: API local de projetos com SQLite e biblioteca React conectada.
- Fase 4 — importação inicial: upload local por projeto, validação com ffprobe, metadados e armazenamento local.

## Executar

Instale FFmpeg e disponibilize `ffprobe` no PATH (ou configure `AI_VIDEO_STUDIO_FFPROBE`). A aplicação não baixa nem inclui FFmpeg.

API (Python 3.11+), a partir de `services/api`:

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
uvicorn app.main:app --host 127.0.0.1 --port 8765
```

Interface (Node.js 20+), a partir de `apps/desktop`:

```powershell
npm install
npm run dev
```

Abra o endereço local informado pelo Vite. A API também expõe OpenAPI em `http://127.0.0.1:8765/docs`. Os dados ficam no diretório local da aplicação; `AI_VIDEO_STUDIO_DATA_DIR` altera a localização.

Formatos de importação: MP4, MKV, MOV, WebM, M4V e AVI, até 5 GiB por arquivo. O fluxo importa e inspeciona mídia; reprodução, corte/renderização e tarefas retomáveis ainda não estão implementados.

Verificações automatizadas: `python -m pytest` em `services/api` e `npm run build` em `apps/desktop`. O workflow [Quality](.github/workflows/quality.yml) executa ambos em push e pull request.

## Princípios

- Processamento local por padrão; serviços externos são opcionais e explícitos.
- Importação apenas de arquivos e fontes para as quais a pessoa usuária tenha autorização.
- Nenhuma funcionalidade essencial depende de API paga, conta comercial ou serviço proprietário.
- Projetos e edições são preservados em armazenamento local.

O repositório está em desenvolvimento; capacidades ainda não implementadas são descritas como planejadas, não como disponíveis.
