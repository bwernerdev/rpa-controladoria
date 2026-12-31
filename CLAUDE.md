# RPA — robo do SRP
Preenche o formulario "Item Requisicao Suprimento Snac" do SRP com as linhas de uma planilha Excel. Idioma da UI, logs e commits: pt-BR.

## Contexto que importa
- O SRP roda dentro do **Citrix** (janela "Corporativo - Desktop Viewer"): so existe imagem, `pywinauto` NAO enxerga os campos. O robo envia teclas e le a tela por pixels.
- Campo em foco = bloco ciano puro `(0,255,255)`. Conta editavel se o novo foco comeca logo apos o C/Custo (vao < 1,5 largura); se pular para longe, a Conta esta travada e o robo vai direto para Quantidade.
- Sequencia por linha: Item, Tab, [C/Custo, Tab], [Conta, Tab], Quantidade, Tab (ja desce para a proxima linha). C/Custo e Conta podem vir travados: o foco pula o campo.
- Qual campo esta em foco: no inicio o Tesseract le o cabecalho da grade (`localizar_colunas`) e cada caixa ciano e classificada pela coluna mais proxima (`qual_coluna`). Sem cabecalho: C/Custo sempre digitado e Conta pela regra do vao (`conta_editavel`).
- Aviso do SRP (ex.: "Conta Contabil invalida ... Conta correta=8712") trava o foco: o robo PAUSA a linha (estado 'pausado'), o usuario corrige no SRP, da Tab e clica em Continuar; o robo retoma do campo onde o cursor estiver (`esperar_correcao`). Cursor no Item = linha completada a mao. Sem cabecalho ou na linha de comando: interrompe.
- Na pausa por aviso, o robo le o texto do aviso (`ler_aviso`, localizado pelo icone vermelho, 5 leituras com voto) e, se houver "Conta correta=N" do mesmo item, guarda em `aprendizado.json` (item|C/Custo -> conta); ao carregar a planilha, avisa as linhas com conta ja recusada (`contas_suspeitas`). Nada e corrigido sozinho.
- Quantidade lida diferente da planilha: pausa (Continuar) em vez de interromper; o usuario confere a linha no SRP.
- O SRP soma itens repetidos na mesma linha: a conferencia da quantidade da alarme falso nesses itens (o app avisa ao carregar).
- Planilha: cabecalho exato `Item`, `C/Custo`, `Conta`, `Quantidade`. Valores so digitaveis; zeros a esquerda preservados se a celula for texto.

