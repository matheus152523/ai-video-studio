# Changelog

Mudanças relevantes do AI Video Studio.

## Ainda sem versão publicada — estado atual em desenvolvimento

### Segurança e distribuição
- Sidecar empacotado falha fechado sem token aleatório hexadecimal de 256 bits; modo direto de desenvolvimento sem token permanece compatível.
- Artefato MSI do CI recebe classificação `unsigned-internal`, manifesto SHA-256 e metadados do commit/workflow; atestação de proveniência é criada somente em push confiável para `main`.
- SBOM agora é acompanhado por auditorias de advisories npm, Python e Rust, sem conceder permissão de escrita em conteúdo ao workflow. A auditoria identificou pytest 8.x vulnerável a CVE-2025-71176; a faixa de desenvolvimento foi elevada para pytest 9.0.3 ou superior.


### Corrigido
- Decodificação da transcrição local agora valida cabeçalho e contagem exata de frames do WAV PCM16 mono 16 kHz extraído pelo FFmpeg e converte em blocos de 60 s diretamente para `float32` via `wave` + `numpy`, corrigindo o erro `TypeError` em `av.open(..., metadata_errors="ignore")` com `av==19.0.2`, rejeitando WAVs truncados e eliminando cópias temporárias desnecessárias de memória.
- O ranker determinístico e a restauração de backups ZIP passam a aceitar timestamps pontuais de palavras (`start == end`) emitidos pelo Faster Whisper, e backups de projetos passam a preservar `playback_speed`, `quality_preset`, `transition` e `transition_duration_seconds` com compatibilidade para arquivos antigos.
- Legendas ASS queimadas agora preservam integralmente segmentos com palavras de timestamp pontual (`start == end`) por fallback ao texto completo no modo `caption_word_highlight` (mantendo o karaokê em segmentos válidos), e usam `WrapStyle: 0` com `PlayResX`/`PlayResY` proporcionais à resolução de saída (`9:16`, `1:1`, `16:9`, `original`), evitando omissão ou corte horizontal de texto.
- A prévia inline de cortes exportados (`app.css`) limita a largura e altura do player e permite quebra da linha de ações, evitando estouro horizontal em vídeos verticais `9:16`.
- A chave de cache da análise acústica preserva a precisão dos parâmetros, evitando que resoluções próximas compartilhem resultado por arredondamento.
- A API local protege leituras e mutações com sessões de curta duração, falha fechada sem credenciais, limita o bypass de desenvolvimento a clientes loopback e mantém streaming HTTP Range autenticado.
- Respostas 401 da API preservam os cabeçalhos CORS do WebView2, permitindo que a shell detecte sessões revogadas e faça novo bootstrap; preflights de origens rejeitadas continuam bloqueados.
- A exportação em lote informa falhas ao atualizar a lista; cancelamento de transcrição não ressuscita tarefas enfileiradas, e backups verificam integridade de exports sem rejeitar backups antigos.
- A CSP do Tauri permite o hostname local usado pelas sessões `Secure` nas requisições da API e na reprodução de mídia do WebView.

