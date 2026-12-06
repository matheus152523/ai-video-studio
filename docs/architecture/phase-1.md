# Fase 1 — Planejamento técnico

**Projeto:** AI Video Studio  
**Nome de trabalho adotado:** AI Video Studio (mantido até validação comunitária)  
**Status:** planejamento inicial, sujeito a revisão durante prototipação  
**Data:** 2026-12-06

## 1. Identidade e conceito

AI Video Studio será uma ferramenta open source, gratuita e local-first para analisar gravações autorizadas, sugerir trechos curtos com contexto preservado e preparar versões editáveis para plataformas de vídeo vertical. A proposta central é dar controle à pessoa usuária: os modelos sugerem, explicam e pontuam; a pessoa revisa e decide.

O nome permanece provisório porque o documento de requisitos chama o produto assim. Antes de criar identidade visual ou publicar releases, verificar disponibilidade do nome e recolher contribuições da comunidade.

## 2. Escopo inicial

A primeira versão funcional deve ser construída em incrementos, nesta ordem:

1. Abrir a aplicação local e verificar dependências do sistema.
2. Importar um arquivo de vídeo local, validar formato e registrar metadados.
3. Criar e persistir um projeto no SQLite.
4. Extrair áudio e gerar transcrição local quando o modelo estiver instalado.
5. Apresentar segmentos com timestamps, transcrição e controles de revisão.
6. Permitir selecionar um intervalo e renderizar um corte com FFmpeg.
7. Exportar vídeo e legenda para uma pasta escolhida pela pessoa usuária.

Importação por URL, integrações com plataformas, diarização de falantes, seleção contextual automática, reenquadramento, timeline multipista, plugins e publicação ficam fora do primeiro incremento. Só entram quando houver API oficial/autorização, desenho técnico e testes apropriados. Não será feito scraping nem contorno de login ou controles de acesso.

## 3. Arquitetura proposta

Monorepo com aplicação desktop Tauri 2 + React/TypeScript e serviço local Python/FastAPI. O frontend chama uma API restrita a localhost; eventos de tarefas longas são enviados por WebSocket. O serviço usa SQLite e diretórios de projeto locais. Um worker assíncrono executa FFmpeg e adaptadores de IA fora do ciclo das requisições HTTP.

```mermaid
flowchart LR
  UI[React + TypeScript] <-->|HTTP / WebSocket, localhost| API[FastAPI]
  API --> DB[(SQLite)]
  API --> JOB[Worker local]
  JOB --> MEDIA[FFmpeg / ffprobe]
  JOB --> AI[Adaptadores locais de IA]
  API --> STORE[Projetos e mídia local]
```

**Decisão sobre empacotamento:** manter o backend executável sem Docker. Durante desenvolvimento, frontend e backend rodam separadamente. O empacotamento desktop será definido após validar comunicação e ciclo de vida do processo no protótipo. A API deve escutar apenas em loopback por padrão, validar origem e limitar CORS; modo de rede não faz parte do escopo inicial.

### Contratos entre módulos

- API versionada sob `/api/v1`; esquemas explícitos para projetos, mídias, tarefas, segmentos e exports.
- Identificadores estáveis e timestamps em segundos com precisão documentada.
- Tarefas longas persistem estado e progresso para permitir retomada após reinício.
- Mídia original não é modificada. Cortes e legendas são derivados referenciados por projeto.
- Adaptadores de IA declaram capacidades, requisitos, licença/modelo e disponibilidade; ausência de modelo não impede importar, revisar ou cortar manualmente.

## 4. Tecnologias escolhidas

| Área | Escolha inicial | Motivo |
|---|---|---|
| Desktop | Tauri 2 | Aplicativo multiplataforma com shell leve e frontend web |
| Interface | React + TypeScript | Ecossistema maduro, tipos e componentes reutilizáveis |
| Estilos | Tailwind CSS, com tokens próprios | Iteração consistente; identidade visual permanece original |
| API local | Python + FastAPI | Integração simples com ferramentas de mídia e IA; OpenAPI |
| Persistência | SQLite | Sem servidor, adequada a projetos individuais; migrações versionadas |
| Mídia | FFmpeg/ffprobe como executáveis verificáveis | Compatibilidade ampla e pipelines reprodutíveis |
| Tarefas | Worker Python persistente no processo local | Isola renderizações e permite progresso/recuperação |
| Transcrição | Adaptador local para faster-whisper, opcional | Execução sem envio de mídia a terceiros |
| Empacotamento inicial | Sem Docker obrigatório | Atende instalação local; Docker pode ser opção de desenvolvimento/servidor depois |

