# AI Clip Intelligence 2.0 — plano técnico

**Estado:** plano técnico aprovado; avaliação editorial (PR #33) integrada e persistência ASR em revisão independente. Nenhuma alteração no ranker de produção foi feita.
**Base auditada nesta etapa:** `main` em `84ea51134a5678fdaf7e67bdeb4db7bb342704ee`.
**Escopo:** planejamento e documentação. A implementação fica condicionada à revisão deste plano e à conclusão das cinco correções de mídia real preparadas pelo Antigravity.

## 1. Resumo executivo

O AI Clip Intelligence 2.0 deve evoluir de uma triagem textual heurística para uma seleção editorial explicável que combine evidências somente quando sua origem e linha do tempo estiverem verificadas. A meta não é prever viralidade nem atribuir “objetividade” a categorias subjetivas. A ferramenta deve sugerir, explicar incertezas e deixar a decisão de corte com a pessoa editora.

O ranker determinístico atual continua sendo baseline e caminho local sem Ollama. `context-ranker-v1` deve permanecer disponível como comparação/alternativa até que avaliações com referências humanas demonstrem, em dados separados, quando cada estratégia ajuda. Nenhuma alteração de pesos, fusão multimodal ou nova dependência é aprovada por este documento.

A observação inicial de mídia real — cinco sugestões, quatro consideradas coerentes e uma com score 87 associada a alucinações multilíngues — é útil para definir um caso de teste. **N=5 não estima qualidade geral nem demonstra que o score causou o erro.** O score atual é uma estimativa heurística, não confiança estatística ou probabilidade de acerto.

## 2. Arquitetura auditada na main

### Fluxo existente

`services/api/app/clip_intelligence_deterministic/pipeline.py` normaliza segmentos, gera janelas candidatas limitadas, refina limites narrativos, aplica restrições de duração, pontua, deduplica e retorna diagnósticos/cancelamento. A implementação usa biblioteca padrão Python e funciona localmente em CPU, sem Ollama, GPU, rede ou dependência adicional.

`candidates.py`, `boundaries.py`, `duration.py` e `deduplicator.py` separam geração, contexto/fronteiras, duração e seleção. `contracts.py` define limites, categorias, versão do motor, alinhamento temporal e uma entrada opcional `avg_logprob`. O contrato multimodal recusa fusão quando os offsets não estão verificados. A linha canônica audiovisual documentada é `player_presentation_seconds`; timestamps de áudio, vídeo e transcrição continuam com domínios próprios e devem ser convertidos pelo contrato de `app.media_timeline`.

### Limitação central do score atual

`ranker.py` combina densidade lexical (0,24), completude narrativa (0,24), clareza do discurso (0,14), qualidade de fronteira (0,18), sinais lexicais de engajamento (0,12) e ajuste de duração (0,08), normalizados para somar 1. A classificação de categoria também usa padrões textuais. Diversidade de vocabulário, pontuação, palavras de categoria e frases bem delimitadas podem, portanto, pontuar alto mesmo quando o texto ASR não corresponde ao áudio.

O ranker aceita `avg_logprob` opcional em `NormalizedSegment`, mas o caminho atual de `transcription.py` persiste em cada segmento somente início, fim, texto e palavras. Os campos por segmento `avg_logprob`, `no_speech_prob` e `compression_ratio` do Faster Whisper não são guardados nem expostos por `TranscriptSegment`. `language` e `language_probability` existem no nível de transcrição, mas não resolvem erros locais em uma janela. Consequentemente, a clareza baseada em confiança ASR não está disponível nas transcrições persistidas atuais; a fórmula cai para sinais de texto (incluindo penalização de preenchimentos).

As métricas acústicas por janela RMS/pico e os eventos visuais de mudança de cena existem separadamente. Já há contrato de alinhamento e harness de avaliação, mas não há fusão de pontuações nem conjunto editorial humano anotado no repositório. As fixtures sintéticas são testes técnicos, não validação da qualidade das sugestões.

## 3. Detecção e comunicação de transcrição incerta

### Evidências que podem ser avaliadas

1. **Metadados do decodificador, se a versão instalada os fornecer:** por segmento, `avg_logprob`, `no_speech_prob`, `compression_ratio` e temperatura; globalmente, idioma detectado e `language_probability`. A implementação deverá validar presença, finitude, faixa e semântica contra a versão fixada do faster-whisper.
2. **Consistência temporal:** segmentos/words fora da duração da mídia, grandes lacunas, fala textual durante silêncio medido, fala sem texto e repetição anormal da mesma frase. Esses sinais apontam para revisão; não provam alucinação.
3. **Consistência linguística:** diferença entre idioma declarado para a gravação, idioma do modelo e saída detectada por janelas, ou mudanças abruptas sem alternância audível correspondente. Código-switching verdadeiro é comum e não deve ser descartado como erro.
4. **Revisão humana local:** reprodução do áudio junto ao trecho de texto e indicação explícita de “transcrição incerta/editar”. A correção da transcrição deve invalidar derivados/cache pelo fingerprint/versionamento já usado.

### Política sugerida

- Preservar texto original, metadados de origem e edições humanas em campos distintos. Não sobrescrever a transcrição original com uma “correção” automática.
- Calcular estado de confiabilidade por janela (por exemplo, confiável / revisar / evidência insuficiente) a partir de múltiplos sinais calibrados. Antes de calibração, exibir indicadores individuais e evitar um número que pareça probabilidade.
- Se a confiabilidade for baixa, reduzir a influência semântica textual e indicar a razão; manter sugestões possíveis por evidência temporal/acústica independente quando sincronizada. Não transformar automaticamente incerteza em score zero.
- Não usar `language_probability`, `avg_logprob`, VAD ou energia isoladamente como detector definitivo. Log-probabilidade não é probabilidade calibrada de transcrição correta.
- Tornar thresholds configuráveis/versionados apenas depois de avaliação em fala limpa, ruído, silêncio, sotaques, idiomas e code-switching. Medir cobertura e risco de erro entre as janelas que o sistema decide aceitar.

O faster-whisper expõe metadados úteis no objeto de segmento, incluindo média de log-probabilidade, razão de compressão e probabilidade de não fala ([implementação upstream](https://github.com/SYSTRAN/faster-whisper/blob/master/faster_whisper/transcribe.py)). Pesquisas também documentam frases fabricadas em segmentos sem fala e a necessidade de avaliar essas falhas contra o áudio, não apenas contra fluência textual ([Koenecke et al., FAccT 2024](https://doi.org/10.1145/3630106.3658996); [estudo sobre áudio não falado](https://arxiv.org/abs/2501.11378)). Essas fontes motivam testes e indicadores; não validam um threshold universal.

## 4. Contrato de evidências multimodais

Antes de mexer no ranking, definir um contrato versionado de evidência, sem quebrar o schema existente. Cada evidência deve identificar:

- modalidade e tipo (texto ASR, RMS/peak, silêncio/VAD, mudança de cena etc.);
- intervalo `[start, end)` no seu domínio original e domínio canônico;
- origem/índice do stream, offset medido, método e estado (medido/desconhecido);
- algoritmo/versão, parâmetros, e origem (automático ou anotação/revisão humana);
- valor bruto, interpretação limitada e status de validade;
- ligação ao media/transcript fingerprint e versões que governam invalidação de cache.

A função de alinhamento deve converter primeiro para `player_presentation_seconds`; eventos com offset desconhecido, stream diferente ou método não validado não entram em agregação temporal. Não usar FPS nominal para converter VFR; não inferir zero para offset desconhecido. Evidência visual e acústica pode apoiar um corte somente após confirmar a fonte/stream e o alinhamento pelo contrato existente.

Proposta de progressão:

1. manter evidências visíveis e pontuadas por modalidade em separado;
2. validar faixa temporal e cobertura de cada janela, incluindo dados ausentes;
3. combinar somente features alinhadas e versionadas, com diagnóstico que mostre contribuição/ausência por modalidade;
4. comparar por ablação no mesmo conjunto (texto; texto + confiança ASR; + áudio; + vídeo);
5. permitir opção “somente texto” para previsibilidade, compatibilidade e diagnóstico.

Uma mudança de cena é indício de edição/estrutura visual, não de interesse. RMS alto é intensidade, não fala, emoção ou qualidade. Movimentação de câmera não equivale a relevância. Evitar inferência de emoção/engraçado a partir de rosto ou atributos pessoais.

## 5. “Engraçado”, “interessante” e “relevante”

Esses rótulos precisam de definições operacionais e contexto fornecido pelo editor. A categoria `funny` atual é uma correspondência lexical; por exemplo, citar a palavra “piada” não prova que o trecho seja engraçado.

- **Engraçado:** identificar possível estrutura setup → pausa/expectativa → payoff, reação verbal, risada audível ou quebra de expectativa. Cada sinal é evidência auxiliar; risada pode estar fora de quadro ou ser adicionada, e humor pode não conter risada. Revisão humana decide.
- **Interessante:** tratar como preferência editorial contextual. Sinais candidatos: pergunta seguida de resposta/revelação, mudança de tópico, demonstração, contraste ou conclusão concreta. “Interessante” não pode ser inferido universalmente por exclamações ou palavras raras.
- **Relevante:** exigir tópico, audiência, objetivo ou instrução opcional especificada pela pessoa usuária. Sem esse contexto, oferecer “momento estruturado” ou “possível destaque”, não alegar relevância objetiva.
- **Informativo/surpreendente/story/gameplay:** manter definições separadas; avaliar por rótulo, não colapsar todos em um score de engajamento.

O resultado deve incluir justificativas específicas e rastreáveis (“pausa + resposta após pergunta”, “RMS cresce nesta janela”, “mudança de cena em X s”), distinguir observação de interpretação e nunca afirmar uma emoção ou intenção como fato.

## 6. Delimitação dos cortes e contexto

Priorizar coerência antes de maximizar score:

- preservar pergunta/setup e payoff/resposta no mesmo candidato quando dependentes;
- manter turnos completos e recuar de aberturas anafóricas (“isso”, “então”, “por isso”) quando a resolução está na janela anterior;
- estender além da frase candidata quando necessário para contexto ou conclusão, respeitando duração configurada e duração física da mídia;
- alinhar preferencialmente a palavras/frases/pausas, sem cortar fonemas; tratar pausas curtas como parte do ritmo, não as remover por padrão;
- expor margem de contexto e flags de fronteira como razões editáveis; não produzir janelas que ultrapassem fim da mídia nem confundir tempo da transcrição com o tempo do player;
- deduplicar ideias sem apagar automaticamente momentos distintos só porque o texto se repete.

Avaliação de corte deve medir início/fim separadamente (erro de fronteira em segundos, truncamento de fala e preservação do payoff), além do IoU global. O editor permanece autoridade final.

## 7. Avaliação editorial reproduzível

### Protocolo de anotação

Criar conjunto local de mídia autorizada, versionado por IDs estáveis e acompanhado de fonte/licença/consentimento, sem incluir mídia protegida no Git. Para cada fonte, obter avaliações independentes de pelo menos dois anotadores (preferencialmente três quando houver discordância), com categorias, intervalo relevante, justificativa curta, contexto necessário e confiança do avaliador. Permitir “nenhum destaque”, “incerto” e desacordo. Definir diretrizes e adjudicação antes de pontuar.

Separar treino/ajuste e teste por vídeo/canal/fonte, não por segmentos do mesmo vídeo. Congelar um holdout antes de ajustar pesos. Registrar quem anotou com identificador não pessoal, versão das diretrizes, concordância entre anotadores e decisões de adjudicação.

### Métricas mínimas

- Precisão@K e Recall@K atuais, acompanhados de MAP ou nDCG@K para qualidade da ordem.
- Correspondência temporal 1:1 por IoU em mais de um threshold predefinido, mais erro absoluto de início/fim e duração.
- Falsos positivos e falsos negativos por fonte e categoria, com contagens e intervalos de incerteza; não apenas uma média agregada.
- Concordância humana: Krippendorff `alpha` para múltiplos avaliadores/discordância, ou Cohen/Fleiss kappa conforme desenho efetivamente usado.
- Para confiabilidade ASR, precisão-revocação do sinal de revisão e risco seletivo versus cobertura; avaliar por idioma/ruído e não esconder subgrupos pequenos.
- Ablações: baseline `context-ranker-v1`, ranker determinístico sem evidências extras, cada modalidade isolada e combinações alinhadas.
- Relatório por versão de código, algoritmo, modelo e digest, configuração, versão/digest do conjunto, licenças, ambiente, regra de matching, thresholds e sementes quando aplicável.

O harness existente em `docs/ai/clip-intelligence-evaluation.md` e `app.clip_evaluation` pode ser estendido sem chamar fixtures sintéticas de validação editorial. IoU 0,5 é configuração inicial do harness, não verdade universal. Exigir resultado por vídeo e análise de erros antes de alterar pesos. Um resultado agregado melhor não deve esconder piora importante em idioma/categoria ou excesso de cortes falsos.

## 8. Alternativas locais e perfis para CPU modesta

### Estratégia de custo crescente

1. **Sem novo modelo:** metadados ASR existentes/retidos, segmentação, timestamps, RMS/pico, silêncio, pausas, regras narrativas e scdet. Quase toda lógica continua CPU e determinística.
2. **VAD opcional local:** avaliar Silero VAD (modelo local/ONNX) apenas se silêncio/voz melhorarem detecção em validação humana; requer distribuir/instalar peso e registrar licença/versão. Não baixar automaticamente nem torná-lo obrigatório. Como alternativa sem modelo, manter FFmpeg e heurísticas RMS/silence com suas limitações.
3. **Evidência visual de baixo custo:** primeiro aproveitar FFmpeg `scdet` já integrado. Se houver caso de uso provado, comparar detector de conteúdo/hash de PySceneDetect, projeto BSD-3-Clause, antes de adicionar dependência ([licença/download](https://www.scenedetect.com/download/), [detectores](https://www.scenedetect.com/docs/latest/api/detectors.html)). Não iniciar inferência de objetos/emoção.
4. **Classificação acústica ou embeddings:** somente depois de baseline e medição de custo/licença; manter modelos opcionais e locais, sem download forçado, API paga ou exigência de Ollama. Requer peso, runtime, licença, footprint, privacidade e plano de cache explicitamente revisados.

### Perfis propostos (política, sem benchmark reivindicado)

- **Leve (padrão):** transcrição já disponível + heurísticas textuais + alinhamento/limites; não executa análise visual nem novo modelo automaticamente.
- **Equilibrado:** reutiliza cache RMS/pico e scdet quando disponíveis; processamento por janelas, serializado na fila local; não mantém modelos adicionais residentes.
- **Qualidade local opcional:** análises/modos adicionais opt-in e sob demanda; limites de concorrência e memória, cancelamento cooperativo e liberação/TTL. Sem inferência GPU obrigatória.

Limites numéricos de RAM/CPU e tempos só devem ser definidos depois de profiling reproduzível em máquina modesta e mídia licenciada. Hardware de referência indicado no projeto (Ryzen 7 5800X, GTX 1660 6 GB, 16 GB RAM/Windows 11) não substitui testes em computadores menores. Registrar duração/resolução/FPS/codec, hardware/OS, versões, cache frio/quente, tempo, pico de RSS e eventos; não extrapolar sintético para gravação real.

## 9. Ordem de trabalho e dependências

| Ordem | Trabalho | Depende de | Critério para avançar |
|---|---|---|---|
| 0 | Incorporar e revisar as cinco correções do Antigravity em PR próprio | PR e CI do Antigravity | Sem sobreposição de arquivos/conflitos; regressões de mídia real aprovadas |
| 1 | Congelar protocolo editorial, schema de dataset e baseline versionado | 0; mídia autorizada/anotadores | Holdout por fonte, diretrizes e métricas reproduzíveis definidos |
| 2 | Auditar saída/versão do faster-whisper e desenhar metadados de confiabilidade | 0; 1 | Campos existentes verificados na versão lockada; migração compatível e privacidade local |
| 3 | Implementar captura/propagação dos metadados ASR e testes, sem alterar score | 2 | Projetos antigos leem sem dados; cache invalidado por versão; revisão humana disponível |
| 4 | Medir baseline e calibrar estado de incerteza por janela | 1, 3 | Métricas por condições/idioma e custo de falsos alertas aceitos pelo coordenador |
| 5 | Fazer ablação com alinhamento de áudio (RMS/pico/silêncio) | 0, 1, 4; offsets verificados | Evidência alinhada em fixtures e conjunto autorizado; sem regressão no baseline |
| 6 | Avaliar evidência visual scdet separada e depois combinada | 5; tempo visual verificado | Ganho reproduzível sobre holdout e orçamento CPU/memória aprovado |
| 7 | Revisar geração/duração/contexto e reordenar candidatos | 4–6 | Melhoria nas métricas editoriais sem truncamento e sem ultrapassar mídia |
| 8 | Integrar explicabilidade/controles editoriais na UI | contrato estável e revisão da Issue #6 | Mensagens, acessibilidade, compatibilidade e estados de erro revisados |

A qualquer etapa, se a modalidade não melhorar resultado ou custo/latência não for aceitável, conservar o baseline determinístico e deixar a modalidade desativada.

## 10. Riscos, decisões pendentes e critérios de aceite

- **Um falso score alto:** tratar como caso a reproduzir com áudio/transcrição revisados; não presumir alucinação até comparação independente com sinal.
- **Confiança do ASR mal calibrada:** metadados do decoder são sinais correlacionados, não certeza; usar revisão e métricas seletivas.
- **Idiomas/code-switching:** evitar thresholds globais ou penalizar automaticamente fala multilíngue.
- **Direitos e privacidade:** mídia e transcrições permanecem locais; dataset usa somente material autorizado e distribui apenas metadados compatíveis com licenças.
- **Desalinhamento:** offsets desconhecidos impedem fusão; VFR e múltiplas faixas precisam de cobertura própria antes de ativar evidência.
- **Desempenho/memória:** análises opcionais, janeladas, cache limitado e canceláveis. Sem benchmarks pesados nesta fase de planejamento.
- **Compatibilidade:** novos campos são opcionais e versionados; projetos existentes e `context-ranker-v1` seguem legíveis/executáveis.
- **Subjetividade editorial:** avaliações requerem definições, múltiplos anotadores e documentação de discordância.

**Para aprovar início da implementação:** revisão deste plano; cinco correções do Antigravity integradas e verificadas; disponibilidade/consentimento de exemplos anotados; contrato de confiabilidade aprovado; benchmark textual baseline executável; aceite de perfis e limites por qualidade/CPU. Até lá, não alterar score nem promover a fusão multimodal.

## Referências técnicas consultadas

- [Faster-whisper — estrutura dos segmentos e parâmetros de transcrição](https://github.com/SYSTRAN/faster-whisper/blob/master/faster_whisper/transcribe.py).
- [Koenecke et al., “Careless Whisper: Speech-to-Text Hallucination Harms”, FAccT 2024](https://doi.org/10.1145/3630106.3658996).
- [Investigação de alucinações do Whisper induzidas por áudio não falado](https://arxiv.org/abs/2501.11378).
- [PySceneDetect — licença e distribuição](https://www.scenedetect.com/download/) e [API de detectores](https://www.scenedetect.com/docs/latest/api/detectors.html).

## Implementação de metadados ASR — PR independente

O Faster Whisper efetivamente travado em `services/api/uv.lock` é `1.2.1`. A
infraestrutura de captura/persistência está sendo implementada em
[`docs/ai/asr-metadata.md`](asr-metadata.md), sem alteração dos pesos, da pontuação
ou do caminho de ranking. O contrato guarda os valores originais disponíveis e sua
associação ao texto de origem; não os trata como probabilidades calibradas. A
migração SQLite é aditiva, a coluna é opcional para projetos antigos e a metadata
fica separada de `segments_json` para preservar os fingerprints atuais.

Esta entrega prepara experimentos de confiabilidade; não implementa thresholds,
penalidades, calibração, fusão multimodal ou validação editorial em mídia real.

## Arquivos auditados

`AGENTS.md`; `README.md`; `ROADMAP.md`; `docs/PROJECT_STATUS.md`; `docs/ai/clip-intelligence-evaluation.md`; `docs/ai/highlights.md`; `docs/ai/media-timeline.md`; `docs/ai/audio-window-metrics.md`; `services/api/app/clip_intelligence_deterministic/{pipeline,candidates,boundaries,contracts,ranker}.py`; `services/api/app/clip_evaluation.py`; `services/api/app/transcription.py`; `services/api/app/schemas.py`.
