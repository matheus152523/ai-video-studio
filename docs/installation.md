# Instalação e dados locais

## Disponibilidade

O projeto ainda não publicou uma versão estável. O CI constrói pacotes Debian, MSI e DMG para revisão, mas eles não são releases assinados e a interface gráfica instalada ainda não foi validada em computadores reais. Os artefatos temporários estão disponíveis na página de cada execução do workflow [Quality](https://github.com/matheus152523/ai-video-studio/actions/workflows/quality.yml), por até 14 dias após o término. Use-os para avaliação técnica; não os trate como instaladores de produção.

## Dependências

- Windows, macOS ou Linux compatível com Tauri 2. Os pré-requisitos nativos dependem do sistema; consulte o [guia de pré-requisitos do Tauri](https://v2.tauri.app/start/prerequisites/).
- FFmpeg e ffprobe disponíveis no PATH, com libx264 e AAC para exportação. O aplicativo não os inclui nem instala.
- Para este branch de validação: Python 3.13.17, Node.js 24.23.0, Rust 1.100.1 e uv 0.13.13. Os arquivos `.python-version`, `.nvmrc`, `rust-toolchain.toml` e os lockfiles fixam essas versões e dependências.
- Para transcrição: extra faster-whisper e pesos de um modelo local. A aplicação não baixa modelos.

## Executar a interface web local

Em um terminal, a partir de `services/api`:

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install --require-hashes -r requirements-desktop.lock
$env:AI_VIDEO_STUDIO_DEV_AUTH_BYPASS = "1"
uvicorn app.main:app --host 127.0.0.1 --port 8765
```

Em outro terminal, a partir de `apps/desktop`:

```powershell
npm ci
npm run dev
```

Abra o endereço local mostrado pelo Vite. Para compilar a shell desktop da plataforma atual, instale os pré-requisitos nativos do Tauri e execute `npm run tauri:build` em `apps/desktop`.

## Limite de processamento de IA

Transcrição, busca semântica e análise contextual usam uma fila com limite compartilhado de tarefas simultâneas. O padrão é uma tarefa por vez, para reduzir o uso inesperado de CPU e memória. Para alterar, defina `AI_VIDEO_STUDIO_MAX_CONCURRENT_AI_TASKS` para um valor de 1 a 8 antes de iniciar a API. Exemplo no PowerShell, no terminal do serviço:

```powershell
$env:AI_VIDEO_STUDIO_MAX_CONCURRENT_AI_TASKS = "2"
$env:AI_VIDEO_STUDIO_DEV_AUTH_BYPASS = "1"
uvicorn app.main:app --host 127.0.0.1 --port 8765
```

O valor ativo aparece no diagnóstico do sistema. A configuração vale para aquele processo da API e exige reinício para mudar; não reserva RAM nem promete aceleração de GPU. Se o valor for inválido, a API interrompe a inicialização com uma mensagem clara.

## Dados, backup e exclusão

Os dados ficam no diretório local `ai-video-studio` do perfil do usuário. É possível definir `AI_VIDEO_STUDIO_DATA_DIR` antes de iniciar o serviço para escolher outro diretório. O banco SQLite, a mídia importada e as exportações ficam sob essa pasta.

Para fazer backup, feche o aplicativo e o serviço local, copie a pasta de dados inteira para um destino seguro e só então reabra o app. Restaurar significa fechar o app, substituir a pasta de dados completa pelo backup e iniciar novamente. Não copie apenas o arquivo SQLite: os projetos referenciam os arquivos de mídia e exportação guardados junto dele.

Excluir um projeto pela interface também apaga sua mídia e exportações locais e não tem desfazer. Faça um backup antes se precisar preservar esses arquivos.

## Configuração simples no Windows

1. Instale o FFmpeg Essentials pelo WinGet:

   ```powershell
   winget install "FFmpeg (Essentials Build)"
   ```

   Feche e reabra o terminal. Confirme que os dois comandos respondem:

   ```powershell
   ffmpeg -version
   ffprobe -version
   ```

   Se o WinGet não estiver disponível, use o pacote Essentials da [página de builds Windows do Gyan](https://www.gyan.dev/ffmpeg/builds/). O aplicativo exige FFmpeg/ffprobe no PATH e não os instala nem os inclui.

2. Obtenha manualmente um modelo faster-whisper no formato CTranslate2 e confira sua licença. Não há download automático pelo AI Video Studio. A pasta deve conter pelo menos `model.bin`, `config.json` e `tokenizer.json`.

3. Configure o caminho da pasta para novos processos do usuário:

   ```powershell
   [Environment]::SetEnvironmentVariable("AI_VIDEO_STUDIO_WHISPER_MODEL", "C:\Models\faster-whisper-small", "User")
   ```

   Feche e reabra o AI Video Studio para ele herdar a variável. Para testar numa sessão de desenvolvimento iniciada pelo terminal, use `$env:AI_VIDEO_STUDIO_WHISPER_MODEL = "C:\Models\faster-whisper-small"`.

O runtime faster-whisper é empacotado no sidecar desktop, mas os pesos permanecem fora do instalador. A instalação de desenvolvimento reproduzível usa `requirements-desktop.lock`; a API e seus testes usam `requirements-dev.lock`. Ambos são exportados com hashes a partir de `uv.lock`. Veja também [o guia de transcrição](ai/transcription.md) e a documentação de [instalação do faster-whisper](https://github.com/SYSTRAN/faster-whisper#model-conversion).

## Verificação

Cada execução do workflow Quality testa API, build web, runtime do sidecar e artefatos instaladores. `npm ci` e `pip install --require-hashes` usam lockfiles; SBOM registra os digests dos lockfiles, dos manifestos e dos inventários efetivamente resolvidos. Os instaladores de revisão expiram após 14 dias. A validação atual não cobre abertura da GUI instalada em máquina de usuário, assinatura/notarização, atualização automática ou compatibilidade de todas as versões de sistema.


## Assinatura e integridade do Windows

Os artefatos internos do CI podem estar sem assinatura e não devem ser apresentados como confiáveis. Verifique o manifesto SHA-256 que acompanha o artefato antes de usar. A verificação do hash confirma que o arquivo corresponde ao manifesto; não substitui uma assinatura de publisher nem remove avisos do SmartScreen. No PowerShell, compare o MSI com o registro correspondente do manifesto:

```powershell
$manifest = Get-Content .\artifact-manifest.json -Raw | ConvertFrom-Json
$installer = Get-ChildItem -File -Filter *.msi | Select-Object -First 1
if (-not $installer) { throw "MSI não encontrado no artefato." }
$record = $manifest.files | Where-Object { $_.path -eq $installer.Name }
if (-not $record) { throw "MSI não está listado no manifesto." }
$actual = (Get-FileHash -LiteralPath $installer.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
if ($actual -ne $record.sha256) { throw "SHA-256 não confere; não use este arquivo." }
```


Não existe um certificado autoassinado que torne a distribuição pública confiável no Windows. O certificado local é útil apenas em máquinas de teste onde o usuário decidiu confiar nele; não deve ser distribuído como identidade pública. A [Microsoft documenta](https://learn.microsoft.com/windows/apps/package-and-deploy/code-signing-options) duas opções que podem custar zero ao projeto: publicar MSIX pela Microsoft Store, que assina o pacote após a certificação, ou solicitar elegibilidade ao [SignPath Foundation](https://signpath.org/), que oferece assinatura gratuita para projetos open source aceitos. Ambas dependem de aprovação e configuração pelo proprietário; nenhuma foi solicitada nem habilitada por esta alteração. Uma assinatura válida também não garante que SmartScreen já tenha reputação suficiente para deixar de mostrar alertas.
