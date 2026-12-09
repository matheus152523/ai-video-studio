# Creator Alpha — validação em condições reais

**Estado:** concluída a validação funcional e de desempenho com mídia real autorizada e modelo local (`faster-whisper-small` em CPU INT8), na branch independente `antigravity/creator-alpha-real-world-qa`.
**Data:** 2026-12-09 (America/Sao_Paulo)
**SHA da `main` sincronizada:** `c482448ea6fb0442f1faf4ba748b11c241fa4e61` (inclui PRs #27, #28 e #30 Windows First)
**Commit base da validação local:** `201cbdc17bf46516d5282c89c7011981c1cb736f`
**Branch de QA:** `antigravity/creator-alpha-real-world-qa`
**PR #29:** preservado intacto e documentado abaixo (`creator-alpha-real-world-validation`).

---

## Parte 1 — Evidências preservadas do PR #29 (prontidão, carga e expiração do modelo)

> Registro original da etapa anterior (`creator-alpha-real-world-validation`, commit `48d3ed5732ac0c6f2bb65459d59bed9a1a4cf41f`), preservado sem perda de contexto.

### Ambiente verificado (PR #29)

- Windows 11 Pro, build 26300; AMD Ryzen 7 5800X; NVIDIA GTX 1660, 6 GiB; 15,92 GiB de RAM visível.
- WebView2 Evergreen `158.0.4370.61`.
- Na primeira coleta havia 2,04 GiB de RAM livre. Antes da carga do modelo havia 4,92 GiB disponíveis; durante a carga, 4,69 GiB; após a expiração do cache, 5,00 GiB. O snapshot global da GPU mostrou 1.567 MiB usados e 18% de utilização; não é atribuível ao AI Video Studio.
- Pins do repositório: Node `24.23.0`, Python `3.13.17`, Rust/Cargo `1.100.1`. Os executáveis padrão continuam Node `26.14.0` e Python `3.11.9`; Rust/Cargo correspondem aos pins.
- O tree do SHA `5b1dd9a0ff42db4c7a434dded8bed373a88d8793` é idêntico ao tree do PR #27 (`8ffa350447c47f9909349c8c8e9901057781259b`). Nesse tree, o `tauri:dev` compilou, abriu a janela “AI Video Studio”, Vite respondeu HTTP 200 e a API local respondeu `{"status":"ok","database":"connected"}`.
- A execução [Quality da main](https://github.com/matheus152523/ai-video-studio/actions/runs/48200718700), SHA `5b1dd9a0ff42db4c7a434dded8bed373a88d8793`, concluiu com sucesso em todos os jobs, incluindo `Tauri WebView2 E2E (Windows)`.

### Modelo e probe de carga/TTL sem inferência (PR #29)

- Modelo local obtido para teste local na revisão Hub `536b0662742c02347bc0e980a01041f333bce120`: `model.bin` (483.546.902 bytes, SHA-256 `3e305921506d8872816023e4c273e75d2419fb89b24da97b4fe7bce14170d671`), `config.json`, `tokenizer.json`, `vocabulary.txt` e `README.md` — total **486.214.370 bytes (463,69 MiB)**.
- Discrepância de licença documentada: `faster-whisper`, `CTranslate2` e o checkpoint `Systran/faster-whisper-small` declaram MIT; o cartão `openai/whisper-small` no Hub declara Apache-2.0 nos metadados. Ambas são permissivas para uso local isolado e o modelo não é distribuído com o aplicativo.
- Probe pelo carregador real da API (CPU INT8, até 8 threads, `num_workers=1`, `local_files_only=True`): carga em **0,94 s**; RSS de **67,4 MiB** para **330,2 MiB** (+262,8 MiB). Após TTL de 120 s (+10 s de margem), cache vazio e RSS **72,7 MiB** (queda de 257,6 MiB).

---

## Parte 2 — Validação real com mídia autorizada e correções

### Ambiente e versões fixadas utilizadas

- **Python:** `3.13.17` em `services/api/.venv` com `--require-hashes` (`requirements-dev.lock` + `requirements-transcription.lock`).
- **Node.js / npm:** `24.23.0` / `11.21.3` isolados para `apps/desktop` (`npm ci` com `0` vulnerabilidades).
- **Rust / Cargo:** `1.100.1`.
- **FFmpeg / ffprobe:** `N-129650-g2b5f17425f-20261208`.
- **Hardware:** AMD Ryzen 7 5800X (8 núcleos / 16 threads), NVIDIA GeForce GTX 1660 (6.144 MiB VRAM, driver `616.92`), 15,92 GiB RAM, Windows 11 Pro (Build 26300).
- **Mídia real autorizada testada (armazenamento local fora do repositório):** arquivo MP4 de `160.457.673` bytes (`1920×1080`, `h264` High `yuv420p`, `30 fps`, `18.582` frames; vídeo `619,400 s` e áudio `aac` stereo `44100 Hz` com `619,461950 s`). Integridade do arquivo original confirmada por SHA-256 idêntico antes e depois de todos os testes; nenhum trecho privado da transcrição ou caminho local do usuário é publicado aqui.

### Bugs reais encontrados e corrigidos

1. **Bug #1 — Crash de transcrição real com `av==19.0.2` (`TypeError` em `av.open(..., metadata_errors="ignore")`)**
   - **Sintoma:** `faster-whisper 1.2.1` chamava `decode_audio(str(audio_path))`, falhando imediatamente em Python 3.13 com `av==19.0.2` fixado nos lockfiles (`TypeError: open() got an unexpected keyword argument 'metadata_errors'`).
   - **Correção:** [`services/api/app/transcription.py`](../../services/api/app/transcription.py) agora valida estritamente o cabeçalho e o conteúdo do WAV PCM16 mono 16 kHz já extraído pelo FFmpeg via stdlib `wave` (`_load_pcm16_mono_wav`) e converte para `float32` via `numpy`, evitando PyAV. Arquivos corrompidos, vazios, truncados ou em formato inesperado sempre lançam `LocalTranscriptionError`, sem fallback silencioso que mascare erros reais; o retorno de caminho (`str(audio_path)`) só ocorre após a validação do WAV quando `numpy` não está instalado (cenário restrito a mocks em testes unitários sem o runtime opcional de transcrição).
2. **Bug #2 — Ranker determinístico falhava em timestamps pontuais de palavras (`start == end`)**
   - **Sintoma:** Nos 392 segmentos reais gerados pelo `faster-whisper-small`, **94 palavras** tinham duração zero (`start == end`, ex.: `0.68 -> 0.68`), fazendo `normalize_transcript_segments` lançar `DeterministicClipInputError` e abortar `POST /api/v1/transcriptions/{id}/highlights`.
   - **Correção:** [`services/api/app/clip_intelligence_deterministic/contracts.py`](../../services/api/app/clip_intelligence_deterministic/contracts.py) passou a aceitar `w_end >= w_start` mantendo rejeição para `w_end < w_start`.
3. **Bug #3 — Restauração de backup ZIP rejeitava transcrições reais com HTTP 422 e perdia metadados de export**
   - **Sintoma:** `POST /api/v1/projects/restore` rejeitava o próprio backup do projeto real com `422 The backup contains invalid word timestamps.` pelo mesmo critério `word["end"] <= word["start"]`. Além disso, `backup_project` / `restore_project_backup` não incluíam `playback_speed`, `quality_preset`, `transition` e `transition_duration_seconds` dos cortes/montagens.
   - **Correção:** [`services/api/app/main.py`](../../services/api/app/main.py) atualizado para aceitar `word["end"] >= word["start"]` (rejeitando booleanos e intervalos invertidos) e preservar os campos completos de export com valores padrão compatíveis com backups legados.
4. **Bug #4 — Legendas ASS queimadas cortavam horizontalmente em saídas `9:16`**
   - **Sintoma:** Inspeção visual dos frames `9:16` (`720×1280`) exportados mostrou texto cortado nas bordas laterais devido a `WrapStyle: 2` (sem quebra de linha) e `PlayResX: 1920 / PlayResY: 1080` fixos em `create_ass_caption_file`.
   - **Correção:** [`services/api/app/media.py`](../../services/api/app/media.py) (`resolve_output_dimensions`) e [`services/api/app/main.py`](../../services/api/app/main.py) (`create_ass_caption_file`) passaram a usar `WrapStyle: 0`, `PlayResX`/`PlayResY` proporcionais à saída e margens/tamanho de fonte escalados; frames `9:16` re-renderizados confirmaram quebra limpa e acentuação PT-BR legível.
5. **Bug #5 — Prévia inline de cortes `9:16` expandia sem limite na lista de exportados**
   - **Sintoma:** Na interface React (`1280×900`), abrir `<details className="clip-preview">` de um MP4 `9:16` (`720×1280`) expandia o `<video>` em largura/altura nativa, comprimindo o rótulo e empurrando botões de ação para fora da linha.
   - **Correção:** [`apps/desktop/src/styles/app.css`](../../apps/desktop/src/styles/app.css) ajustado com `flex-wrap: wrap`, posicionamento em linha dedicada para `.clip-preview[open]` e limite `max-width: min(100%, 360px); max-height: 420px`. Revalidação ao vivo confirmou o vídeo em `236,25×420` com todos os botões visíveis.

### Medições de transcrição real PT-BR, cache e recursos (Issue #10)

| Métrica | Valor observado |
|---|---|
| Importação (`160,46 MB`, 10 min 19 s) + `ffprobe` + SHA-256 | `1,126 s` |
| Idioma detectado / probabilidade | `pt` / `0,9847` |
| Segmentos / palavras extraídas | `392` segmentos / `2.124` palavras |
| Tempo total de transcrição (CPU INT8, até 8 threads) | `337,91 s` (RTF ≈ `0,545×`) |
| RSS baseline do processo API | `61,77 MiB` |
| RSS logo após carga do modelo | `505,99 MiB` |
| Pico de RSS durante inferência real | `1.156,50 MiB` |
| Pico de CPU do processo API (8 threads) | `806,6 %` (~8 núcleos lógicos) |
| RSS logo após término da transcrição | `398,75 MiB` |
| RSS após TTL de 120 s (medido em +120 s e +135 s) | `137,47 MiB` (**queda de `261,25 MiB`** devolvidos ao SO) |
| VRAM da GTX 1660 durante transcrição | `1.398–1.589 MiB` usados (baseline `1.589 MiB`; Whisper rodou em CPU INT8 sem alocar VRAM) |

### Avaliação funcional, editorial e limitações conhecidas (Issue #11)

- **Qualidade da transcrição PT-BR:** Boa cobertura em trechos de fala clara (pontuação, acentuação PT-BR, números e timestamps de palavras coerentes); em trechos com múltiplas vozes sobrepostas/ruído alto (`466–521 s`), o modelo `small` gerou alucinações pontuais misturando caracteres de outros idiomas.
- **Cortes automáticos (`deterministic-ranker-v1`, `2,236 s`) e limitação editorial:** Gerou 5 candidatos (`44,3 s` a `58,84 s`, pontuações `83–87`). Quatro deles (`50,62–101,73 s`, `112,70–171,54 s`, `296,50–344,54 s`, `409,78–454,08 s`) corresponderam a blocos temáticos completos em português.
  - **Limitação editorial registrada para investigação posterior (sem alterar o ranker neste PR):** o candidato classificado em 1.º lugar (`466,24–521,36 s`, score `87`) recebeu pontuação elevada porque a alucinação multilíngue gerada pelo `faster-whisper-small` naquele trecho de vozes sobrepostas inflou artificialmente a densidade lexical/diversidade de tokens do ranker heurístico. Isso reforça que os scores são estimativas heurísticas e não validação editorial; investigação de mitigação de ruído/alucinação fica para etapa futura com conjunto anotado separado.
  - Sem anotações humanas de referência para esta mídia, não há métricas P@K/Recall@K/IoU publicadas.
- **Análise acústica e visual:**
  - Áudio (`silencedetect` + janelas de 1 s): `1,529 s` (cache hit `0,005 s`), `rms_dbfs=-17,46`, `peak_dbfs=0,0`, `16` silêncios, `620` janelas.
  - Visual (`scdet`, max 640 px): `12,351 s` (cache hit `0,004–0,007 s`), `118` mudanças de cena.
- **Edição, legendas, enquadramento `9:16`, exportações e sincronização A/V (`ffprobe`):**
  - Rascunho (`PUT/GET edit-draft`), revisão de transcrição (`PATCH` + `undo` + `redo`), busca literal (`20` ocorrências) e exportação SRT/VTT (transcrição completa e por corte) validados.
  - Cortes individuais testados (`9:16 fill` + karaokê em `1,582 s`, `9:16 fit` 1,25× em `1,162 s`, `original` próximo ao fim `604–619 s` em `1,901 s`), montagens `cut` (`3,589 s`) e `crossfade` (`4,119 s`) em `9:16` com legendas queimadas, e exportação em lote de 2 cortes na interface React ao vivo (`http://127.0.0.1:1420/`).
  - Todos os MP4s verificados via `ffprobe` apresentaram `720×1280` (para `9:16`) ou `1920×1080` (para `original`), `h264` + `aac`, e diferença de início/duração A/V `<= 33,33 ms` (≤ 1 frame a 30 fps).
- **Cancelamento, persistência e recuperação:**
  - Cancelamento cooperativo durante transcrição real concluiu em `0,521 s` (`cancelled`, `0` temporários `.transcription-tmp`); análise acústica e visual também canceladas; `DELETE /projects/{id}` bloqueado com `HTTP 409` enquanto tarefa estava ativa.
  - Persistência confirmada após reinício da API; backup ZIP (`188.835.868` bytes, `12` arquivos) e restauração (`2,044 s`, `1` mídia, `10` cortes) concluídos com sucesso após a correção.

### Verificação automatizada após sincronização com `main` (`c482448`) e resolução da revisão técnica do PR #32

- **P1 — Preservação integral das legendas ASS com palavras pontuais (`start == end`):** `create_ass_caption_file` ([`services/api/app/main.py`](../../services/api/app/main.py)) deixou de descartar palavras pontuais no modo `caption_word_highlight`. Quando qualquer palavra no intervalo selecionado tem duração zero ou timestamps inválidos, o segmento faz fallback integral para o texto completo sem inventar timestamps; segmentos com palavras estritamente positivas preservam integralmente o destaque karaokê `{\k...}`. SRT e VTT foram confirmados inalterados, e amostras sintéticas renderizadas em `9:16`, `1:1` e `16:9` foram inspecionadas visualmente.
- **P2 — Validação de WAV truncado e fallback de NumPy:** `_load_pcm16_mono_wav` ([`services/api/app/transcription.py`](../../services/api/app/transcription.py)) passou a comparar `expected_frames` declarados no cabeçalho com `file_size` e com os frames efetivamente lidos, rejeitando arquivos truncados (inclusive com payload de comprimento par e com chunks anteriores como `JUNK`) com `LocalTranscriptionError`. Por padrão (`allow_path_fallback=False`), a ausência de NumPy lança `LocalTranscriptionError`; o fallback por caminho só é habilitado em `transcribe_media` quando `WhisperModel` não pertence ao módulo `faster_whisper` (mocks em testes unitários), ainda validando o WAV completo.
- **P2 — Análise de memória na decodificação WAV e otimização incremental:**
  - **Causa das alocações anteriores:** a leitura integral (`readframes(getnframes())`, `2 B/amostra`) seguida de `.astype(np.float32)` (`4 B/amostra`) e `/ 32768.0` fora do lugar (`4 B/amostra`) criava pico de **`10 B/amostra`** (`2 + 4 + 4`), ou `2,5×` o tamanho final necessário (`4 B/amostra`).
  - **Otimização aplicada:** pré-alocação do array final `float32` (`expected_frames`) e conversão em blocos de 60 s (`_WAV_DECODE_CHUNK_FRAMES = 960.000` frames ≈ `1,83 MiB` PCM16) diretamente no slice de destino com multiplicação in-place por `np.float32(1.0 / 32768.0)` (verificada bit-a-bit idêntica nos `65.536` valores `int16`).
  - **Medição real (fixture WAV sintético de 10 min, `9.600.000` amostras, `18,31 MiB` em disco, `tracemalloc`/`psutil`):**
    - Antes (leitura integral + cópias): pico `tracemalloc` **`91,56 MiB`**, delta RSS **`+55,01 MiB`**.
    - Depois (blocos de 60 s + escala in-place): pico `tracemalloc` **`40,29 MiB`** (**`-51,27 MiB` / `-56,0 %`**), final **`36,62 MiB`**, delta RSS **`+36,66 MiB`**.
  - **Estimativas analíticas por duração (`16 kHz` mono; não são medições reais para 30–180 min):**

| Duração | Amostras | Array final `float32` (`4 B/amostra`) | Pico estimado antes (`10 B/amostra`) | Pico estimado depois (`4 B/amostra` + bloco `1,83 MiB`) | Economia estimada no pico |
|---|---|---|---|---|---|
| 10 min *(medido acima: `40,29 MiB`)* | `9.600.000` | `36,62 MiB` | `91,55 MiB` | `38,45 MiB` | `-53,10 MiB` |
| 30 min *(estimativa)* | `28.800.000` | `109,86 MiB` | `274,66 MiB` | `111,69 MiB` | `-162,97 MiB` |
| 60 min *(estimativa)* | `57.600.000` | `219,73 MiB` | `549,32 MiB` | `221,56 MiB` | `-327,76 MiB` |
| 120 min *(estimativa)* | `115.200.000` | `439,45 MiB` | `1.098,63 MiB` | `441,28 MiB` | `-657,35 MiB` |
| 180 min *(estimativa)* | `172.800.000` | `659,18 MiB` | `1.647,95 MiB` | `661,01 MiB` | `-986,94 MiB` |

  - *Nota:* o pico de RSS total observado anteriormente na transcrição real de `619,46 s` (`1.156,50 MiB`) inclui pesos/execução do modelo `faster-whisper-small`, VAD/ONNX, extratores de features e runtime Python/CTranslate2; a otimização acima reduz exclusivamente as cópias temporárias do decodificador WAV.
- **P2 — Cobertura de renderização ASS com FFmpeg real e backups legados:**
  - Adicionados testes sintéticos de renderização real com FFmpeg cobrindo `9:16` (`720×1280`), `1:1` (`1080×1080`), `16:9` (`1280×720`) e `original` em `720p`/`1080p`, com textos longos, acentuação PT-BR, destaque palavra a palavra, palavras de duração zero, quebra de linhas e verificação de pixels nas bordas laterais (`0` pixels de legenda estourando as margens).
  - Adicionado teste de restauração de backup legado sem `playback_speed`, `quality_preset`, `transition` e `transition_duration_seconds`, confirmando os defaults (`1.0`, `"standard"`, `"cut"`, `0.0`) e preservando rejeição `422` para parâmetros inválidos e path traversal.
- **API (`services/api`):** `python -m pytest` — **185 passed, 4 skipped**.
- **Desktop (`apps/desktop`):** `npm run build` (`tsc --noEmit && vite build`) aprovado e `npm test` — **31 passed, 0 failed**.
