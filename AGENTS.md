# Instruções de desenvolvimento

## Produto
- Preserve processamento local por padrão. Não envie mídia, transcrições ou modelos para serviços externos.
- Não inclua novos modelos, serviços pagos, dependências ou integrações externas sem justificativa, licença e autorização.
- Preserve arquivos originais e compatibilidade de projetos/backups.

## API e mídia
- API Python/FastAPI em `services/api`; SQLite local em `services/api/app/database.py`.
- Atualize inicialização/migração SQLite para manter compatibilidade com bancos existentes.
- Valide entradas no backend; não confie só na interface.
- Invoque FFmpeg com lista de argumentos, sem shell, com protocolos restritos, limites de recursos e limpeza de temporários.
- Tarefas longas devem ser canceláveis, reportar estado real e evitar expor caminhos ou conteúdo em erros/logs.
- A análise visual deve usar a primeira faixa de vídeo e timestamps normalizados pelo primeiro frame decodificado; mantenha cache, limites, timeout e cancelamento coerentes com a análise acústica.
- Ao combinar modalidades, use `app.media_timeline`; não assuma que PTS ou origens relativas de áudio, vídeo, transcrição e editor são intercambiáveis.
- Métricas por janela devem ser incrementais, ter limites de memória/log/resultado, PTS explícito, resolução na chave de cache e versão do analisador atualizada.

## Interface
- Interface React/TypeScript em `apps/desktop`; mantenha acessibilidade e estados de erro.
- Mantenha funções puras de domínio em módulos testáveis e cubra-as com os testes Node existentes.
- Não inclua controles sem comportamento.

## Verificação e documentação
- API: `python -m pytest` em `services/api`; desktop: `npm run build` e `npm test` em `apps/desktop`.
- Adicione testes sintéticos para processamento audiovisual; não use mídia de usuário.
- Teste o motor visual com cortes, cena estática, movimento, resolução/FPS variável, offset temporal, cache e cancelamento.
- Avaliações de ranking devem registrar versão e digest do modelo, procedência/licença, anotações e métricas; não trate fixtures sintéticas como validação editorial.
- Atualize README, changelog e documentação técnica junto com mudanças.
- Não marque suporte ou validação real de plataforma sem evidência. Não publique releases sem autorização.
- Consulte [CONTRIBUTING.md](CONTRIBUTING.md), [ROADMAP.md](ROADMAP.md) e [estado do projeto](docs/PROJECT_STATUS.md).

