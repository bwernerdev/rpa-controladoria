# Design: bancada de lançamento
- Plana e densa, grade contábil. Valores em `src/visual.py` (`PALETAS`, `TIPO`).
- Cor: neutros + verde-petróleo (#0F5E63 claro, #5FB8B0 escuro) só em botão principal, aba ativa, progresso e foco.
- Links em cinza, sublinhado no mouse e no foco. Estado sempre com palavra, não só cor.
- Tipo: Segoe UI 9/10/11/13 pt (dígitos já alinham); Consolas só no console.
- Raios: botão e campo 3 px, cartão 4 px. Linha da grade 24 px, cabeçalho com fundo.
- Contraste: texto 4,5:1, borda de controle 3:1. Tudo clicável aceita teclado e mostra foco.
- Não usar: borda tracejada, ícone decorativo, cadeias de "·", filtro zerado, barra parada.
- Cores novas: nunca dentro das faixas de `core.CORES` (o robô lê a tela por cor).
