# Creator Alpha — validação em condições reais

**Estado:** parcial; o modelo local foi carregado e sua expiração medida; a validação funcional/editorial com mídia real segue bloqueada porque a pasta autorizada está vazia.
**Data:** 2026-12-08 (America/Sao_Paulo)  
**SHA da main:** `5b1dd9a0ff42db4c7a434dded8bed373a88d8793`  
**Branch de QA:** `creator-alpha-real-world-validation`  
**PR #28:** aberto e mantido sob responsabilidade do Codex; esta validação não altera seus arquivos.

## Ambiente verificado

- Windows 11 Pro, build 26300; AMD Ryzen 7 5800X; NVIDIA GTX 1660, 6 GiB; 15,92 GiB de RAM visível.
- WebView2 Evergreen `158.0.4370.61`.
- Na primeira coleta havia 2,04 GiB de RAM livre. Antes da carga do modelo havia 4,92 GiB disponíveis; durante a carga, 4,69 GiB; após a expiração do cache, 5,00 GiB. O snapshot global da GPU mostrou 1.567 MiB usados e 18% de utilização; não é atribuível ao AI Video Studio. CPU e VRAM por processo não foram medidos.
- Pins do repositório: Node `24.23.0`, Python `3.13.17`, Rust/Cargo `1.100.1`. Os executáveis padrão continuam Node `26.14.0` e Python `3.11.9`; Rust/Cargo correspondem aos pins. Usei Python `3.13.17` portátil em diretório temporário para o probe; o instalador assinado falhou e não alterou configurações globais. A inicialização Tauri anterior no mesmo tree usou os pins isolados.
- O tree do SHA atual da main é idêntico ao tree do PR #27 (`8ffa350447c47f9909349c8c8e9901057781259b`). Nesse tree, o `tauri:dev` foi executado com runtimes isolados fixados: compilou, abriu a janela “AI Video Studio”, Vite respondeu HTTP 200 e a API local respondeu `{"status":"ok","database":"connected"}`. Isso é evidência local do mesmo conteúdo, não uma nova execução após o merge.

## Modelo e cache de transcrição

O modelo multilíngue small de 244 milhões de parâmetros (marcado para português, sem precisão portuguesa específica publicada) foi baixado após a autorização condicional para a pasta local de testes, fora do repositório. A revisão Hub `536b0662742c02347bc0e980a01041f333bce120` contém `model.bin` (483.546.902 bytes), `config.json`, `tokenizer.json`, `vocabulary.txt` e o cartão; total **486.214.370 bytes (463,69 MiB)**. O SHA-256 de `model.bin` foi verificado contra a API do Hub: `3e305921506d8872816023e4c273e75d2419fb89b24da97b4fe7bce14170d671`. Não houve varredura de outros caminhos pessoais. A pasta de vídeos autorizada existe, mas está vazia; nenhum arquivo de mídia foi aberto.

