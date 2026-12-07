# Avaliação da inteligência de cortes

## Baseline atual

O algoritmo existente é `local_ai.suggest_highlights` (`context-ranker-v1`). Ele divide a transcrição em blocos com sobreposição, solicita propostas estruturadas ao modelo Ollama local, valida índices/durações/categorias e ordena por pontuação editorial fornecida pelo modelo. Sugestões temporalmente redundantes podem ser removidas; similaridade textual é sinalizada. Os resultados dependem do digest do modelo e não são uma baseline determinística entre modelos.

O script `scripts/evaluate_highlight_baseline.py` executa esse algoritmo em transcrições e anotações locais. O relatório registra algoritmo, modelo/digest, casos, Precision@K, Recall@K e IoU temporal. A correspondência é gulosa, uma sugestão para uma anotação, preservando a ordem do ranking. O limiar IoU padrão é 0,5; é uma convenção configurável de avaliação, não um limite editorial validado.

## Formato do conjunto

Arquivo JSON UTF-8, sem necessidade de incluir arquivos de mídia:

```json
{
  "schema_version": 1,
  "dataset_id": "nome-e-versao-do-conjunto",
  "cases": [
    {
      "id": "caso-001",
      "source_license": "origem, autorização e licença da mídia",
      "segments": [
        {"start": 0.0, "end": 1.2, "text": "fala transcrita"}
      ],
      "relevant_intervals": [
        {"start_seconds": 0.0, "end_seconds": 8.0, "category": "informativo", "rationale": "justificativa editorial"}
      ]
    }
  ]
}
```

Use apenas gravações autorizadas e anotações revisadas. Cada caso deve declarar os intervalos relevantes, inclusive uma lista vazia quando os avaliadores não identificarem um trecho que atenda aos critérios. Não distribua mídia protegida; o formato armazena texto, intervalos, procedência e licença.

Execute com um modelo já instalado no Ollama e selecionado por `AI_VIDEO_STUDIO_OLLAMA_MODEL`:

```powershell
python scripts/evaluate_highlight_baseline.py dataset.json --output baseline.json
```

O script não baixa modelos nem envia conteúdo para serviços externos. O acesso ao Ollama é local. O arquivo de entrada é limitado a 16 MiB e 1.000 casos.

## Estado e limitações

Na criação desta infraestrutura não havia conjunto humano anotado no repositório. Assim, nenhum valor de qualidade editorial ou comparação entre o algoritmo atual e um novo é publicado. Testes unitários verificam cálculos de IoU, precisão/recall e entrada inválida com fixtures artificiais; não medem utilidade de cortes.

Antes de ajustar pesos, criar avaliação multimodal ou promover um novo ranking, registrar digest do modelo, conjunto, critérios, versões e splits separados para ajuste/avaliação. Avaliar texto, áudio e vídeo por ablação no mesmo conjunto separado. Pontuação editorial não é probabilidade de viralidade nem confiança estatística.