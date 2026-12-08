# E2E da shell Tauri e WebView2

O workflow **Quality** instala o MSI Windows gerado pelo próprio job e conduz o aplicativo empacotado com WebdriverIO e o `tauri-driver` oficial. O WebView2 é o runtime real do aplicativo; não há navegador substituto nem plugin de teste adicionado à shell de produção.

## Cenários

O spec `apps/desktop/e2e/creator-alpha.e2e.mjs` gera um MP4 temporário com FFmpeg (vídeo sintético, faixa preta para legenda e tom senoidal) e verifica:

- inicialização da shell e bootstrap de leitura protegida da API;
- recuperação após revogação/401 observável pelo WebView2, renovação antecipada e expiração no cliente usando relógio do frontend simulado;
- importação autenticada, metadados e reprodução no WebView2, incluindo avanço do playhead e bytes de áudio decodificados;
- seek e divisão no playhead, com dois intervalos independentes na timeline;
- exportação MP4 local, streams de vídeo/áudio, duração, legenda queimada visível e VTT alinhado ao intervalo exportado;
- downloads autenticados com HTTP Range, MP4, legendas e backup ZIP;
- hash SHA-256 inalterado da fonte sintética e persistência do projeto, mídia e export após encerrar e reabrir o aplicativo.

Uma frase sintética é inserida no SQLite local de teste para exercitar as legendas sem baixar modelo, chamar serviços externos ou depender de transcrição real. O teste não espera 30 minutos: renovação e expiração do cliente são acionadas por relógio controlado no renderer. A expiração real de sessões no servidor permanece coberta pelos testes da API que simulam o relógio do servidor.

## Execução local no Windows

Pré-requisitos: Node.js 24.23.0, Python 3.13.17, Rust/Cargo 1.100.1, FFmpeg com `ffprobe` e o runtime WebView2. Instale o `tauri-driver` oficial e o resolvedor de EdgeDriver recomendado pelo Tauri. O resolvedor detecta a versão do runtime WebView2 e baixa da Microsoft o EdgeDriver correspondente. Gere ou instale um build Tauri e configure os caminhos e o diretório de dados de teste antes de executar:

```powershell
$env:AI_VIDEO_STUDIO_E2E_APP = "C:\caminho\para\ai-video-studio.exe"
$env:AI_VIDEO_STUDIO_TAURI_DRIVER = "$HOME\.cargo\bin\tauri-driver.exe"
$env:AI_VIDEO_STUDIO_DATA_DIR = "$env:TEMP\ai-video-studio-e2e-data"
$env:AI_VIDEO_STUDIO_API_TOKEN = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
cargo install tauri-driver --locked
$driverDirectory = Join-Path $env:TEMP "ai-video-studio-e2e-driver"
New-Item -ItemType Directory -Path $driverDirectory -Force | Out-Null
cargo install --git https://github.com/chippers/msedgedriver-tool --rev 8c4b34f51b45f5cf08013366d703de464ab871d1 --locked
Push-Location $driverDirectory
try { & "$HOME\.cargo\bin\msedgedriver-tool.exe" } finally { Pop-Location }
$env:AI_VIDEO_STUDIO_EDGE_DRIVER = Join-Path $driverDirectory "msedgedriver.exe"
cd apps\desktop\e2e
npm ci
npm run test:e2e
```

O caminho de `AI_VIDEO_STUDIO_E2E_APP` deve apontar para o executável instalado. O token fixo acima serve somente para um ambiente local descartável; não o reutilize fora do teste. O teste apaga somente seu próprio diretório temporário de fixtures e não remove o diretório de dados do aplicativo.

## Limites e dependências

As dependências WebdriverIO ficam isoladas em `apps/desktop/e2e` e são auditadas separadamente; não entram no build do aplicativo. O job instala o `tauri-driver` oficial e o resolvedor de EdgeDriver recomendado pelo Tauri, que detecta o runtime WebView2 do runner e obtém o driver correspondente da Microsoft. FFmpeg/ffprobe são instalados no runner para gerar e validar mídia sintética. Nenhuma fixture de usuário, modelo de IA ou serviço pago é usado. Os resultados sintéticos exercitam o fluxo e não constituem validação editorial nem cobertura de hardware de áudio físico.

