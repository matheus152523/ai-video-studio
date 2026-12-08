# Inventário preliminar de licenças de terceiros

Este documento registra dependências diretas declaradas nos manifests atuais. É uma triagem para desenvolvimento, não uma aprovação jurídica do pacote distribuído. As versões declaradas são faixas e algumas dependências são opcionais ou usadas apenas no build/teste. Consulte o SBOM CycloneDX do commit de release para conferir os componentes resolvidos, as licenças e as notices efetivamente distribuídas.

| Componente direto | Uso | Licença upstream identificada | Observação |
|---|---|---|---|
| Tauri, tauri-plugin-shell, tauri-build | Shell e integração desktop | Apache-2.0 OR MIT | Confirmar licença das versões de cada crate resolvida. |
| @tauri-apps/api, @tauri-apps/plugin-shell, @tauri-apps/cli | API e build do desktop | MIT OR Apache-2.0 | Preservar notices aplicáveis. |
| React / React DOM | Interface | MIT | Preservar avisos na redistribuição. |
| TypeScript | Compilação | Apache-2.0 | Preservar avisos. |
| Vite / @vitejs/plugin-react | Build da interface | MIT | Conferir dependências transitivas no SBOM. |
| @types/react / @types/react-dom | Tipos de desenvolvimento | MIT | Ferramentas de build. |
| @wdio/cli, @wdio/local-runner, @wdio/mocha-framework, @wdio/spec-reporter | Testes E2E de desenvolvimento | MIT | Dependências isoladas e auditadas em `apps/desktop/e2e`; não são incluídas no aplicativo distribuído. |
| tauri-driver, msedgedriver-tool | Ponte WebDriver e resolvedor de EdgeDriver instalados pelo Cargo para E2E | Apache-2.0 OR MIT | Ferramentas de teste; não são incluídas no aplicativo distribuído. |
| FastAPI | API local | MIT | Starlette e Pydantic têm licenças próprias e entram no SBOM. |
| Uvicorn | Servidor local | BSD-3-Clause | Conferir extras e dependências da plataforma. |
| python-multipart | Recebimento de arquivos | Apache-2.0 | Preservar aviso e texto de licença. |
| psutil | Diagnóstico de recursos | BSD-3-Clause | Preservar aviso e condições. |
| faster-whisper | Transcrição opcional | MIT | Não cobre licenças dos pesos. |
| CTranslate2 | Runtime de faster-whisper | MIT | Conferir dependências nativas e wheels. |
| PyInstaller | Build do sidecar | GPL-2.0-or-later, com Bootloader Exception | Confirmar termos da exceção e do artefato distribuído. |
| setuptools | Backend de build Python | MIT | Ferramenta de build. |
| httpx / pytest | Testes da API | BSD-3-Clause / MIT | Dependências de desenvolvimento. |
| Python / biblioteca padrão | Runtime do sidecar e sqlite3 | PSF-2.0 / Python Software Foundation License | Revisar termos do runtime incluído no bundle. |
| SQLite engine | Banco local usado pelo módulo sqlite3 | Domínio público | Separar os termos do engine dos termos do runtime Python. |

## Componentes não empacotados

- FFmpeg e ffprobe são dependências do sistema. Os termos dependem da configuração compilada, dos codecs e das bibliotecas da instalação do usuário.
- O EdgeDriver é obtido diretamente da Microsoft para testes Windows e não é empacotado no aplicativo; consulte os termos upstream antes de redistribuí-lo.
- Os pesos de Whisper não vêm no repositório nem no aplicativo. Cada modelo requer análise própria de licença, origem, checksum, tamanho e restrições.
- Fontes, ícones, vídeos de teste, drivers e codecs devem entrar no inventário antes de serem incluídos ou redistribuídos.

## Referências upstream

- [Compatibilidade de licenças GNU](https://www.gnu.org/licenses/license-compatibility.html)
- [React LICENSE](https://github.com/react/react/blob/main/LICENSE)
- [Tauri Cargo.toml](https://github.com/tauri-apps/tauri/blob/dev/Cargo.toml)
- [python-multipart LICENSE](https://github.com/Kludex/python-multipart/blob/main/LICENSE.txt)
- [FastAPI LICENSE](https://github.com/fastapi/fastapi/blob/master/LICENSE)
- [psutil LICENSE](https://github.com/giampaolo/psutil/blob/master/LICENSE)
- [faster-whisper LICENSE](https://github.com/SYSTRAN/faster-whisper/blob/master/LICENSE)
- [CTranslate2 LICENSE](https://github.com/OpenNMT/CTranslate2/blob/master/LICENSE)
- [PyInstaller COPYING](https://github.com/pyinstaller/pyinstaller/blob/develop/COPYING.txt)

O SBOM gera o retrato de dependências resolvidas por build. Antes de aprovar um release, conferir cada licença e notice no SBOM, no artefato e no método de distribuição real; a presença no inventário não significa aprovação automática.
