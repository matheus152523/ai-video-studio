# Inventário preliminar de licenças de terceiros

Este documento registra as dependências diretas declaradas no estado atual dos manifests. É uma triagem para desenvolvimento, não uma aprovação jurídica do pacote distribuído. As faixas declaradas não fixam todas as versões; consulte o SBOM CycloneDX de cada build e confirme a licença do artefato exato e suas dependências transitivas antes de publicar.

| Componente direto | Uso declarado | Licença upstream identificada | Observação |
|---|---|---|---|
| Tauri 2 / plugins Tauri | Shell desktop e integração shell | Apache-2.0 OR MIT | Preservar notices das crates efetivamente resolvidas. |
| React / React DOM | Interface desktop | MIT | Preservar notices na redistribuição. |
| TypeScript | Compilação da interface | Apache-2.0 | Preservar texto e notices aplicáveis. |
| Vite / plugin React | Build da interface | MIT | Confirmar versões e dependências transitivas no lock/SBOM. |
| FastAPI | API local | MIT | Starlette, Pydantic e dependências precisam de revisão própria. |
| psutil | Diagnóstico de memória e disco | BSD-3-Clause | Preservar aviso e condições de redistribuição. |
| faster-whisper | Transcrição opcional local | MIT | Não cobre licenças dos pesos/modelos baixados à parte. |
| CTranslate2 | Runtime usado por faster-whisper | MIT | Confirmar dependências nativas e wheels da plataforma. |
| PyInstaller | Build do sidecar | GPL-2.0-or-later, com Bootloader Exception | Revisar a exceção e o modo de empacotamento do executável distribuído. |
| SQLite | Banco local via biblioteca padrão Python | Domínio público | Verificar a biblioteca fornecida em cada runtime/plataforma. |

## Componentes fora do inventário de dependências empacotadas

- FFmpeg e ffprobe são dependências do sistema, não vêm nos instaladores deste projeto. As obrigações dependem da configuração compilada, codecs e bibliotecas presentes na instalação do usuário.
- Pesos de Whisper não vêm no repositório nem no aplicativo. Cada modelo exige análise independente de licença, origem, checksum, tamanho e condições de uso.
- Fontes, ícones, vídeos de teste, drivers e codecs devem ser adicionados a este inventário antes de distribuição quando forem incluídos ou redistribuídos.

## Referências upstream

- [Compatibilidade de licenças GNU](https://www.gnu.org/licenses/license-compatibility.html)
- [React LICENSE](https://github.com/react/react/blob/main/LICENSE)
- [Tauri Cargo.toml](https://github.com/tauri-apps/tauri/blob/dev/Cargo.toml)
- [FastAPI LICENSE](https://github.com/fastapi/fastapi/blob/master/LICENSE)
- [psutil LICENSE](https://github.com/giampaolo/psutil/blob/master/LICENSE)
- [faster-whisper LICENSE](https://github.com/SYSTRAN/faster-whisper/blob/master/LICENSE)
- [CTranslate2 LICENSE](https://github.com/OpenNMT/CTranslate2/blob/master/LICENSE)
- [PyInstaller COPYING](https://github.com/pyinstaller/pyinstaller/blob/develop/COPYING.txt)

O workflow SBOM fornece um retrato de dependências resolvidas por build. Uma aprovação de release exige verificar esse inventário contra os avisos/licenças correspondentes e publicar as notices aplicáveis.