### Adicionado
- Contrato ASR v1 local para preservar os sinais e timestamps disponíveis do Faster Whisper 1.2.1, parâmetros efetivos de decodificação e proveniência do modelo. Metadados ficam em coluna JSON opcional com migração aditiva; edição manual não herda sinais do texto original. Sem alteração no ranking ou em seus caches. Veja `docs/ai/asr-metadata.md`.
- Infraestrutura local e versionada para avaliação editorial de cortes: schema v1, protocolo PT/EN, validador, anotação/exportação JSON/CSV e métricas com fixtures artificiais. Não invoca ranker nem modelos e não publica resultados editoriais; veja docs/ai/clip-evaluation-protocol.md.
- Workflow Windows de E2E com WebdriverIO e WebView2 real, dependências isoladas, lockfile dedicado e auditoria própria, cobrindo sessão da API, importação/reprodução audiovisual sintética, timeline, exportação e sincronização de legendas, downloads autenticados e persistência após reabertura. Veja `docs/testing/tauri-webview2-e2e.md`.
- Extração e persistência local dos offsets temporais de áudio/vídeo/transcrição, com PTS/time base e origem do player medidos na importação. As respostas de mídia, transcrição e análise expõem o domínio dos timestamps; análises locais são normalizadas para o primeiro sample/frame e o ranking textual continua independente.
- Conversão temporal das sugestões `context-ranker-v1` para segundos do player quando o offset da transcrição foi medido. Geração de metadados de trecho converte o intervalo do player de volta ao relógio local da transcrição; offsets desconhecidos não são assumidos como zero.
- Contratos HTTP de alinhamento e evidências por modalidade em `docs/api/media-timeline.md`; metadados de timeline são preservados em backups novos, com migração e restauração compatíveis com projetos antigos.
- Métricas acústicas locais de RMS e pico por janelas temporais configuráveis (0,25–5 s), com variação relativa, timestamps de apresentação, limite de log/cache e invalidação por versão. Os resultados ficam disponíveis na resposta da análise de áudio; não representam classificação de fala ou relevância editorial.
- Infraestrutura inicial do AI Clip Intelligence 2.0: conversões explícitas entre relógios de streams e tempo da mídia, além de um harness local para avaliar o ranking existente com anotações autorizadas; nenhum ranking foi substituído e ainda não há métricas editoriais publicadas.
- Análise visual local experimental de mudanças de cena com FFmpeg `scdet`, sensibilidade e espaçamento configuráveis, timestamps normalizados, intensidade, cache limitado, progresso e cancelamento; resultados podem ser abertos no player e comparados com evidências acústicas e de transcrição. Testes sintéticos cobrem PTS inválidos, formatos de stream e fronteiras anotadas; não validam precisão em gravações. Veja `docs/ai/visual-scene-analysis.md`.
- Transição opcional de dissolvência entre intervalos da montagem, com sobreposição sincronizada de vídeo, áudio e legendas; corte seco permanece o padrão.
- Controle de velocidade de reprodução de 0,5× a 2× em cortes e montagens, com sincronização de vídeo, áudio e legendas queimadas, timestamps SRT/VTT recalculados, prévia no player e duração final salva em cada export.
- Perfis locais H.264 para priorizar arquivo menor (CRF 27), equilíbrio (CRF 20) ou qualidade alta (CRF 17); o perfil fica salvo no registro do export.
- Comandos em linguagem natural via Ollama local para propor alterações permitidas de legenda e enquadramento; prévia, validação estrita das ações e confirmação antes de aplicar.
- Modelos pessoais de legenda no armazenamento local do aplicativo; salvam tamanho, posição, cores e preferência por destaque palavra a palavra, com validação e gestão de duplicatas.
- Divisão de intervalos no playhead da prévia, com inclusão das partes independentes à fila da montagem e validação de duração mínima.
- Remoção de fala pela transcrição: divide o intervalo local do corte ou os itens correspondentes da montagem nos limites temporais da frase, sem alterar o arquivo fonte.
- Histórico local de edições da transcrição com desfazer/refazer e preservação em backup e restauração de projetos.
- Análise local da primeira faixa de áudio com FFmpeg, preservando canais e timestamps; RMS/pico globais e silêncios revisáveis junto à transcrição. Inclui cancelamento de subprocesso, limites de log/resultados/cache, invalidação por versão e restauração de resultados ao reabrir projetos.
- Geração local revisável de três títulos, descrição, hashtags, palavras-chave, classificação e conceito de thumbnail por intervalo da transcrição, com cache por texto, modelo, intervalo e estilo.
- Limite local configurável para tarefas simultâneas de transcrição, busca semântica e análise contextual (padrão 1, faixa 1–8), com valor ativo no diagnóstico do sistema.
- Favoritos e tags locais por projeto, com migração SQLite compatível e preservação em backup/restauração.
- Prévia do enquadramento antes do render e reordenação de intervalos na fila de montagens.
- Queima opcional de legendas da transcrição local em cortes MP4 e montagens, com tamanho, posição e cores ajustáveis, destaque palavra por palavra usando timestamps existentes e limpeza do arquivo ASS temporário após a exportação.
- Reenquadramento manual de cortes e montagens: Ajustar ou Preencher com ponto focal salvo no rascunho e incluído nos backups. Sem rastreamento automático.
- Edição textual local da transcrição com invalidação dos timestamps por palavra afetados e da análise contextual em cache.
- Arquivamento reversível de projetos na biblioteca, com restauração e preservação do estado em backups ZIP.
- Coleções locais com associação de vários projetos, filtro da biblioteca, edição de nomes e preservação das associações em backup/restauração.
- Faixa de áudio local adicional em cortes e montagens, com início na mídia, posição/duração na timeline, fades de entrada/saída e volumes ajustáveis, mixada ao áudio da fonte.
- Análise local sinaliza sugestões com texto altamente semelhante em momentos distintos para revisão, sem descartar cortes automaticamente.
- Busca semântica local opcional com embeddings Ollama em tarefa cancelável, cache por texto/digest e navegação ao timestamp correspondente.
- Backup e restauração local de projetos por ZIP, incluindo mídia original, exports, transcrições e rascunhos, com validação de checksums, entradas e caminhos.
- Biblioteca local de projetos, importação de arquivos, prévia e exportação de cortes MP4.
- Transcrição opcional com faster-whisper instalado localmente, revisão de segmentos e exportação de SRT/VTT.
- Pesquisa literal em transcrições já processadas, com navegação do resultado ao trecho correspondente no editor, e sugestões experimentais explicadas por regras de texto.
- Diagnóstico informativo de CPU, memória, disco e GPUs NVIDIA detectadas.
- Rascunhos locais de intervalos de corte com salvamento automático.
- Formatos de saída original, vertical 9:16, horizontal 16:9 e quadrado 1:1.
- Builds CI dos instaladores Debian, MSI e DMG, com verificação de pacote.
- Análise contextual opcional de transcrições com Ollama local, tarefas canceláveis e cache reutilizável sem o modelo ativo.
- Exportação SRT/VTT alinhada ao intervalo e ao tempo de cada corte.
- Seleção de trechos de transcrição/sugestões para a fila e montagem de até 30 intervalos de um mesmo vídeo em MP4, preservando a ordem e rebaseando as legendas.
- Pré-visualização inline de MP4 exportados e exclusão local com preservação da mídia original.

### Limitações conhecidas
- Formatos diferentes do original usam ajuste central proporcional com barras pretas; não há rastreamento de rosto nem reposicionamento inteligente.
- A triagem por regras é experimental; o ranking contextual opcional analisa texto com um modelo local. Nenhum deles analisa áudio ou imagem nem prevê viralidade.
- A pesquisa é literal, não semântica.
- O editor oferece cortes diretos e montagem em sequência com dissolvência; ainda não há timeline multipista, keyframes, plugins ou automações visuais.
- Não há importação por URL, OAuth de Twitch/Kick/YouTube nem captura de lives.
- Não existe release público ou instalador assinado. Builds de CI são artefatos temporários de revisão; o app instalado não passou por teste GUI em máquinas reais.
- FFmpeg/ffprobe e pesos do modelo são instalados separadamente.