**Origem e licenças (verificação pública, não parecer jurídico):**
- O software [faster-whisper](https://github.com/SYSTRAN/faster-whisper/blob/master/LICENSE) e o conversor [CTranslate2](https://github.com/OpenNMT/CTranslate2/blob/master/LICENSE) declaram MIT. O cartão do [checkpoint Systran](https://huggingface.co/Systran/faster-whisper-small/tree/536b0662742c02347bc0e980a01041f333bce120) informa que é uma conversão de `openai/whisper-small`, declara MIT e não lista arquivo de licença separado.
- O README e o arquivo LICENSE do [repositório oficial OpenAI Whisper](https://github.com/openai/whisper) declaram MIT para código e pesos. Em contraste, o cartão do [modelo OpenAI no Hub](https://huggingface.co/openai/whisper-small) traz metadata `Apache-2.0`. A discrepância permanece documentada; não foi possível determinar qual metadata deve prevalecer.
- MIT e Apache-2.0 são permissivas para este uso local isolado e não geram conflito de copyleft com o código AGPL-3.0 do aplicativo. O modelo não foi copiado ao repositório, incorporado ao app ou redistribuído. Qualquer empacotamento/publicação do modelo exige revisão própria e preservação dos avisos aplicáveis.

O lockfile de transcrição foi instalado com hashes em venv Python `3.13.17`: Faster Whisper `1.2.1`, CTranslate2 `4.9.2` e dependências fixadas. A carga foi medida chamando o carregador real da API, que seleciona explicitamente `device="cpu"`, `compute_type="int8"`, no máximo 8 threads, `num_workers=1` e `local_files_only=True`. O modelo carregou em **0,94 s**; RSS do processo passou de **67,4 MiB** para **330,2 MiB** (+262,8 MiB), com 4,92 GiB livres antes e 4,69 GiB durante a amostra. Após aguardar o TTL real de 120 s (+10 s de margem), o cache estava vazio; RSS era **72,7 MiB** (queda de 257,6 MiB em relação à carga) e a RAM disponível era 5,00 GiB. Isso valida carga e expiração do modelo real, mas **não** mede inferência, pico de memória durante transcrição nem a responsividade da interface.

O benchmark upstream do [faster-whisper](https://github.com/SYSTRAN/faster-whisper) reporta, para small CPU INT8, 1.477 MB de RAM e 1 min 42 s para 13 min de áudio em Intel i7-12700K/8 threads; é apenas referência, não medição neste Ryzen. O cartão do modelo não fornece métrica de erro em português; suporte ao idioma não equivale a precisão editorial validada. Não foi instalada CUDA/cuDNN e a VRAM não foi usada intencionalmente.

## Evidências já disponíveis

Resultados anteriores no mesmo tree, sem repetição nesta etapa: API **172 aprovados / 4 ignorados**; desktop **31/31** e build aprovado; sidecar e verificação do runtime aprovados. No PR #27, a CI do mesmo tree passou API, desktop, shells Linux/macOS/Windows, análise visual Windows/macOS, SBOM, Context Packs e E2E Tauri/WebView2 Windows. A execução [Quality da main](https://github.com/matheus152523/ai-video-studio/actions/runs/48200718700), SHA `5b1dd9a0ff42db4c7a434dded8bed373a88d8793`, concluiu com sucesso: todos os jobs passaram, incluindo `Tauri WebView2 E2E (Windows)`. A instalação isolada das dependências de transcrição com `--require-hashes` também passou; o probe de carga/TTL do modelo real acima passou, sem executar transcrição.

As fixtures e benchmarks sintéticos previamente anotados na Issue #11 permanecem referências de processamento, não de transcrição real, qualidade de cortes ou uso de memória por modelo. Não foram repetidos.

## Tentativa após inclusão de mídia

Em `2026-12-08 22:45 -03:00`, após a indicação de que um vídeo havia sido colocado na pasta autorizada, consultei recursivamente somente essa pasta. O diretório existia, mas a consulta retornou **0 arquivos**. Não executei ffprobe, importação, transcrição, cortes, legendas ou exportação, para não acessar outro caminho nem substituir a mídia ausente por fixtures sintéticas. O worktree também não contém `apps/desktop/node_modules`; como downloads adicionais foram proibidos, não tentei iniciar a interface neste turno. Na coleta havia 4,77 GiB de RAM disponível e 168,14 GiB livres em disco.

## Critérios desta validação

| Critério | Estado | Evidência / bloqueio |
|---|---|---|
| Hardware e WebView2 | **Aprovado** | Ambiente identificado; havia 4,69 GiB disponíveis durante a carga real do modelo. Inferência ainda não executada. |
| Inicialização Tauri em desenvolvimento | **Aprovado** | Smoke test local no tree idêntico ao atual; janela, Vite e API responderam. |
| Versões fixadas | **Parcial** | Pins confirmados; Python/Node no PATH divergem. A execução local anterior usou versões isoladas, sem mudança global. |
| Modelo Faster Whisper disponível | **Aprovado para teste local** | Revisão fixada e hash do modelo verificado; uso apenas local por causa da divergência de metadata de licença. |
| Mídias reais autorizadas | **Bloqueado** | Nova consulta em 22:45 -03:00 encontrou 0 arquivos na pasta indicada. |
| Transcrição portuguesa, precisão e timestamps reais | **Bloqueado** | Dependem do modelo e das mídias; nenhuma inferência real foi executada. |
| Ranking, coerência editorial e métricas P/R/IoU | **Bloqueado** | Não há mídia nem anotações humanas de referência. Scores automatizados não serão tratados como qualidade editorial. |
| Importação, reprodução, cortes/ajuste manual, 9:16, legendas e exportação com conteúdo real | **Não executado** | Não há arquivos visíveis na pasta autorizada; cobertura sintética existente não substitui o fluxo real. |
| Exportação em lote pela interface, persistência/reabertura e cancelamento com conteúdo real | **Não executado** | Requer iniciar o fluxo com mídia autorizada; testes/CI sintéticos anteriores não validam esta sessão real. |
| Cache e expiração lógica | **Aprovado** | Testes unitários e probe com pesos reais passaram; cache vazio após TTL 120 s e RSS caiu 257,6 MiB. |
| Reclaim de RAM após inferência real | **Não executado** | Não houve transcrição; a medição de RSS é somente após carga/expiração sem inferência. |
| Benchmark real de transcrição/exportação | **Bloqueado** | Sem mídia no diretório autorizado; não foram inventadas métricas. |

## Próximos insumos necessários

O vídeo informado pelo usuário não estava visível na pasta autorizada na última consulta (0 arquivos). Torná-lo visível ali e informar o nome do arquivo, duração e resolução/FPS; não será pesquisado em outro local. Para métricas editoriais, incluir anotações próprias de intervalos relevantes no formato descrito em `docs/ai/clip-intelligence-evaluation.md`.

O modelo foi obtido somente para teste local, após revisão e autorização. A divergência OpenAI MIT versus metadata Apache-2.0 no Hub permanece registrada; o modelo não será distribuído. Ainda são necessários os arquivos de mídia autorizados para iniciar a validação funcional real.
