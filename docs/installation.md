# Instalação e dados locais

## Disponibilidade

O projeto ainda não publicou uma versão estável. O CI constrói pacotes Debian, MSI e DMG para revisão, mas eles não são releases assinados e a interface gráfica instalada ainda não foi validada em computadores reais. Os artefatos temporários estão disponíveis na página de cada execução do workflow [Quality](https://github.com/matheus152523/ai-video-studio/actions/workflows/quality.yml), por até 14 dias após o término. Use-os para avaliação técnica; não os trate como instaladores de produção.

## Dependências

- Windows, macOS ou Linux compatível com Tauri 2. Os pré-requisitos nativos dependem do sistema; consulte o [guia de pré-requisitos do Tauri](https://v2.tauri.app/start/prerequisites/).
- FFmpeg e ffprobe disponíveis no PATH, com libx264 e AAC para exportação. O aplicativo não os inclui nem instala.
- Para desenvolvimento: Python 3.11+, Node.js 20+ e Rust.
- Para transcrição: extra faster-whisper e pesos de um modelo local. A aplicação não baixa modelos.

## Executar a interface web local

Em um terminal, a partir de `services/api`:

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -e ".[desktop]"
uvicorn app.main:app --host 127.0.0.1 --port 8765
```

Em outro terminal, a partir de `apps/desktop`:

```powershell
npm install
npm run dev
```

Abra o endereço local mostrado pelo Vite. Para compilar a shell desktop da plataforma atual, instale os pré-requisitos nativos do Tauri e execute `npm run tauri:build` em `apps/desktop`.

## Limite de processamento de IA

Transcrição, busca semântica e análise contextual usam uma fila com limite compartilhado de tarefas simultâneas. O padrão é uma tarefa por vez, para reduzir o uso inesperado de CPU e memória. Para alterar, defina `AI_VIDEO_STUDIO_MAX_CONCURRENT_AI_TASKS` para um valor de 1 a 8 antes de iniciar a API. Exemplo no PowerShell, no terminal do serviço:

```powershell
$env:AI_VIDEO_STUDIO_MAX_CONCURRENT_AI_TASKS = "2"
uvicorn app.main:app --host 127.0.0.1 --port 8765
```

O valor ativo aparece no diagnóstico do sistema. A configuração vale para aquele processo da API e exige reinício para mudar; não reserva RAM nem promete aceleração de GPU. Se o valor for inválido, a API interrompe a inicialização com uma mensagem clara.

## Dados, backup e exclusão

Os dados ficam no diretório local `ai-video-studio` do perfil do usuário. É possível definir `AI_VIDEO_STUDIO_DATA_DIR` antes de iniciar o serviço para escolher outro diretório. O banco SQLite, a mídia importada e as exportações ficam sob essa pasta.

Para fazer backup, feche o aplicativo e o serviço local, copie a pasta de dados inteira para um destino seguro e só então reabra o app. Restaurar significa fechar o app, substituir a pasta de dados completa pelo backup e iniciar novamente. Não copie apenas o arquivo SQLite: os projetos referenciam os arquivos de mídia e exportação guardados junto dele.

Excluir um projeto pela interface também apaga sua mídia e exportações locais e não tem desfazer. Faça um backup antes se precisar preservar esses arquivos.

## Transcrição

Instale o extra `transcription` e configure `AI_VIDEO_STUDIO_WHISPER_MODEL` para um modelo faster-whisper já existente no computador. Registre e confira a licença e a origem dos pesos antes de usá-los. Veja [o guia de transcrição](ai/transcription.md).

## Verificação

Cada execução do workflow Quality testa API, build web, runtime do sidecar e artefatos instaladores. Os instaladores de revisão expiram após 14 dias. A validação atual não cobre abertura da GUI instalada em máquina de usuário, assinatura/notarização, atualização automática ou compatibilidade de todas as versões de sistema.
