# Fase 2 — Design e fluxos de interface

**Status:** proposta pronta para orientar a construção da interface  
**Direção visual:** estúdio de edição local, calmo e preciso; ferramenta de trabalho, sem estética de rede social e sem copiar produtos existentes.

## 1. Identidade visual

- Fundo grafite profundo para sessões longas de edição.
- Superfícies elevadas em carvão e bordas discretas para separar áreas sem excesso de cartões.
- Verde menta como cor de ação principal; roxo azulado reservado a recursos assistidos por IA.
- Vermelho apenas para exclusão/erro; âmbar para avisos e tarefas em pausa.
- Tipografia sem serifa legível para interface; números tabulares em timestamps, duração e progresso.
- Ícones lineares com rótulos em ações críticas. Movimento curto e opcional; respeitar `prefers-reduced-motion`.

Os tokens iniciais estão em `apps/desktop/src/styles/tokens.css`. Cores são tokens de interface, não significam estado real do sistema.

## 2. Navegação

Barra lateral persistente, largura aproximada de 224 px:

- **Visão geral** — projetos recentes e ações para iniciar um projeto/importar arquivo.
- **Biblioteca** — projetos, busca e filtros.
- **Fila** — tarefas em execução, concluídas ou com erro.
- **Configurações** — pastas, modelos locais, diagnósticos e privacidade.

A barra superior exibe nome da área, breadcrumbs quando necessário e estado real de conexão/processamento. Não exibir badges ou números até virem da API.

### Fluxos principais

**Novo projeto:** Visão geral → Importar vídeo → validar arquivo e mostrar metadados → nomear projeto → abrir projeto.

**Revisar e cortar:** Projeto → transcrição/segmentos (quando disponíveis) → selecionar intervalo manualmente ou revisar sugestão identificada como IA → pré-visualizar → exportar.

**Retomar trabalho:** Visão geral ou Biblioteca → projeto existente → restaurar estado salvo. Se uma tarefa falhou, mostrar erro compreensível, ação de tentar novamente quando segura e link para diagnóstico.

## 3. Áreas e hierarquia

### Visão geral

- Cabeçalho “Seus projetos” e botão primário “Importar vídeo”.
- Estado vazio com explicação simples e ação de importar.
- Projetos recentes como linhas/lista compacta: nome, data, duração quando conhecida e estado persistido.
- Sem números de uso, métricas de desempenho ou atividade de exemplo.

### Importação

- Área de soltar arquivo e botão de seleção via diálogo do sistema.
- Extensões aceitas e limite real são lidos da configuração do backend.
- Durante inspeção, mostrar progresso real ou estado indeterminado; não inventar percentual.
- Erros ficam junto ao arquivo e explicam o próximo passo.

### Projeto e editor (primeiro corte funcional)

- Barra superior: voltar à biblioteca, nome editável, salvamento confirmado/pendente/erro e exportação.
- Coluna principal: player de pré-visualização e controles de reprodução.
- Coluna lateral: transcrição/segmentos ou estado vazio “Transcrição ainda não disponível”.
- Faixa inferior: régua simples de intervalo com início/fim editáveis. Não representar como timeline multipista na primeira entrega.
- Ações de IA marcadas como sugestões; cada sugestão mostra justificativa e permite aceitar, ajustar ou ignorar.
- Exportar abre painel com proporção, resolução, legenda e destino. Opções indisponíveis ficam explicadas/desabilitadas, sem prometer recursos futuros.

### Fila de tarefas

Cada item apresenta tipo de tarefa, projeto, progresso recebido do backend, estado, duração quando conhecida e ações permitidas. Estados mínimos: aguardando, executando, concluído, cancelado, erro. Reconexão mostra “Atualizando estado…” até confirmação do servidor.

## 4. Componentes e estados

- Botão primário, secundário, discreto e destrutivo; áreas clicáveis com foco visível.
- Campo de texto com label permanente, instrução e erro associados.
- Item de projeto com foco/seleção e menu de ações acessível.
- Painel de estado vazio com causa e próxima ação.
- Indicador de progresso determinado apenas se a API fornecer percentual válido; senão indicador indeterminado.
- Diálogo de confirmação para exclusão permanente, com nome do projeto/dado afetado.
- Toast para confirmação curta; erros persistentes aparecem no contexto da tarefa.
- Skeleton apenas enquanto dado está carregando, nunca como conteúdo de demonstração.

## 5. Acessibilidade e responsividade

- Contraste mínimo WCAG AA para texto e controles, validado nas cores finais.
- Ordem de foco previsível; navegação por teclado para menu, diálogos, player e campos.
- Não depender só de cor para estados; incluir texto e ícone.
- Botões com nomes acessíveis; foco sempre visível.
- Tamanho de texto escalável e respeito às configurações do sistema.
- Em janelas estreitas, barra lateral recolhe para navegação compacta e painéis empilham. Edição detalhada prioriza desktop; não prometer edição mobile.

## 6. Dados e confiança

Todos os exemplos em desenvolvimento devem ser identificados como fixtures. A aplicação distribuída começa em estado vazio e mostra apenas projetos locais reais. Rótulos “IA” indicam conteúdo gerado localmente pelo adaptador ativo, e a interface informa modelo/disponibilidade quando isso for conhecido. Não afirmar que um corte é viral ou melhor sem validação.

## 7. Critérios de revisão visual

Antes de considerar esta fase concluída durante a implementação:

- Verificar estados vazio, carregando, erro e conteúdo real nas telas principais.
- Validar teclado, foco e contraste em tema escuro.
- Conferir janela ampla e estreita.
- Revisar que nenhum indicador de progresso, projeto ou resultado seja fictício.
- Ajustar tokens depois de testar no runtime desktop.

## 8. Próxima etapa

A Fase 3 transforma estes fluxos em aplicação: shell Tauri, navegação acessível, API local, SQLite e criação/listagem de projetos. O primeiro caminho deve continuar utilizável sem modelo de IA instalado.
