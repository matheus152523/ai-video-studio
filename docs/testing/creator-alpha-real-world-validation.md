# Creator Alpha — validação em condições reais

**Estado:** parcial; validação editorial e de desempenho real bloqueada por falta de mídia autorizada e modelo local.  
**Data:** 2026-12-08 (America/Sao_Paulo)  
**SHA da main:** `5b1dd9a0ff42db4c7a434dded8bed373a88d8793`  
**Branch de QA:** `creator-alpha-real-world-validation`  
**PR #28:** aberto e mantido sob responsabilidade do Codex; esta validação não altera seus arquivos.

## Ambiente verificado

- Windows 11 Pro, build 26300; AMD Ryzen 7 5800X; NVIDIA GTX 1660, 6 GiB; 15,92 GiB de RAM visível.
- WebView2 Evergreen `158.0.4370.61`.
- No momento da coleta havia 2,04 GiB de RAM livre. O snapshot global da GPU mostrou 1.567 MiB usados e 18% de utilização; não é atribuível ao AI Video Studio. CPU e VRAM por processo não foram medidos.
- Pins do repositório: Node `24.23.0`, Python `3.13.17`, Rust/Cargo `1.100.1`. Os executáveis padrão disponíveis agora são Node `26.14.0` e Python `3.11.9`; Rust/Cargo correspondem aos pins. Não instalei nem alterei runtimes globalmente nesta etapa.
- O tree do SHA atual da main é idêntico ao tree do PR #27 (`8ffa350447c47f9909349c8c8e9901057781259b`). Nesse tree, o `tauri:dev` foi executado com runtimes isolados fixados: compilou, abriu a janela “AI Video Studio”, Vite respondeu HTTP 200 e a API local respondeu `{"status":"ok","database":"connected"}`. Isso é evidência local do mesmo conteúdo, não uma nova execução após o merge.

## Modelo e cache de transcrição

Não há `AI_VIDEO_STUDIO_WHISPER_MODEL` configurada nos escopos verificados, cache Hugging Face padrão, nem o diretório de exemplo documentado. A busca foi limitada a esses locais conhecidos; não houve varredura de arquivos pessoais. Nenhum modelo foi baixado ou carregado.

O código atual aceita somente um modelo CTranslate2 local e instancia Faster Whisper em CPU INT8, com até 8 threads e `local_files_only=True`. O cache mantém uma instância; a chave considera o caminho resolvido e tamanho/mtime de `model.bin`, `config.json` e `tokenizer.json`. Após 120 segundos sem uso, remove as referências e chama `gc.collect()`. Os testes unitários existentes verificam reutilização, invalidação e expiração com objetos sintéticos. Isso não prova que o Windows devolve memória física ao sistema; RAM/CPU durante inferência real e liberação após inatividade continuam sem medição.

