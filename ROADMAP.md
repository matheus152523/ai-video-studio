# Roadmap

Estado revisado em 2026-12-07. O produto segue em desenvolvimento; fases descrevem capacidades verificadas no repositório e trabalho restante, não uma promessa de prazo.

## Fase A — Auditoria e estabilização

**Aguardando revisão final do PR #1.** A unidade acústica recebeu auditoria de cancelamento, cache, timestamps/canais, limites de recursos e restauração de resultados; o Quality 412 passou em API, desktop e pacotes. O PR permanece em rascunho até a conclusão documental e revisão humana do merge. Nenhum merge ou release foi feito.

## Fase B — Inteligência multimodal

**Parcial.** Há análise de transcrição por regras e ranking contextual opcional com Ollama local. A unidade acústica está implementada e em revisão no PR #1: RMS/pico globais, detecção local de silêncios, cache limitado e cancelável, preservação de timestamps/canais e comparação revisável com a transcrição. A análise visual está planejada, mas aguarda o merge autorizado do PR acústico e deverá usar uma branch separada. Depois, avaliar sinais visuais locais e fusão explicável com exemplos anotados. Não chamar pontuações de previsão de viralidade.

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

Após a aprovação humana e incorporação do PR #1 à main, atualizar a branch principal e criar codex/visual-scene-analysis. Implementar mudanças de cena locais nessa branch, comparar evidências visuais com pausas/transcrição e registrar limites antes de qualquer fusão multimodal.
