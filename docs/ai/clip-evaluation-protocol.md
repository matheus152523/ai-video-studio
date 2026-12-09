# AI Clip Intelligence 2.0 — Evaluation protocol / Protocolo de avaliação

Protocol and dataset schema version: **1**. The dataset contract is
[clip-evaluation-dataset.schema.json](clip-evaluation-dataset.schema.json).
This tooling evaluates stored candidates only: it does not invoke a ranker, Ollama,
transcription, media decoder, or network service.

## Português

### Objetivo e unidade de anotação

Avalie se cada sugestão é um trecho útil, compreensível e editorialmente justificável
para a finalidade declarada do conjunto. A unidade primária é o par caso/candidato.
Anotadores devem julgar o trecho apresentado no player local autorizado; não copiar
fala, nomes, caminhos de arquivos ou dados pessoais para o dataset.

Escala ordinal: **0** não útil; **1** fraco; **2** bom; **3** forte. Considere
contexto suficiente, começo/fim naturais, relevância para o objetivo e se o corte
começa ou termina no meio de uma ideia. Registre justificativas curtas sem citações
privadas. Humor é subjetivo: use a intenção editorial declarada e não infira reação
humana.

Anote candidatos independentemente antes de discutir divergências. O utilitário
registra notas e justificativas por candidato e permite propor intervalos de
referência manualmente. Referências adjudicadas são intervalos de tempo que atendem
aos critérios; uma lista vazia é
válida quando nenhum trecho se qualifica. Use segundos do player
(player_presentation_seconds), intervalo semiaberto [início, fim) e duração física da
fonte. IDs de anotador devem ser pseudônimos. Guarde qualquer mapa privado entre IDs
e mídia fora do repositório. Cada annotator_id deve aparecer só uma vez por caso;
use outro ID para uma revisão separada. O validador compara sem diferenciar
maiúsculas/minúsculas e remove espaços externos.

### Partições e prevenção de vazamento

Particione por source_group_id, não por candidato ou recorte. Todas as cópias,
edições ou segmentos derivados da mesma gravação devem compartilhar grupo e partição.
Use train, validation e test para experimentos; exploratory não participa de
comparações confirmatórias. Não ajuste parâmetros no conjunto test. O validador
rejeita um grupo declarado em mais de uma partição.

### Métricas

- Precision@K divide correspondências únicas por K; Recall@K divide pelas referências.
- IoU temporal mede sobreposição. Correspondência gulosa, em ordem do ranking,
  associa cada candidato a no máximo uma referência e cada referência uma vez.
- Cada system_id é avaliado em uma fila independente, usando as mesmas referências
  adjudicadas; rankings de sistemas diferentes não compartilham posições nem matching.
- Preencha `evaluated_system_ids` por caso com todos os sistemas que realmente
  executaram, inclusive quando retornaram zero candidatos. O relatório registra
  esse resultado com `candidate_count: 0` e métricas de precisão iguais a zero.
  Se o campo estiver ausente em um dataset antigo, sistemas sem candidatos ficam
  listados como `unreported_system_ids`/`unreported` no CSV; não é possível inferir
  se não foram executados ou se não produziram resultados.
- nDCG@K usa ganho 2^grade - 1 e desconto logarítmico; requer grau humano adjudicado
  em relevance_grade para todos os candidatos do sistema no caso. Se faltar qualquer
  grau, ou se o ganho ideal for zero, nDCG@K é null. Notas individuais não são
  agregadas automaticamente.
- Erros absolutos de início, fim e duração são médias em segundos das correspondências.
- Concordância é alfa de Krippendorff nominal (grau exato 0–3) e concordância bruta,
  por candidato avaliado por ao menos duas pessoas. Não mede concordância temporal.
  O alfa pondera cada unidade pela quantidade de anotações, conforme a matriz de
  coincidência; unidades com números distintos de avaliadores não recebem peso
  quadrático no desacordo observado.

Métricas descrevem o dataset e parâmetros escolhidos, não provam qualidade universal
ou probabilidade de viralidade. Reporte valores ausentes como null.

