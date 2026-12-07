# Histórico local de edição da transcrição

Cada correção salva em uma frase cria uma revisão local persistida no banco SQLite do AI Video Studio. Os botões **Desfazer** e **Refazer** ficam disponíveis por segmento e continuam funcionando após reiniciar a aplicação.

Se você desfizer uma alteração e salvar um texto diferente, as revisões futuras daquele segmento são removidas e começa um novo ramo. O restante da transcrição não é afetado.

Editar, desfazer ou refazer altera o texto do segmento e limpa seus timestamps por palavra, pois esses tempos deixam de corresponder ao texto. Os limites de início e fim do segmento permanecem. Faça uma nova transcrição local para gerar novamente os timestamps por palavra.

Os backups ZIP de projeto incluem o histórico e a posição atual de cada segmento editado. Restaurar um backup cria um projeto novo e reassocia as revisões às novas transcrições. Backups antigos sem histórico continuam válidos.

O histórico não envia transcrições para serviços externos. Ele é removido junto com a transcrição ou projeto correspondente.