Não adicionar Redis, PostgreSQL, PyTorch ou modelos de visão ao núcleo inicial. Reavaliar quando existir necessidade comprovada e medições que justifiquem o custo de instalação e manutenção.

## 5. Módulos do sistema

1. **Desktop/UI:** navegação, biblioteca, importação, revisão de transcrição e fila de tarefas.
2. **API e aplicação:** validação, casos de uso e contratos versionados.
3. **Projetos e biblioteca:** SQLite, migrações, metadados, tags e recuperação.
4. **Importação:** arquivos locais primeiro; inspeção com ffprobe e validação de caminhos.
5. **Motor audiovisual:** extração, corte e renderização via FFmpeg; argumentos sem shell interpolado.
6. **Tarefas:** fila local, progresso, cancelamento cooperativo e retomada.
7. **IA por adaptadores:** transcrição inicialmente; seleção de cortes somente quando avaliável e explicável.
8. **Exportação:** presets documentados, legendas SRT/VTT e relatórios de erro.
9. **Integrações:** módulos opcionais isolados, habilitados somente com API oficial e consentimento.
10. **Segurança/diagnóstico:** logs sem conteúdo sensível, verificação de dependências e estado do sistema.

## 6. Estrutura proposta do repositório

```text
ai-video-studio/
├── apps/
│   └── desktop/                 # Tauri 2 + React + TypeScript
├── services/
│   └── api/                     # FastAPI, contratos e casos de uso
├── packages/
│   └── api-client/              # Tipos/cliente gerados ou compartilhados
├── worker/                      # Execução de tarefas locais
├── docs/
│   ├── architecture/            # ADRs e decisões
│   ├── api/
│   ├── installation/
│   └── security/
├── scripts/                     # Scripts de desenvolvimento e empacotamento
├── tests/
│   ├── fixtures/                # Mídia sintética ou com direitos claros
│   └── integration/
├── .github/workflows/
├── .env.example                 # Apenas configuração não secreta
├── CONTRIBUTING.md
├── LICENSE
├── SECURITY.md
└── README.md
```

Não incluir vídeos de usuários, pesos de modelos grandes ou credenciais no Git. Diretórios de dados de usuário devem ficar fora da instalação do aplicativo.

## 7. Dependências externas e licenças

A licença escolhida para o código original do projeto é **AGPL-3.0-or-later**. Ela atende ao objetivo de compartilhar modificações distribuídas e também código modificado oferecido como serviço de rede. A licença completa está em `LICENSE`. A compatibilidade foi revisada preliminarmente para as dependências diretas atualmente declaradas; a revisão do SBOM transitivo continua obrigatória antes de cada release.

Licenças a confirmar nas versões realmente selecionadas:

- Tauri: MIT/Apache-2.0; React: MIT; TypeScript: Apache-2.0; Tailwind CSS: MIT.
- FastAPI e SQLite: MIT e domínio público, respectivamente; conferir também dependências transitivas.
- FFmpeg: LGPL ou GPL conforme configuração e componentes habilitados. Distribuir somente um build cuja configuração/licenças sejam documentadas; codecs e bibliotecas externos podem alterar as obrigações.
- faster-whisper e CTranslate2: verificar licença do código e dependências na versão escolhida.
- Cada modelo/peso tem licença própria. Não presumir que pesos disponíveis são open source. Não empacotar modelo até registrar licença, origem, tamanho e restrições de uso.
- Drivers, codecs, fontes e recursos visuais também precisam de inventário.

