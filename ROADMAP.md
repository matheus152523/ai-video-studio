# Roadmap

Estado revisado em 2026-12-07. O produto segue em desenvolvimento; fases descrevem capacidades verificadas no repositório e trabalho restante, não uma promessa de prazo.

## Fase A — Auditoria e estabilização

**Em manutenção.** A arquitetura local, CI de API/interface/instaladores e checklist de release estão documentados. Continuar revisando migrações, privacidade e recuperação ao ampliar armazenamento e tarefas.

## Fase B — Inteligência multimodal

**Parcial.** Há análise de transcrição por regras e ranking contextual opcional com Ollama local. Primeiro incremento acústico em implementação: RMS/pico globais, detecção local de silêncios, cache cancelável e comparação revisável com timestamps. Próximos incrementos: sinais visuais locais, fusão explicável e avaliação com exemplos anotados. Não chamar pontuações de previsão de viralidade.

## Fase C — Reenquadramento inteligente

**Parcial.** Ajuste e preenchimento com foco manual estão disponíveis. Detecção/rastreamento temporal de pessoas, suavização e layouts dinâmicos ainda não existem; avaliar licença, privacidade, desempenho e testes multiplataforma antes de escolher modelos.

## Fase D — Editor profissional

**Parcial.** Cortes, montagens ordenáveis, divisão, rascunhos, reenquadramento manual, áudio adicional e dissolvência estão disponíveis. Timeline multipista, keyframes, ripple edit, proxies e efeitos continuam pendentes.

## Fase E — Legendas e conteúdo

**Parcial.** Transcrição local opcional, revisão, histórico, SRT/VTT, legendas ASS, presets e metadados revisáveis estão implementados. Tradução local, diarização e edição avançada sincronizada à timeline continuam pendentes.

## Fase F — Automação e integrações

**Parcial.** Comandos naturais limitados e validados com Ollama local estão disponíveis. Workflows visuais e integrações oficiais com YouTube, Twitch, Kick e OBS não foram implementados; exigem APIs, escopo e autorização adequados.

## Fase G — Modelos e desempenho

**Parcial.** Diagnóstico informativo, limite de concorrência, cache de buscas/análises e cancelamento existem. Model Manager, seleção ampla de dispositivos, checkpoints e benchmarks comparativos ainda faltam.

## Fase H — Extensibilidade

**Pendente.** Plugins, SDK, permissões e isolamento ainda não existem.

## Fase I — Polimento e distribuição

**Em andamento.** CI constrói e verifica pacotes Debian, MSI e DMG; SBOM é gerado. Revisão humana de dependências/licenças, acessibilidade em runtime, testes em máquinas reais, assinaturas e atualização continuam no [checklist de release](docs/release-checklist.md).

## Próximo incremento recomendado

Após validar a análise acústica e integrar o feedback, implementar um sinal visual simples e local (por exemplo, mudanças de cena), comparar com as pausas detectadas e registrar limitações antes de combinar sinais.
