# API: timestamps e alinhamento de mídia

Os endpoints abaixo usam timestamps em segundos. O domínio comum é `player_presentation_seconds`, correspondente a `HTMLMediaElement.currentTime`. A API reporta offsets e procedência; não combina evidências nem altera o ranking textual.

## Importação e mídia

`POST /api/v1/projects/{project_id}/media` e `GET /api/v1/projects/{project_id}/media` retornam cada `MediaRead` com o campo aditivo `timeline_alignment`:

```json
{
  "contract_version": "media-presentation-v1",
  "canonical_domain": "player_presentation_seconds",
  "media_origin_seconds": 0.0,
  "media_origin_basis": "ffprobe_format_start_time",
  "audio_offset_seconds": 0.5,
  "video_offset_seconds": 0.25,
  "transcript_offset_seconds": 0.5,
  "transcript_timestamp_basis": "faster-whisper timestamps are local to the normalized WAV extracted from the first audio stream",
  "streams": {
    "video": {
      "stream_index": 0,
      "time_base": "1/1000",
      "start_pts": 250,
      "first_presentation_pts": 250,
      "first_presentation_seconds": 0.25,
      "offset_seconds": 0.25,
      "timestamp_basis": "first_decoded_presentation_timestamp"
    },
    "audio": {
      "stream_index": 1,
      "time_base": "1/1000",
      "start_pts": 500,
      "first_presentation_pts": 500,
      "first_presentation_seconds": 0.5,
      "offset_seconds": 0.5,
      "timestamp_basis": "first_decoded_presentation_timestamp"
    }
  }
}
```

`audio_offset_seconds` e `video_offset_seconds` convertem os timestamps locais normalizados da análise para o domínio canônico. A transcrição extrai a primeira faixa de áudio para WAV local normalizado; portanto `transcript_offset_seconds` equivale ao offset dessa faixa. Sem faixa de áudio, o offset da transcrição é `null`. Sem timestamp verificável, o respectivo offset é `null`, e `timestamp_basis` identifica `unavailable` ou o fallback de metadados usado. Clientes não devem substituir `null` por zero.

Os índices `stream_index` são índices absolutos de stream do FFmpeg. A implementação usa a primeira faixa de vídeo e a primeira faixa de áudio. `first_presentation_pts` deve ser interpretado junto com `time_base`; `first_presentation_seconds` é o valor de apresentação reportado/decodificado pelo ffprobe. A origem do player vem de `format.start_time`; quando ausente, usa o menor timestamp inicial medido entre as primeiras faixas selecionadas.

Projetos preexistentes e backups sem metadados temporais retornam `timeline_alignment: null` até que uma leitura de transcrição tente novamente medir a timeline com ffprobe e persistir o resultado. Se o arquivo estiver ausente, ffprobe não conseguir medir, ou a origem continuar desconhecida, o campo permanece `null`. A migração SQLite não inventa offsets. Backups novos transportam a estrutura validada; restore continua aceitando manifestos antigos sem esse campo.

## Transcrição

`GET /api/v1/projects/{project_id}/transcriptions`, `GET /api/v1/transcriptions/{transcription_id}` e as respostas de edição de transcrição incluem o mesmo `timeline_alignment` associado à mídia. Cada `TranscriptSegment.start` e `.end` permanece no referencial local do WAV normalizado; para o player, some `transcript_offset_seconds` somente quando esse valor não for `null`.

`GET /api/v1/transcriptions/{transcription_id}/highlights` preserva o ranking `context-ranker-v1` e os valores no cache em tempo local da transcrição. Se o offset for conhecido, o endpoint converte `highlights[].start_seconds`, `end_seconds` e `duplicate_of_start_seconds` para `player_presentation_seconds`; a resposta indica isso em `timestamp_basis` e inclui o alinhamento. Se for desconhecido, os valores permanecem locais e `timestamp_basis` será `transcript_local_seconds`. O frontend não deve enviar esses últimos valores diretamente como posições do player.

`GET /api/v1/transcriptions/{transcription_id}/subtitles` exporta SRT/VTT no tempo do player: soma `transcript_offset_seconds` aos segmentos locais. `GET /api/v1/clips/{clip_id}/subtitles` e legendas queimadas no endpoint de exportação convertem os intervalos do player de volta para o domínio local da transcrição antes de recortar os segmentos. Quando o offset não puder ser medido, esses endpoints respondem 409 em vez de produzir legendas fora de sincronia.

`POST /api/v1/transcriptions/{transcription_id}/metadata` recebe `start_seconds`/`end_seconds` no domínio do player e converte o intervalo para o tempo local da transcrição ao selecionar os segmentos. Se o offset for desconhecido, responde 409, sem selecionar segmentos usando relógios presumidamente iguais. `GET` do resultado de metadados devolve o intervalo do player e `timeline_alignment`.

## Análise acústica e visual

`GET /api/v1/tasks/{task_id}/audio-analysis` retorna `analysis.timeline_alignment`. Os timestamps das janelas e silêncios são segundos locais da faixa de áudio, normalizados para o primeiro sample decodificado. `offset_to_canonical_seconds` indica o valor a somar para obter segundos da apresentação do player.

`GET /api/v1/tasks/{task_id}/visual-analysis` retorna `analysis.timeline_alignment`. `events[].timestamp_seconds` é local ao primeiro frame decodificado, após normalização por PTS. O frontend aplica `offset_to_canonical_seconds` antes de navegar no player.

Os intervalos enviados aos endpoints de clipe e montagem são segundos do player. Na montagem, o backend soma `media_origin_seconds` antes de aplicar os filtros FFmpeg `trim`/`atrim`, que operam sobre PTS da fonte; se a origem for desconhecida, responde 409. Isso mantém a seleção de imagem e áudio na mesma base usada pelo editor.

Exemplo do objeto por modalidade:

```json
{
  "contract_version": "media-presentation-v1",
  "source": "audio",
  "source_time_domain": "audio_local_seconds",
  "canonical_domain": "player_presentation_seconds",
  "offset_to_canonical_seconds": 0.5,
  "offset_status": "measured",
  "timestamp_basis": "audio timestamps normalized to the first decoded sample",
  "media_origin_seconds": 0.0
}
```

Quando o offset for desconhecido, a resposta usa `offset_status: "unknown"` e `offset_to_canonical_seconds: null`. Evidências com offset desconhecido não podem ser comparadas ou fundidas por timestamp. Os campos são aditivos; clientes antigos podem ignorá-los.

## Segurança e compatibilidade

O processamento e a persistência são locais. Nenhum timestamp de mídia é enviado a serviço externo. As colunas SQLite novas são opcionais/nuláveis, preservando projetos existentes. Atualizações de analisador invalidam os caches anteriores quando a normalização temporal muda.