**Candidato para primeira avaliação:** [Systran/faster-whisper-small](https://huggingface.co/Systran/faster-whisper-small), 244 milhões de parâmetros, multilíngue e marcado com português. O `model.bin` tem 483.546.902 bytes (SHA-256 `3e305921506d8872816023e4c273e75d2419fb89b24da97b4fe7bce14170d671`); arquivos de configuração/tokenizer/vocabulário elevam o total para aproximadamente 464 MiB. A API do Hub identifica o revision SHA `536b0662742c02347bc0e980a01041f333bce120` e declara licença MIT. **Há uma discrepância a revisar antes de qualquer obtenção:** os metadados do modelo original [OpenAI Whisper small](https://huggingface.co/openai/whisper-small) declaram Apache-2.0, enquanto o repositório de conversão declara MIT; não baixarei o checkpoint até a licença aplicável ser confirmada e o usuário autorizar.

Como referência externa, o README do [faster-whisper](https://github.com/SYSTRAN/faster-whisper) reporta, para o modelo small CPU INT8, 1.477 MB de RAM e 1 min 42 s para 13 min de áudio em um Intel i7-12700K com 8 threads. Não é uma medição no Ryzen de referência nem uma garantia. O cartão do modelo não fornece métrica de erro em português; suporte ao idioma não equivale a precisão editorial validada. A aplicação atual não seleciona GPU, portanto não instalei CUDA/cuDNN. Com apenas 2,04 GiB livres na coleta, a inferência real deve aguardar mais margem de memória.

## Evidências já disponíveis

Resultados anteriores no mesmo tree, sem repetição nesta etapa: API **172 aprovados / 4 ignorados**; desktop **31/31** e build aprovado; sidecar e verificação do runtime aprovados. No PR #27, a CI do mesmo tree passou API, desktop, shells Linux/macOS/Windows, análise visual Windows/macOS, SBOM, Context Packs e E2E Tauri/WebView2 Windows. Na execução [Quality da main](https://github.com/matheus152523/ai-video-studio/actions/runs/48200718700), SHA `5b1dd9a0ff42db4c7a434dded8bed373a88d8793`, os jobs API, desktop, shells Windows/Linux/macOS, análise visual Windows/macOS e artifact provenance passaram; `Tauri WebView2 E2E (Windows)` ainda estava em andamento na última consulta. Não foi declarada conclusão da execução.

As fixtures e benchmarks sintéticos previamente anotados na Issue #11 permanecem referências de processamento, não de transcrição real, qualidade de cortes ou uso de memória por modelo. Não foram repetidos.

## Critérios desta validação

| Critério | Estado | Evidência / bloqueio |
|---|---|---|
| Hardware e WebView2 | **Aprovado** | Ambiente identificado acima; RAM livre observada é baixa para inferência com margem segura. |
| Inicialização Tauri em desenvolvimento | **Aprovado** | Smoke test local no tree idêntico ao atual; janela, Vite e API responderam. |
| Versões fixadas | **Parcial** | Pins confirmados; Python/Node no PATH divergem. A execução local anterior usou versões isoladas, sem mudança global. |
| Modelo Faster Whisper disponível | **Bloqueado** | Nenhum caminho configurado/cache padrão encontrado; obtenção exige confirmação de licença e autorização explícita. |
| Mídias reais autorizadas | **Bloqueado** | Nenhum caminho de mídia ou autorização específica por arquivo fornecido. |
| Transcrição portuguesa, precisão e timestamps reais | **Bloqueado** | Dependem do modelo e das mídias; nenhuma inferência real foi executada. |
| Ranking, coerência editorial e métricas P/R/IoU | **Bloqueado** | Não há mídia nem anotações humanas de referência. Scores automatizados não serão tratados como qualidade editorial. |
| Importação, reprodução, edição 9:16, legendas e exportação com conteúdo real | **Não executado** | Não há arquivos fornecidos; cobertura sintética existente não substitui o fluxo real. |
| Exportação em lote pela interface, persistência/reabertura e cancelamento com conteúdo real | **Não executado** | Requer iniciar o fluxo com mídia autorizada; testes/CI sintéticos anteriores não validam esta sessão real. |
| Cache e expiração lógica | **Aprovado** | Implementação e testes de reutilização/invalidação/TTL existem; a CI do tree do PR #27 passou. |
| Reclaim de RAM/CPU após inferência real | **Bloqueado** | Exige carregar e usar um modelo real, ainda não autorizado/disponível. |
| Benchmark real de transcrição/exportação | **Bloqueado** | Sem modelo e mídia; sem métricas locais inventadas. |

## Próximos insumos necessários

Fornecer caminhos locais para amostras autorizadas: podcast em português, entrevista com múltiplos interlocutores, gameplay com comentários, gravação com ruído e um vídeo de 30–60 minutos. Para cada arquivo, informar duração, resolução/FPS e a autorização de uso. Para métricas editoriais, incluir anotações próprias de intervalos relevantes no formato descrito em `docs/ai/clip-intelligence-evaluation.md`.

Informar também se já existe outro diretório local Faster Whisper fora dos locais padrão consultados. Caso não exista, autorizar ou recusar explicitamente o download de aproximadamente 464 MiB do candidato acima após revisar a discrepância de licença. Nenhuma obtenção ocorrerá antes da autorização.
