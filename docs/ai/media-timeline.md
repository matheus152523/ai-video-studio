# Contrato temporal audiovisual

## Referencial comum

O domínio canônico da API é `player_presentation_seconds`: segundos que o frontend usa em `HTMLMediaElement.currentTime`. Na importação, `ffprobe` lê o início da apresentação do contêiner e os timestamps dos primeiros frames decodificados das primeiras faixas de vídeo e áudio. Cada offset é `first_presentation_time - media_origin_time`. O FPS nominal não participa desse cálculo, então timestamps VFR continuam válidos.

`app.media_timeline.TimelineAlignment` converte tempos locais de áudio, vídeo e transcrição para o domínio canônico. O áudio e o vídeo são explicitamente normalizados para zero local antes da análise; o Whisper recebe WAV extraído da primeira faixa de áudio também normalizado para zero. Assim, a origem da transcrição herda o offset da faixa de áudio usada na extração. Um offset desconhecido permanece `null` e não pode ser tratado como zero.

O alinhamento é salvo em `media.timeline_alignment_json`, exposto por `MediaRead.timeline_alignment` e incluído nos backups locais. Projetos e backups antigos migram com alinhamento `null`; ao ler uma transcrição antiga, a API tenta medir o arquivo original com ffprobe e persistir o resultado. Se não conseguir, mantém `null` e não estima offset ausente. O contrato descreve a fonte escolhida (primeira faixa de cada tipo), seu índice FFmpeg, time base, PTS e método de medição.

Análise de áudio e vídeo devolvem também `timeline_alignment` de evidência específica. O campo informa domínio local do timestamp, offset medido (ou desconhecido) e referencial usado. A API não funde pontuações nem desloca sugestões do ranking textual. A interface pode converter eventos para o player usando esse contrato, mas a precisão de `currentTime` em cada contêiner ainda depende dos testes e fixtures descritos abaixo.

Quando `format.start_time` do contêiner não existe, a origem usa o menor PTS inicial medido das primeiras faixas selecionadas. Se ffprobe não consegue obter um timestamp de frame, usa `stream.start_pts * time_base` ou o `stream.start_time` reportado e marca o método de fallback. Streams sem timestamp verificável produzem offset desconhecido. O alinhamento não compara nem seleciona outras faixas.

## Testes e limites

Testes unitários cobrem streams deslocados, offsets negativos, ida e volta, origem do editor e rejeição de offset desconhecido/não finito. Fixtures geradas pelo FFmpeg cobrem extração com PTS deslocados, VFR, múltiplas faixas, persistência no SQLite, resposta da transcrição e da análise acústica, além do ciclo backup/restauração. Regressões de SRT/VTT e legendas ASS cobrem conversão do tempo local da transcrição para intervalos do player. A montagem aplica a origem medida do contêiner aos filtros de seleção FFmpeg. Esses testes validam a relação de timestamps calculada pelo FFmpeg; ainda não comprovam equivalência do `currentTime` em todos os navegadores/Tauri, formatos, edit lists ou arquivos malformados.

O contrato mantém o ranking textual como alternativa independente. Nada nesta fase declara validação editorial das evidências nem autoriza fusão multimodal. A seleção de faixa permanece primeira faixa de áudio e primeira faixa de vídeo.
