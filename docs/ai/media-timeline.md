# Contrato temporal audiovisual

## Referencial comum

FusÃ£o usa segundos da linha do tempo de apresentaÃ§Ã£o da mÃ­dia original como domÃ­nio canÃ´nico. Um timestamp relativo ao primeiro frame visual precisa do PTS inicial do vÃ­deo para ser convertido; uma posiÃ§Ã£o relativa ao inÃ­cio do Ã¡udio precisa do PTS inicial do Ã¡udio. Timestamps de transcriÃ§Ã£o precisam registrar a origem usada pelo transcritor. Um offset desconhecido nÃ£o pode ser tratado como zero.

`app.media_timeline.TimelineAlignment` implementa conversÃ£o explÃ­cita entre tempos locais de Ã¡udio, vÃ­deo e transcriÃ§Ã£o e o tempo da mÃ­dia, alÃ©m da origem atual do editor. O valor `video_offset_seconds` deve vir da inspeÃ§Ã£o real do stream; o contrato nÃ£o o infere de FPS. Por isso, suporta VFR sem transformar timestamps em Ã­ndices de frame.

Os resultados atuais ainda tÃªm referenciais diferentes: a anÃ¡lise acÃºstica usa `-copyts`, enquanto a visual normaliza ao primeiro frame decodificado. Este mÃ³dulo fornece conversÃµes e testes; a API ainda nÃ£o grava os offsets medidos de cada mÃ­dia nem funde automaticamente as modalidades. AtÃ© que esses offsets sejam persistidos e fornecidos, os resultados permanecem evidÃªncias separadas.

## Testes

Fixtures unitÃ¡rios cobrem streams deslocados, offsets negativos, ida e volta, origem do editor e rejeiÃ§Ã£o de offset desconhecido/nÃ£o finito. Testes com contÃªineres, PTS reais, mÃºltiplas faixas, VFR e duraÃ§Ãµes diferentes ainda precisam validar a extraÃ§Ã£o dos offsets antes da integraÃ§Ã£o automÃ¡tica.

