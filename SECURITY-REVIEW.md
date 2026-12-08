# Revisão de segurança da API local

## Escopo

Revisão do candidato integrado usado como base pelo PR #21 (`fc32602c0b6682948ce01fca49bfeddba4a75133`), da autenticação local, do bootstrap no shell Tauri, do streaming de mídia com HTTP Range e da compatibilidade com o PR #22. Não houve merge entre os PRs.

## Achados

| ID | Severidade | Achado | Correção e estado |
|---|---|---|---|
| SEC-01 | Alta | Leituras sensíveis da API não tinham uma verificação global de sessão quando o token mestre estava configurado. | Corrigido no PR #21 por `LocalApiAuthMiddleware`; somente health check, preflight e bootstrap autenticado ficam fora da sessão. |
| SEC-02 | Alta | Configuração ausente ou inválida do token mestre não bloqueava de forma consistente o acesso aos handlers de mutação. | Corrigido no PR #21: configuração inválida retorna indisponibilidade e sessão ausente retorna 401; mutações também validam origem. |
| QA-01 | Média | A API do app usa `http://localhost:8765` para cookies `Secure`, mas a CSP inicial da shell autorizava apenas `http://127.0.0.1:8765`, bloqueando requisições da API e mídia no WebView. | Corrigido nesta branch, incluindo `localhost` em `connect-src` e `media-src` e teste Node de regressão. |

As sessões são curtas, process-local e armazenadas em cookie `HttpOnly`, `Secure`, `SameSite=None`; o desktop renova e revoga a sessão sem persistir o token em URL ou `localStorage`. O player usa `crossOrigin="use-credentials"`, e a API transmite mídia e suporta HTTP Range autenticado. Os testes usam bytes e mídia sintéticos.

## Compatibilidade com o PR #22

Os dois PRs partem do mesmo candidato integrado. Há sobreposição de edição em `services/api/tests/test_api_security.py` e `CHANGELOG.md`; `.github/workflows/quality.yml` é alterado apenas pelo PR #22. A guarda de token em `services/api/desktop_entry.py` e o agrupamento do processo sidecar em `apps/desktop/src-tauri/src/main.rs` são complementares à autenticação de sessão do PR #21.

Existe, porém, um conflito de comportamento: o PR #22 mantém leituras públicas para o player e testa `GET /api/v1/hardware` sem token com status 200. Isso reabre SEC-01. Além disso, no PR #21 um `Bearer` é aceito somente no bootstrap de `/api/v1/auth/session`; uma mutação protegida exige o cookie de sessão e uma origem autorizada. O teste de smoke do PR #22 que envia Bearer diretamente a uma mutação precisa ser adaptado.

Integração proposta: manter o middleware de sessão do PR #21; portar a validação de token do sidecar e o encerramento controlado do PR #22; atualizar os testes para confirmar 401 em leituras e mutações sem sessão, criar sessão pelo token mestre, e então validar leitura e reprodução/Range com cookie e origem Tauri autorizada. Preservar os testes de manifesto, assinatura e SBOM do PR #22 sem alterar seus controles de publicação. Revalidar a instalação no Windows e o fluxo autenticado antes de integrar as branches.

## Limitações de validação

A CI confirma builds, sidecar, testes de API/Range, testes desktop e instalação/remoção de instaladores. O smoke do aplicativo instalado não verifica que o WebView concluiu o bootstrap de sessão nem que pixels/áudio de um vídeo sintético foram efetivamente reproduzidos. Essa validação gráfica real permanece pendente; não se declara reprodução no WebView como verificada.
