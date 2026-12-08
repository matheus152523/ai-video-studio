# Contribuindo

Obrigado por ajudar no AI Video Studio. O projeto ainda está em desenvolvimento; mudanças pequenas e bem explicadas ajudam a manter a revisão clara.

## Antes de abrir uma mudança

- Leia [o escopo e a arquitetura](docs/architecture/phase-1.md) e preserve o processamento local como padrão.
- Abra uma issue para mudanças de arquitetura, novas integrações externas ou distribuição de binários.
- Não envie mídia de usuário, transcrições pessoais, modelos, tokens ou credenciais.
- Para fixtures de mídia, prefira geração sintética e documente qualquer recurso de terceiros.

## Desenvolvimento

API em `services/api` (Python 3.11+):

```powershell
python -m pip install -e ".[dev]"
python -m pytest
```

Interface em `apps/desktop` (Node.js 20+):

```powershell
npm install
npm run build
```

FFmpeg e ffprobe são dependências do sistema para os testes de mídia. A transcrição real exige a dependência opcional e pesos locais; o CI usa um adaptador simulado e não mede a qualidade dos modelos.

Os testes E2E da shell instalada usam Windows, WebView2 e mídia sintética; veja os [pré-requisitos e comandos](docs/testing/tauri-webview2-e2e.md).

## Critérios para revisão

- Preserve a fonte e use parâmetros de processo sem shell interpolado.
- Valide entradas e limites no backend; não confie apenas em validação da interface.
- Não faça chamadas de rede implícitas com mídia, transcrições ou modelos.
- Explique novos dados persistidos e comportamento de exclusão.
- Atualize documentação e testes junto com o comportamento.
- Registre dependências novas e suas licenças; não inclua pesos ou binários sem revisão.

Pull requests devem descrever comportamento, limitações, verificações executadas e capturas de tela quando a interface mudar.
