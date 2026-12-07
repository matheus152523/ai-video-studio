# Estado do projeto

**Atualizado:** 2026-12-07  
**Repositório:** `matheus152523/ai-video-studio`  
**Estado:** desenvolvimento ativo; sem release público.

## Arquitetura atual

- Shell Tauri/Rust, interface React/TypeScript e API local FastAPI/Python.
- SQLite mantém projetos, mídia, tarefas, transcrições, cache e exports.
- FFmpeg/ffprobe são dependências instaladas separadamente para inspeção e renderização.
- faster-whisper e Ollama são integrações opcionais locais; não há upload obrigatório nem download silencioso de modelos.
- Mudanças em tabelas seguem o padrão de criação/migração idempotente em `initialize_database`; conferir compatibilidade com banco existente.

## Capacidades disponíveis

Importação de mídia autorizada; transcrição local opcional; revisão com histórico; pesquisa literal e semântica local opcional; sugestões e ranking de trechos experimentais; cortes e montagens; legendas; reenquadramento manual; mixagem de uma faixa adicional; dissolvência; velocidade/perfis H.264; biblioteca, coleções e backup ZIP. Consulte o [README](../README.md) e o [changelog](../CHANGELOG.md).

## Unidade acústica em andamento

A branch `codex/audio-silence-analysis` adiciona medição local de RMS/pico e intervalos de silêncio com FFmpeg, configuração dBFS, tarefa cancelável, cache local, validação de mídia sem áudio e uso dos silêncios junto aos timestamps de transcrição. A referência anterior por timestamps permanece quando não há resultado acústico atual. Nenhuma dependência foi adicionada.

O workflow [Quality, run 408](https://github.com/matheus152523/ai-video-studio/actions/runs/47750935639) passou: testes da API (incluindo áudio sintético, cache, cancelamento e mídia sem áudio), build do desktop e empacotamento/instalação em Linux, macOS e Windows. O CI usa áudio sintético e não substitui testes de qualidade em gravações reais autorizadas.

## Limitações e pendências conhecidas

- Análise de imagem e fusão multimodal ainda não estão disponíveis; a análise atual de trechos é principalmente textual.
- RMS/pico acústicos são medidas globais do arquivo, não uma curva por janela; silêncio não identifica fala ou evento.
- Reenquadramento automático, timeline multipista, keyframes, proxies, workflows visuais e plugins não estão implementados.
- Integrações oficiais com plataformas não estão implementadas.
- Tarefas em processo não retomam após reinicialização do serviço.
- Modelos reais, consumo de hardware e experiência gráfica instalada precisam de validação em máquinas reais.
- Revisão humana de SBOM/licenças, assinatura e atualização de instaladores permanecem no checklist de release.

## Testes e CI

- API: `python -m pytest` em `services/api`.
- Desktop: `npm run build` e `npm test` em `apps/desktop`.
- Workflow Quality executa API, desktop e builds/instalação dos pacotes em Linux, Windows e macOS. O workflow SBOM valida a geração do inventário.

## Próxima tarefa

Após a conclusão da CI da análise acústica, revisar os resultados e continuar com detecção visual local de mudanças de cena, incluindo comparação e evidências por timestamp. Manter integrações e funcionalidades visuais avançadas como não implementadas até que tenham suporte técnico, licenças e testes suficientes.
