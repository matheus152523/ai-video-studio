# AI Video Studio

Plataforma open source e local-first para transformar vídeos autorizados em cortes curtos, com análise assistida por IA e edição não destrutiva.

## Estado

- Fase 1 — planejamento técnico: arquitetura e escopo em [docs/architecture/phase-1.md](docs/architecture/phase-1.md).
- Fase 2 — design: identidade, navegação, telas e estados em [docs/design/phase-2.md](docs/design/phase-2.md); tokens iniciais em [apps/desktop/src/styles/tokens.css](apps/desktop/src/styles/tokens.css).
- Próxima: Fase 3 — fundação da aplicação e persistência local.

## Princípios

- Processamento local por padrão; serviços externos são opcionais e explícitos.
- Importação de arquivos e fontes para as quais a pessoa usuária tenha autorização.
- Nenhuma funcionalidade essencial depende de API paga, conta comercial ou serviço proprietário.
- Resultados de IA são sugestões explicáveis e editáveis, não garantias de desempenho ou viralização.
- Projetos e edições são preservados em formato não destrutivo.

O repositório está em desenvolvimento; capacidades ainda não implementadas são descritas como planejadas, não como disponíveis.
