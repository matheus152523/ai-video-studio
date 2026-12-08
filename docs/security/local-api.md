# Segurança da API local

A API é iniciada pelo aplicativo desktop em loopback (127.0.0.1:8765). No pacote desktop, o shell gera um segredo aleatório de 256 bits por execução e o entrega ao processo sidecar pelo ambiente AI_VIDEO_STUDIO_API_TOKEN. O segredo fica apenas na memória do shell e do processo da API; não é persistido nem registrado em logs.

Operações que alteram dados (POST, PUT, PATCH, DELETE) exigem Authorization: Bearer <token> quando a variável de ambiente está configurada. O cliente Tauri obtém o segredo por um comando IPC e o envia no cabeçalho. A API responde 401 a operações sem credencial válida. O cabeçalho é permitido no preflight CORS da origem local autorizada.

Leituras permanecem acessíveis ao cliente local sem cabeçalho para manter compatibilidade com o player de mídia e links de download. A proteção de origem existente continua aplicada. O modo de desenvolvimento direto, sem AI_VIDEO_STUDIO_API_TOKEN, mantém compatibilidade com a execução local existente; não exponha esse servidor a uma rede. A distribuição desktop deve usar o sidecar iniciado pelo shell, que define o token.

A credencial é uma barreira contra páginas web externas e chamadas acidentais, não uma fronteira contra outro processo executado pelo mesmo usuário. O sistema operacional continua sendo a fronteira de confiança para processos locais.