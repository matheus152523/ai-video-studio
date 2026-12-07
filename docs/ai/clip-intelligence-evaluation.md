# AvaliaÃ§Ã£o da inteligÃªncia de cortes

## Baseline atual

O algoritmo existente Ã© `local_ai.suggest_highlights` (`context-ranker-v1`). Ele divide a transcriÃ§Ã£o em blocos com sobreposiÃ§Ã£o, solicita propostas estruturadas ao modelo Ollama local, valida os Ã­ndices/duraÃ§Ãµes/categorias e ordena por pontuaÃ§Ã£o editorial fornecida pelo modelo. SugestÃµes temporalmente redundantes podem ser removidas; similaridade textual Ã© sinalizada. Portanto, os resultados dependem do digest do modelo e nÃ£o constituem uma baseline determinÃ­stica entre modelos.

O script `scripts/evaluate_highlight_baseline.py` executa esse algoritmo em transcriÃ§Ãµes e anotaÃ§Ãµes locais. O relatÃ³rio registra algoritmo, modelo/digest, casos, Precision@K, Recall@K e IoU temporal. A correspondÃªncia Ã© gulosa, uma sugestÃ£o para uma anotaÃ§Ã£o, preservando a ordem do ranking. O limiar IoU padrÃ£o Ã© 0,5; isso Ã© uma convenÃ§Ã£o de avaliaÃ§Ã£o configurÃ¡vel, nÃ£o um limite editorial validado.

## Formato do conjunto

Arquivo JSON UTF-8, sem necessidade de incluir arquivos de mÃ­dia:

```json
{
  "schema_version": 1,
  "dataset_id": "nome-e-versao-do-conjunto",
  "cases": [
    {
      "id": "caso-001",
      "source_license": "origem, autorizaÃ§Ã£o e licenÃ§a da mÃ­dia",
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

Use apenas gravaÃ§Ãµes autorizadas e anotaÃ§Ãµes revisadas. Cada caso precisa declarar os intervalos relevantes, inclusive uma lista vazia quando os avaliadores nÃ£o encontrarem um trecho que atenda aos critÃ©rios documentados. NÃ£o distribua mÃ­dia protegida; o formato armazena somente texto, intervalos, procedÃªncia e licenÃ§a.

Execute com um modelo jÃ¡ instalado no Ollama e selecionado por `AI_VIDEO_STUDIO_OLLAMA_MODEL`:

```powershell
python scripts/evaluate_highlight_baseline.py dataset.json --output baseline.json
```

O script nÃ£o baixa modelos nem envia conteÃºdo para serviÃ§os externos. O acesso ao Ollama Ã© feito no loopback local jÃ¡ usado pelo produto.

## Estado inicial e limitaÃ§Ãµes

Na criaÃ§Ã£o desta infraestrutura nÃ£o havia conjunto humano anotado no repositÃ³rio. Assim, nenhum valor de qualidade editorial ou comparaÃ§Ã£o algoritmo antigo/novo Ã© publicado. Os testes unitÃ¡rios verificam apenas cÃ¡lculos de IoU, precisÃ£o/recall e limites de entrada com fixtures artificiais; nÃ£o medem utilidade de cortes.

Antes de ajustar pesos, criar uma avaliaÃ§Ã£o multimodal ou promover um novo ranking, registrar o digest do modelo, conjunto, critÃ©rios, versÃµes e split de ajuste/avaliaÃ§Ã£o. Avaliar texto, Ã¡udio e vÃ­deo por ablaÃ§Ã£o no mesmo conjunto separado. PontuaÃ§Ã£o editorial nÃ£o Ã© probabilidade de viralidade nem confianÃ§a estatÃ­stica.

