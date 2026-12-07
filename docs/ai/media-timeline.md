# Contrato temporal audiovisual

## Referencial comum

A fusão usa segundos da linha do tempo de apresentação da mídia original como domínio canônico. Um timestamp relativo ao primeiro frame visual precisa do PTS inicial do vídeo para ser convertido; uma posição relativa ao início do áudio precisa do PTS inicial da faixa. Timestamps de transcrição precisam registrar a origem usada pelo transcritor. Um offset desconhecido não pode ser tratado como zero.

`app.media_timeline.TimelineAlignment` converte tempos locais de áudio, vídeo e transcrição para o tempo da mídia e depois para a origem atual do editor. O valor `video_offset_seconds` deve vir da inspeção real do stream; o contrato não o infere de FPS. Por isso, suporta VFR sem transformar timestamps em índices de frame.

A auditoria encontrou três referências diferentes: a análise acústica preserva PTS com `-copyts`; o analisador visual define o primeiro frame decodificado como zero; e a transcrição extrai o primeiro áudio para WAV sem preservar PTS, fazendo os tempos do Whisper relativos ao início do WAV. Até que os offsets sejam medidos e persistidos por mídia, os resultados continuam evidências separadas. A API ainda não funde os sinais.

## Testes

Fixtures unitários cobrem streams deslocados, offsets negativos, ida e volta, origem do editor e rejeição de offset desconhecido/não finito. Os testes com contêineres, PTS reais, múltiplas faixas, VFR e durações diferentes ainda precisam validar a extração dos offsets antes da integração automática.