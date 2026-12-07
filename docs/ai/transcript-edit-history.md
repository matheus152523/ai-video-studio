# Histórico local de edição da transcrição

Cada correção salva em uma frase cria uma revisão local persistida no banco SQLite do AI Video Studio. Os botões **Desfazer** e **Refazer** ficam disponíveis por segmento e continuam funcionando após reiniciar a aplicação.

Se você desfizer uma alteração e salvar um texto diferente, as revisões futuras daquele segmento são removidas e começa um novo ramo. O restante da transcrição não é afetado.

Editar, desfazer ou refazer altera o texto do segmento e limpa seus timestamps por palavra, pois esses tempos deixam de corresponder ao texto. Os limites de início e fim do segmento permanecem. Faça uma nova transcrição local para gerar novamente os timestamps por palavra.

Os backups ZIP de projeto incluem o histórico e a posição atual de cada segmento editado. Restaurar um backup cria um projeto novo e reassocia as revisões às novas transcrições. Backups antigos sem histórico continuam válidos.

O histórico não envia transcrições para serviços externos. Ele é removido junto com a transcrição ou projeto correspondente.

## Remover uma fala da montagem

A ação **Remover frase da sequência** usa os timestamps do segmento selecionado. Se houver itens da montagem do mesmo vídeo que cruzam esse segmento, cada item é dividido em intervalos anteriores e posteriores à fala. Quando nenhum item da fila cruza o segmento, a ação usa o intervalo atual do rascunho: duas partes válidas entram na fila de montagem; se restar apenas uma parte, ela atualiza o corte individual. Se a frase cobrir todo o intervalo, a ação pede um intervalo maior em vez de criar uma saída vazia.

O corte é não destrutivo: só muda o rascunho local ou a fila da montagem. A mídia original fica intacta e o usuário pode alterar os limites ou remover itens da fila antes de exportar. A remoção usa timestamps de segmento; não tenta inferir pausas ou remover respirações dentro da frase.

## Dividir um corte na posição atual

No player local, posicione a reprodução dentro do intervalo selecionado e use **Dividir no playhead e adicionar à sequência**. O editor cria dois itens consecutivos na fila, mantendo as opções de enquadramento, legendas e áudio. Cada parte pode então ser reordenada ou removida antes da montagem. A divisão não altera a fonte; posições que deixariam menos de 0,05 s em qualquer parte são recusadas.
