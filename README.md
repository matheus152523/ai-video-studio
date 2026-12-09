# AI Video Studio

Plataforma open source e local-first para transformar vídeos autorizados em cortes curtos, com análise assistida por IA e edição não destrutiva.

## Estado

- Fase 1 — planejamento técnico: [arquitetura e escopo](docs/architecture/phase-1.md).
- Fase 2 — design: [identidade e fluxos](docs/design/phase-2.md); [tokens visuais](apps/desktop/src/styles/tokens.css).
- Fase 3 — fundação: API local de projetos com SQLite e biblioteca React.
- Fase 4 — mídia: importação local, pré-visualização, corte manual e exportação MP4.
- Fase 5 — transcrição: faster-whisper local opcional, timestamps de segmentos e palavras, cancelamento cooperativo.
- Distribuição Windows: artefatos internos do CI são identificados como não assinados e recebem manifesto SHA-256; isso não equivale a confiança do SmartScreen nem a análise antimalware. Veja [assinatura e distribuição segura](docs/security/windows-signing.md).
- Estratégia de validação Windows First para Creator Alpha/Beta: CI automática prioriza API, desktop e fluxos Windows. Os jobs de shell Linux/macOS e análise visual macOS continuam disponíveis por execução manual do workflow Quality; o suporte multiplataforma no código permanece. Veja [reativação e execução multiplataforma](docs/security/windows-signing.md#priorizacao-temporaria-windows-first).
- Fase 6 — edição inicial: cortes diretos, seleção de segmentos da transcrição e montagem ordenável de 2–30 intervalos da mesma fonte em MP4, com divisão do corte na posição atual do player, prévia do reenquadramento no formato final, rascunhos locais e exportação de SRT/VTT alinhado, inclusive para montagens e exclusão local de exports sem apagar as fontes; a prévia do MP4 exportado também fica disponível no app. Ajuste de velocidade de 0,5× a 2× mantém vídeo, áudio mixado e legendas queimadas sincronizados, e registra a duração final recalculada. Perfis H.264 locais priorizam arquivo menor (CRF 27), equilíbrio (CRF 20) ou qualidade alta (CRF 17), sem modificar as fontes. Opcionalmente, legendas da transcrição local revisada podem ser queimadas em cortes e montagens, com tamanho, posição, cor do texto e cor de destaque configuráveis, além do destaque palavra por palavra quando há timestamps disponíveis; a opção falha com mensagem clara se o intervalo não tiver legendas. Cortes e montagens também aceitam uma faixa de áudio adicional do projeto, com início na mídia, posição e duração na timeline do corte, fades de entrada/saída e volumes próprios; mixada localmente ao áudio original. Montagens podem usar corte seco ou dissolvência entre intervalos, com sobreposição sincronizada de imagem, áudio e legendas. Veja [transições da montagem](docs/editor/transitions.md).
- Biblioteca local: favoritos, tags editáveis, arquivamento reversível e coleções de projetos; projetos podem pertencer a várias coleções, filtrar-se por coleção e preservar associações em backups ZIP.
- Reenquadramento manual: saída em modo Ajustar (quadro completo com barras) ou Preencher (recorte por ponto focal horizontal/vertical); a posição é salva no rascunho e usada em cortes e montagens. Não há rastreamento automático de pessoas.
- Comandos naturais de edição: propostas locais do Ollama para alterar tamanho de legenda, proporção/ajuste ou destaque por palavra; revisão e confirmação explícitas, com ações fora da lista marcadas como não suportadas. Só o comando é enviado ao serviço local.
- Busca de transcrições: modalidade literal sempre local e modalidade semântica opcional com embeddings de um modelo já instalado no Ollama; os vetores ficam em cache local por conteúdo e modelo. Veja [busca semântica](docs/ai/semantic-search.md).
- Revisão de transcrição: correções de texto com histórico local por frase, desfazer/refazer e preservação do histórico nos backups de projeto. A transcrição também pode remover a fala correspondente do intervalo atual ou dos itens sobrepostos na fila de montagem, dividindo a imagem antes e depois da frase sem alterar a fonte. Uma nova correção após desfazer cria um novo ramo; editar ou restaurar o texto limpa timestamps por palavra, que podem ser recriados com nova transcrição. Veja [histórico de edição da transcrição](docs/ai/transcript-edit-history.md).
- Redução assistida de pausas: agrupa segmentos da transcrição separados por pausas longas, com limiar e margem ajustáveis, revisão e envio à montagem. A análise acústica opcional usa localmente a primeira faixa de áudio sem downmix, preserva os timestamps e reporta RMS/pico globais, além de métricas RMS/pico por janelas configuráveis (0,25–5 s) pela API. As variações de intensidade são evidências de amplitude, não classificações de fala ou relevância; veja [métricas acústicas por janela](docs/ai/audio-window-metrics.md). Com resultado atual, só separa grupos em silêncios medidos; sem ele, mantém a triagem anterior por timestamps. Veja [sugestões de pausa](docs/ai/speech-gap-cuts.md) e [análise local de energia](docs/ai/audio-energy-analysis.md); [decisão arquitetural](docs/architecture/adr/0002-local-audio-energy-analysis.md).
- Análise visual experimental: FFmpeg `scdet` examina localmente o primeiro stream de vídeo, registra mudanças com timestamps e intensidade, oferece sensibilidade e intervalo mínimo, usa cache local limitado e permite cancelar. A interface mostra marcadores que levam o player ao instante. Evidências acústicas e de transcrição aparecem separadamente; até medir e validar os offsets, os timestamps de modalidades distintas não são tratados como alinhados e nenhuma fusão multimodal é feita. Testes automatizados usam cenas sintéticas; precisão em gravações reais e máquinas físicas continua pendente. Mudanças de cena não são classificadas como momentos interessantes; veja [análise visual local](docs/ai/visual-scene-analysis.md) e [decisão arquitetural](docs/architecture/adr/0003-local-visual-scene-analysis.md).
- Metadados de cortes: três títulos alternativos, descrição, hashtags, palavras-chave, classificação e ideia textual de thumbnail gerados pelo Ollama local para intervalos de transcrição selecionados; propostas cacheadas e revisáveis. Veja [metadados locais](docs/ai/clip-metadata.md).
- Análise de trechos: triagem experimental por regras de texto e ranking contextual opcional com Ollama local instalado. A análise contextual é uma tarefa cancelável, validada e armazenada em cache local. Pontuações são estimativas editoriais, não classificação de viralidade; confira sugestões antes de cortar. A análise também sinaliza texto muito semelhante entre cortes em momentos distintos, sem removê-los automaticamente.
- AI Clip Intelligence 2.0 — infraestrutura inicial experimental: contrato explícito de alinhamento temporal e avaliação reproduzível do ranking atual com anotações locais. A avaliação corrige alfa nominal para contagens desiguais de anotadores e registra sistemas executados que retornam zero candidatos; não declara qualidade editorial. Não altera o ranking em produção; offsets ainda precisam ser medidos e persistidos para fusão automática. Veja [linha do tempo audiovisual](docs/ai/media-timeline.md) e [avaliação de cortes](docs/ai/clip-intelligence-evaluation.md).

## Executar

Instale FFmpeg com os encoders H.264 (libx264) e AAC e disponibilize `ffmpeg` e `ffprobe` no PATH. Variáveis `AI_VIDEO_STUDIO_FFMPEG` e `AI_VIDEO_STUDIO_FFPROBE` podem apontar para executáveis específicos. O aplicativo não baixa nem inclui FFmpeg.

API (Python 3.11+), a partir de `services/api`:

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
$env:AI_VIDEO_STUDIO_DEV_AUTH_BYPASS = "1"
uvicorn app.main:app --host 127.0.0.1 --port 8765
```

Interface (Node.js 20+), a partir de `apps/desktop`:

```powershell
npm install
npm run dev
```

Abra o endereço local informado pelo Vite. A API também expõe OpenAPI em `http://127.0.0.1:8765/docs`. Os dados ficam no diretório local da aplicação; `AI_VIDEO_STUDIO_DATA_DIR` altera a localização. Transcrição, busca semântica e análise contextual compartilham um limite local de concorrência (padrão: 1 tarefa de IA; configurável de 1 a 8 por `AI_VIDEO_STUDIO_MAX_CONCURRENT_AI_TASKS` antes de iniciar a API).

Importa MP4, MKV, MOV, WebM, M4V e AVI, até 5 GiB por arquivo. No projeto, pré-visualize a fonte, transcreva quando um modelo local estiver configurado e gere cortes de até cinco minutos. Exportação de vídeo é local e não destrói a fonte. Tarefas locais em execução não podem ser retomadas após reiniciar o serviço. Use **Backup ZIP** na biblioteca para baixar fontes, exports, transcrições e rascunhos. Use **Restaurar backup** para validar o ZIP e recuperar o projeto como um novo projeto local; o processo verifica manifesto, tamanhos, checksums e caminhos. Reserve espaço para uma cópia adicional dos vídeos. A exclusão de um projeto é bloqueada enquanto uma tarefa estiver ativa; cancele a tarefa e espere o estado final para remover o projeto com segurança.

Verificações automatizadas: `python -m pytest` em `services/api` e `npm run build`/`npm test` em `apps/desktop`. O workflow [Quality](.github/workflows/quality.yml) executa ambos, incluindo renderização audiovisual sintética, detecção de silêncio em áudio sintético, cancelamento/cache de tarefas, montagem, edição/exportação de legendas e histórico.

Guias: [transições da montagem](docs/editor/transitions.md), [perfis de qualidade de exportação](docs/editor/export-quality.md), [velocidade de reprodução](docs/editor/playback-speed.md), [comandos naturais de edição](docs/editor/natural-language-commands.md), [modelos locais de legenda](docs/editor/caption-presets.md), [instalação e dados locais](docs/installation.md), [segurança da API local](docs/security/local-api.md), [histórico de versões](CHANGELOG.md), [convivência comunitária](CODE_OF_CONDUCT.md), [contribuição](CONTRIBUTING.md), [segurança](SECURITY.md), [requisitos para integrações oficiais](docs/integrations/README.md) e [checklist de release](docs/release-checklist.md).

### Transcrição local opcional

Instale o extra `transcription` e configure `AI_VIDEO_STUDIO_WHISPER_MODEL` para apontar a um modelo faster-whisper já instalado localmente. A aplicação não baixa modelos ou tokenizers e não envia mídia para serviços externos. Veja [as instruções de transcrição](docs/ai/transcription.md) e a [triagem experimental de trechos](docs/ai/highlights.md).

### Aplicativo desktop Tauri

A shell desktop está em validação. Requer Rust e as dependências de sistema indicadas no [guia oficial de pré-requisitos do Tauri](https://v2.tauri.app/start/prerequisites/), além de FFmpeg/ffprobe instalados.

Para desenvolvimento, instale o extra desktop a partir de `services/api`, inicie a API em um terminal e rode a shell:

```powershell
python -m pip install -e ".[desktop]"
$env:AI_VIDEO_STUDIO_DEV_AUTH_BYPASS = "1"
uvicorn app.main:app --host 127.0.0.1 --port 8765
```

Em outro terminal, a partir de `apps/desktop`:

```powershell
npm install
npm run tauri:dev
```

Para criar o instalador da plataforma atual, rode `npm run tauri:build` em `apps/desktop`. O build compila a API como sidecar e inclui o código de execução de faster-whisper, mas não inclui FFmpeg nem pesos de modelo. Em builds de produção, a shell inicia e encerra o sidecar junto com o aplicativo. No modo de desenvolvimento, inicie a API separadamente.

O CI compila a shell e o sidecar em Linux, Windows e macOS; também cria e verifica instaladores Debian, MSI e DMG, incluindo instalação/remoção ou montagem em ambientes descartáveis. Um job Windows separado instala o MSI e executa E2E no WebView2 real com mídia sintética; o job usa o lockfile isolado do E2E com `npm ci`. Veja [o guia E2E](docs/testing/tauri-webview2-e2e.md). A CSP da shell permite o hostname `localhost` usado pelas sessões seguras e pela reprodução autenticada. Os checks de CI não substituem a validação em máquinas reais; suporte e publicação continuam condicionados à revisão do checklist de release.

## Princípios

- Processamento local por padrão; serviços externos são opcionais e explícitos.
- Importação apenas de arquivos e fontes para as quais a pessoa usuária tenha autorização.
- Nenhuma funcionalidade essencial depende de API paga, conta comercial ou serviço proprietário.
- Projetos e edições são preservados em armazenamento local.

O repositório está em desenvolvimento; capacidades ainda não implementadas são descritas como planejadas, não como disponíveis.


## Licença

O código original deste projeto está licenciado sob GNU AGPL-3.0-or-later; consulte [LICENSE](LICENSE). Dependências, FFmpeg e pesos de modelos podem ter licenças próprias. Consulte o [inventário preliminar de terceiros](docs/THIRD_PARTY_LICENSES.md) e o [checklist de release](docs/release-checklist.md); revise o SBOM antes de redistribuir binários.

