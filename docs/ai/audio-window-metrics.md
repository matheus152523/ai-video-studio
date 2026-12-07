# Métricas acústicas temporais por janela

A análise local de áudio agora retorna, além dos valores globais e intervalos de silêncio, janelas RMS/pico em dBFS. FFmpeg agrupa o áudio resamplado a 8 kHz em frames com `asetnsamples`, calcula astats por frame e grava somente os metadados necessários em arquivo temporário. O arquivo e os logs têm limite de 8 MiB; a saída também tem limite de 25 mil janelas. O subprocesso mantém timeout e cancelamento; temporários são removidos ao concluir ou falhar.

## Configuração e interpretação

`window_seconds` aceita 0,25–5 s, padrão de 1 s. O valor é parte da chave do cache e fica armazenado em migração SQLite idempotente. Cada janela inclui limites de tempo, RMS, pico, diferença de RMS em relação à janela anterior e direção da variação.

A direção é descritiva: variação de pelo menos 6 dB é marcada como aumento ou queda; valores menores como estáveis. O limiar de 6 dB é heurístico e não foi calibrado por avaliação editorial. Quando o FFmpeg reporta silêncio como `-inf`, o parser usa o piso finito de -120 dBFS. A cadeia de reamostragem pode produzir um residual mensurável mesmo em uma região de amostras zeradas; no CI, Linux e Windows reportaram -74,48 dBFS. Por isso, o teste integrado exige abaixo de -70 dBFS e confirma o intervalo de silêncio; um teste do parser continua cobrindo o piso de -120 dBFS. RMS/pico representam amplitude, não fala, emoção ou relevância.

Timestamps provêm dos PTS dos frames de áudio com `-copyts`. Eles não são equivalentes automaticamente à linha do editor, à origem zero do WAV de transcrição ou aos timestamps visuais normalizados no primeiro frame. Veja [contrato temporal audiovisual](media-timeline.md).

## Validação e pendências

Testes unitários verificam parser, janelas, limites, offsets e cache. Fixtures FFmpeg sintéticas verificam mudanças de nível e silêncio; CI inclui o arquivo de teste de áudio em Windows e macOS. Ainda faltam avaliações em gravações autorizadas, perfis longos em hardware físico, visualização da curva na interface e persistência dos offsets medidos.