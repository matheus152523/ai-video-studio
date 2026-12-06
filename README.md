# AI Video Studio

Plataforma open source e local-first para transformar vídeos autorizados em cortes curtos, com análise assistida por IA e edição não destrutiva.

## Estado

- Fase 1 — planejamento técnico: [arquitetura e escopo](docs/architecture/phase-1.md).
- Fase 2 — design: [identidade e fluxos](docs/design/phase-2.md); [tokens visuais](apps/desktop/src/styles/tokens.css).
- Fase 3 — fundação: API local de projetos com SQLite e biblioteca React.
- Fase 4 — mídia: importação, pré-visualização, corte manual por intervalo e exportação MP4 local.

## Executar

Instale FFmpeg com os encoders H.264 (libx264) e AAC e disponibilize `ffmpeg` e `ffprobe` no PATH. Variáveis `AI_VIDEO_STUDIO_FFMPEG` e `AI_VIDEO_STUDIO_FFPROBE` podem apontar para executáveis específicos. O aplicativo não baixa nem inclui FFmpeg.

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

Importa MP4, MKV, MOV, WebM, M4V e AVI, até 5 GiB por arquivo. No projeto, use o player para revisar a fonte, informe início e fim em segundos e gere um corte MP4. Exportações são locais e cada corte pode ter até 5 minutos. A renderização é síncrona e não pode ser retomada após interrupção; a mídia original permanece intacta.

Verificações automatizadas: `python -m pytest` em `services/api` e `npm run build` em `apps/desktop`. O workflow [Quality](.github/workflows/quality.yml) executa ambos, incluindo um teste de renderização com vídeo sintético.

## Princípios

- Processamento local por padrão; serviços externos são opcionais e explícitos.
- Importação apenas de arquivos e fontes para as quais a pessoa usuária tenha autorização.
- Nenhuma funcionalidade essencial depende de API paga, conta comercial ou serviço proprietário.
- Projetos e edições são preservados em armazenamento local.

O repositório está em desenvolvimento; capacidades ainda não implementadas são descritas como planejadas, não como disponíveis.