### Uso local

Na raiz do repositório, com Python 3.11+:

    python scripts/validate_clip_evaluation_dataset.py services/api/tests/fixtures/clip_evaluation/synthetic-v1.json
    python scripts/annotate_clip_dataset.py annotate dataset.json --annotator-id reviewer-01 --language pt --output annotated.json
    python scripts/annotate_clip_dataset.py export annotated.json --format csv --output ratings.csv
    python scripts/evaluate_clip_dataset.py annotated.json --output report.json --csv metrics.csv --k 1 3 5 --iou-threshold 0.5

O comando de anotação pede uma nota por candidato. O arquivo inclui IDs e intervalos
de candidatos, mas não contém prévia de mídia: consulte a fonte autorizada no player
local antes de avaliar. Proteja datasets e relatórios conforme a licença e as regras
de privacidade da fonte.

## English

### Goal and annotation unit

Rate whether each proposal is useful, understandable, and editorially justified for
the dataset's stated purpose. The primary unit is a case/candidate pair. Review
authorized media in the local player; never copy speech, names, file paths, or
personal data into the dataset.

Ordinal scale: **0** not useful; **1** weak; **2** good; **3** strong. Consider
sufficient context, natural boundaries, relevance to the declared goal, and whether
the cut interrupts an idea. Keep rationales brief and free of private quotations.
Humor is subjective: follow the declared editorial intent and do not claim to infer
human reactions.

Annotators rate independently before discussing disagreements. Adjudicated
references are intervals meeting the criteria; an empty list is valid when none
qualify. Use player seconds (player_presentation_seconds), half-open intervals
[start, end), and physical source duration. Use pseudonymous annotator IDs. Keep any
private ID-to-media mapping outside the repository.

### Splits and leakage prevention

Split by source_group_id, never by candidate or clip. Copies, edits, or segments
derived from one recording share a group and partition. Use train, validation, and
test; exploratory is excluded from confirmatory comparisons. Do not tune on test.
Each annotator_id may appear once per case; validation trims surrounding spaces
and compares IDs case-insensitively.
The validator rejects a group assigned to multiple partitions.

### Metrics

Precision@K divides unique matches by K; Recall@K divides by references. Temporal
IoU measures overlap. Ranked greedy matching assigns each candidate and reference
at most once, independently for each system_id while sharing the case references.
Set `evaluated_system_ids` on each case to every system that actually ran, including
systems that returned no candidates. Their report entries have `candidate_count: 0`
and zero precision. In legacy datasets without this field, systems without candidate
records are listed as `unreported_system_ids` in JSON and `unreported` in CSV; the
report cannot infer whether those systems did not run or returned no results.
nDCG@K uses gain 2^grade - 1 and logarithmic discount; every candidate from that
system in the case must have an adjudicated human relevance_grade. If any grade is
missing, or ideal gain is zero, nDCG@K is null. Individual ratings are not aggregated
automatically. Boundary metrics are mean absolute start, end, and duration
errors in seconds over matched pairs. Agreement reports nominal exact-grade
Krippendorff alpha and raw agreement for candidates rated by at least two people;
it does not measure interval-boundary agreement. Alpha weights each unit by its
annotation count using the coincidence matrix, so units with different annotator
counts do not receive quadratic weight in observed disagreement.

Metrics describe this dataset and its chosen parameters; they are not universal
quality claims or virality probabilities. Missing values are null.

### Local use

Run the PowerShell commands above from the repository root with Python 3.11+.
Annotation prompts for a grade per candidate. It does not display media; review the
authorized source in the local player. Store datasets and reports locally according
to source licensing and privacy rules.

## Reproducibility and limits

Every generated report records tool/Python versions, schema and protocol versions,
system metadata, code/model digests where supplied, parameters, timebase, and the
SHA-256 of the exact input bytes. The generation timestamp is informational; metrics
are deterministic for identical dataset bytes and parameters.

The committed fixture is artificial and exists only to test validation and metric
code. No human editorial benchmark, model comparison, or real-media accuracy result
is included. Do not describe synthetic tests as editorial validation.