## Mapa
- `src/` — codigo (ver `src/CLAUDE.md`). `tests/` — testes automatizados com SRP simulado (ver `tests/CLAUDE.md`). `planilhas/` — planilhas de trabalho (nao vao ao git, exceto `BASE PADRAO.xlsx` e `BASE PADRAO SNAC0236.xlsx`, gerada por `scripts/gerar_base_0236.py`). `logs/` — um log por execucao (ignorado: dados da empresa; `core.limpar_logs` a cada execucao: logs com mais de 2 dias vao para `arquivo-AAAAMM.zip` (`compactar_logs`), apaga o que passou de 30 dias e os prints de `telas` com mais de 7). `build/` — trabalho do PyInstaller (ignorado); `release/*.zip` (ignorado: vai como anexo no GitHub Releases; o `build.ps1` apaga os zips de versoes anteriores, e qualquer outra copia de versao antiga tambem deve ser apagada). Raiz sem exe: o app de uso fica instalado em `%LOCALAPPDATA%\Programs\RPA-SRP` e se atualiza sozinho. `progresso.json` — linhas concluidas da ultima planilha, para o app reabrir de onde parou (ignorado). `README.md` — guia para pessoas.
- `assets/` — `icone.ico` (gerado). `scripts/gerar_versao.py` — gera `build/version.txt`. `vendor/` — Tesseract portatil (versionado). `build.ps1` — gera `build\dist\RPA-SRP.exe` (icone e versao), `build\pacote\` (exe + `tesseract\`, pronto para testar) e `release\RPA-SRP-vX.Y.Z.zip` (exe + `tesseract\` + base padrao) para outra maquina. O exe sai sem os modulos que o app nao usa (`--exclude-module` no `build.ps1`: AVIF/WebP/FreeType/perfis de cor do PIL, setuptools, pydoc etc.; 26,3 -> 17,6 MB, abertura quente 2,5 -> 1,9 s em 10/11/2026); o tkinterdnd2 vai pelo hook do proprio pacote (so `win-x64-tcl9`). O exe acha o Tesseract em `vendor\tesseract` ou em `tesseract\` ao lado dele. `scripts/enxugar_dll.py` e `scripts/dlls_usadas.py` — enxugam o Tesseract (ver `vendor/CLAUDE.md`). Instalacao: o proprio exe, aberto da pasta extraida (`pode_instalar` no `core.py`, `oferecer_instalacao` no `gui.py`), copia para `%LOCALAPPDATA%\Programs\RPA-SRP` e cria o atalho; a marca "da internet" fica (SmartScreen: Mais informacoes > Executar assim mesmo). `.github/workflows/testes.yml` — roda o ruff e a suite no GitHub a cada push (`gh run list/watch`). `ruff.toml` — regras da checagem estatica (`.\.venv\Scripts\python.exe -m ruff check .`; ver `src/CLAUDE.md`). Logs e `config.json` ficam ao lado do exe. `requirements.txt` — pywinauto, openpyxl, pillow, tkinterdnd2, pyinstaller, customtkinter (versao fixa: o `Botao` e a `BarraFina` dependem dos detalhes dele).
- Teste de exe sem matar processos: `timeout 8 ./build/dist/RPA-SRP.exe` (o de `build/pacote` pergunta se instala) (saida 124 = seguiu rodando). Nao encerrar processos por nome (bloqueado e arriscado).

## Comandos (PowerShell, na pasta RPA)
- Janela: `.\.venv\Scripts\python.exe src\gui.py`
- CLI: `.\.venv\Scripts\python.exe src\preencher.py planilhas\ARQUIVO.xlsx [--dry-run] [--limite N] [--pausa S] [--render S] [--inicio LINHA]`
- Exe: `.\build.ps1`

## Regras
- Nunca digitar credenciais; sem login automatizado.
- Valida a planilha inteira antes de enviar; qualquer duvida (foco nao detectado, Conta editavel em branco, foco fora do Citrix) interrompe sem digitar.
- Abortar: botao Parar, F8 ou mouse no canto superior esquerdo da tela. F9 pausa ao fim da linha (na SNAC0236, ao fim da nota).
- `pyautogui` nao compila no Python 3.14: usar `pywinauto.keyboard`.
- Repositorio PUBLICO `github.com/bwernerdev/rpa-controladoria` (a autoatualizacao le os releases sem token). Nada da empresa vai ao git: planilhas de trabalho, `logs/` e `aprendizado.json` ficam fora (estiveram la e foram tirados do historico em 30/10/2026). Em testes e exemplos, so numeros ficticios (item 900135, C/Custo 7300, conta 8712). Cada versao (feita por mim, de ponta a ponta): subir `VERSAO`, `.\build.ps1`, escrever `scripts\notas\vX.Y.Z.md`, commit, `.\scripts\publicar.ps1` (push + release com o zip). Exe no git incharia o historico ~25 MB por build.
- `ferramentas\gh` — GitHub CLI portatil 2.103.3 (fora do git); login em `ferramentas\gh-config` (token no Gerenciador de Credenciais do Windows). Sempre com `$env:GH_CONFIG_DIR = "$PWD\ferramentas\gh-config"`. A `AppData` vista por esta sessao e isolada do terminal do usuario: nao instalar ferramentas la. Se o login expirar, o usuario roda `gh auth login --web` na aba do Terminal (eu nunca digito credenciais).
- Ignorar: `.venv/`, `__pycache__/`, `.env`, `build/`, `dist/`, `release/`, `RPA-SRP.exe`, `progresso.json`, `logs/`, `aprendizado.json`, `posicoes_0236.json`, `ferramentas/`, `planilhas/*` (menos `CLAUDE.md`, `BASE PADRAO.xlsx` e `BASE PADRAO SNAC0236.xlsx`).

- UI/frontend: sempre usar a skill `impeccable` e `UNSLOP` (ler PRODUCT.md/DESIGN.md do projeto; criar se faltar).