A decisão não cobre componentes baixados ou instalados separadamente. FFmpeg/ffprobe não são empacotados; suas compilações e codecs permanecem sob revisão própria. faster-whisper e CTranslate2 são MIT; React/FastAPI são MIT; Tauri oferece MIT/Apache-2.0; a Apache-2.0 é compatível com licenças GNU v3, mantendo seus avisos. PyInstaller é GPL-2.0-or-later com exceção específica para o bootloader; o SBOM e o modo de distribuição do sidecar precisam continuar sob revisão. Pesos de modelos têm termos independentes. O SBOM CycloneDX gerado no CI é uma evidência de inventário, não uma aprovação automática de todas as licenças transitivas.

## 8. Requisitos de hardware iniciais

Valores são **alvos de validação**, não requisitos medidos nem promessa de desempenho:

- Desenvolvimento: Windows 10/11 x64 ou Linux x64, 8 GB RAM, espaço para ferramentas e fixtures.
- Uso básico sem transcrição local: CPU x64 moderna, 8 GB RAM e espaço livre equivalente ao tamanho da mídia + exportação.
- Transcrição local: recomendar 16 GB RAM; desempenho depende do modelo, idioma, CPU/GPU e tamanho da gravação.
- GPU é opcional. A primeira versão deve oferecer caminho em CPU e explicar o tempo estimado/limitações quando possível.
- Espaço para modelos será informado individualmente; download requer ação explícita e espaço confirmado.

Testes de hardware e versões suportadas serão definidos após protótipo e medição em máquinas de referência.

## 9. Segurança e privacidade desde a fundação

- API somente em loopback; nenhuma mídia enviada para fora por padrão.
- Não baixar URLs arbitrárias no MVP. Futuras integrações passam por allowlist, autorização oficial e validação contra SSRF.
- Validar tamanho, extensão declarada e metadados; tratar nomes e caminhos como não confiáveis.
- Invocar FFmpeg com lista de argumentos, sem shell; limitar processos e permitir cancelamento.
- Guardar projetos em diretório escolhido/configurado, com operações de exclusão e backup documentadas.
- Logs não incluem transcrições, tokens ou caminhos sensíveis por padrão.
- Downloads de modelos mostram origem, licença, tamanho e checksum quando disponível.
- Dependências e builds de FFmpeg são fixados e auditáveis.

## 10. Cronograma de implementação

Estimativa para uma pessoa desenvolvedora em dedicação parcial; datas dependem da máquina e da revisão comunitária.

| Etapa | Entrega verificável | Estimativa |
|---|---|---:|
| Fase 1 — Planejamento | Este documento, arquitetura, escopo e decisões iniciais | concluída |
| Fase 2 — Design | Tokens visuais, navegação e fluxos de importação/biblioteca | 1–2 semanas |
| Fase 3 — Fundação | Shell desktop, API local, SQLite, migrações e projetos | 2–3 semanas |
| Fase 4 — Mídia | Importação local, metadados, fila e cortes FFmpeg | 2–3 semanas |
| Fase 5 — IA | Transcrição local, revisão e primeira sugestão de segmentos | 2–4 semanas |
| Fase 6 — Editor | Ajuste de intervalo, legendas e exportação revisável | 3–5 semanas |
| Fase 7 — Integrações | Avaliar provedores oficiais e permissões, uma integração por vez | 2–4 semanas |
| Fases 8–10 | Plugins, otimização, testes, documentação e empacotamento | contínuo |

## 11. Critérios para avançar à Fase 2

- Revisar este escopo e confirmar que importação local e corte manual são o primeiro fluxo funcional.
- Validar disponibilidade de runtime para Tauri/Python e estratégia de distribuição em Windows/Linux.
- Abrir ADRs para decisões que mudem o formato de projeto, distribuição do FFmpeg ou licença.
- Em seguida desenhar dashboard, biblioteca, importação e estado de processamento sem apresentar dados fictícios.

## Limitações conhecidas

Este documento é um plano, não uma implementação funcional. Compatibilidade de empacotamento, tempos de processamento, licenças de builds de FFmpeg/modelos e desempenho ainda precisam ser verificados antes de afirmar suporte ou publicar binários.
