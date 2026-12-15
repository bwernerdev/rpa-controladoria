"""Aba SNAC0236 (Digitacao Documento Recebimento) da janela. O estado fica neste objeto (sobrevive quando a janela e
redesenhada por tema ou monitor); `montar(pai)` refaz so os widgets. O visual comum (COR, fonte, px, esp, widgets) vem de `visual`."""
import queue
import re
import threading
import time
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, ttk

import snac0236
import visual
from core import (
    ABA_LANCADOS,
    COR_NEGOCIO,
    VERDE_CONCLUIDA,
    VERDE_SERIE_PONTO,
    VK_F8,
    VK_F9,
    atalhos_globais,
    fechar_no_excel,
    pasta_logs,
    pintar_linhas,
    qtd,
    sem_acentos,
)
from pagina import ESPERA, JANELA_SRP, RENDER, Pagina
from visual import COR, esp, fonte, px

PAUSA_TECLAS = 0.25  # s entre teclas na SNAC0236 (fixo; o passo a passo soma o `intervalo` antes de cada acao)


def casas(valor):
    """So na tela: pelo menos 2 casas, para a coluna alinhar (o robo digita o valor da planilha como esta)."""
    inteiro, _, decimais = str(valor).partition(".")
    return f"{inteiro}.{decimais.ljust(2, '0')}" if inteiro else str(valor)


class Pagina0236(Pagina):
    TELA = "SNAC0236"
    CHAVE_CONSOLE = "console_0236"
    UNIDADE = "nota"

    def __init__(self, app):
        self.app = self.raiz = app
        self.caminho, self.registros, self.notas, self.erros = None, [], [], []
        self.estados, self.historico = {}, []
        self.status_atual = ("", "suave")  # sem planilha o status fica vazio (a zona ja diz o que fazer)
        self.ocupado = self.pausado = False
        self.msg_pausa = ""  # ultima mensagem com PAUSADO (texto da faixa de pausa)
        self.fila = queue.Queue()
        self.parar, self.retomar = threading.Event(), threading.Event()
        self.pausar = threading.Event()  # F9 (v1.14.0): pausa entre uma nota integrada e a proxima
        self.soltar_atalhos = None
        self.thread = None  # thread do robo (o fechar da janela espera ela parar)
        self.iids = {}
        # passo a passo: 0,5 s entre as acoes, narradas no console (para acompanhar os testes no SRP real)
        self.passo_a_passo = tk.BooleanVar(app, value=bool(app.config_usuario.get("passo_a_passo_0236", True)))
        self.passo_a_passo.trace_add("write", lambda *_: self._gravar_passo())
        self.execucao = None  # andamento da execucao em curso, para o tempo previsto
        self.console_aberto = bool(app.config_usuario.get("console_0236", False))
        # quantas NFs lancar nesta execucao (usuario, 06/11/2026): vazio = todas as pendentes; so numeros
        self.qtd_nfs = tk.StringVar(app, value="")
        self.qtd_nfs.trace_add("write", lambda *_: self._mudou_qtd())
        # linhas das notas concluidas pintadas de verde na planilha (usuario, 06/11/2026), numa thread so
        self.fila_pintar, self.pintadas, self.avisou_excel = queue.Queue(), set(), False
        # linhas das notas lancadas com "." na Serie (janela "ja existe"; usuario, 09/11/2026): outro verde e comentario
        self.serie_ponto = set()
        self.negocio = set()  # linhas das notas com o erro "Negocio invalido" (pintadas de COR_NEGOCIO)
        self.trava_pintura = threading.Lock()  # o pintor (thread) e o Conferir/Iniciar nao gravam ao mesmo tempo
        threading.Thread(target=self._pintor, daemon=True).start()
        app.after(100, self._drenar)
        app.after(1000, self._tique)

    def _gravar_passo(self):
        self.app.config_usuario["passo_a_passo_0236"] = self.passo_a_passo.get()
        self.app.salvar_config()

    # ---------- montagem ----------
    def montar(self, pai):
        self.zona = visual.Cartao(pai)
        self.zona.pack(fill="x")
        if visual.DND_FILES:
            self.zona.drop_target_register(visual.DND_FILES)
            self.zona.dnd_bind("<<Drop>>", self.app._soltou)

        # faixa de pausa (usuario, 10/11/2026: igual a da SNAC0234; antes a pausa era so o texto amarelo do status,
        # facil de passar batido): nota, motivo, o que fazer e o Continuar. Aparece so na pausa (`_mostrar_pausa`)
        self.faixa_pausa = visual.Cartao(pai, bg=COR["aviso_fundo"], borda=COR["aviso_borda"])
        textos = tk.Frame(self.faixa_pausa, bg=COR["aviso_fundo"])
        textos.pack(side="left", fill="both", expand=True, padx=esp(4), pady=esp(3))
        self.pausa_titulo = tk.Label(textos, text="", bg=COR["aviso_fundo"], fg=COR["aviso"],
                                     font=fonte("subtitulo", forte=True), anchor="w")
        self.pausa_titulo.pack(fill="x")
        self.pausa_motivo = tk.Label(textos, text="", bg=COR["aviso_fundo"], fg=COR["texto"], font=fonte("corpo"),
                                     anchor="w", justify="left")
        self.pausa_motivo.pack(fill="x", pady=(esp(1), 0))
        self.pausa_instrucao = tk.Label(textos, text="", bg=COR["aviso_fundo"], fg=COR["suave"], font=fonte("pequeno"),
                                        anchor="w", justify="left")
        self.pausa_instrucao.pack(fill="x", pady=(esp(0.5), 0))
        visual.Botao(self.faixa_pausa, text="Continuar", style="Primario.TButton", command=self.continuar).pack(
            side="right", padx=esp(4))
        textos.bind("<Configure>", lambda e: [r.configure(wraplength=max(e.width, px(200)))
                                              for r in (self.pausa_motivo, self.pausa_instrucao)])

        # console recolhivel ("Detalhes"; usuario, 09/11/2026: aberto, tirava espaco da tabela). Abre sozinho com erro
        # ou aviso (`escrever`)
        rodape = tk.Frame(pai, bg=COR["fundo"])
        rodape.pack(side="bottom", fill="x", pady=(esp(2), 0))
        self.b_console = self.app._link(rodape, "", self.alternar_console)
        self.b_console.pack(side="left")
        self.b_copiar = self.app._link(rodape, "Copiar", self.copiar)
        self.app._link(rodape, "Abrir pasta de logs", lambda: __import__("os").startfile(pasta_logs())).pack(
            side="left", padx=(esp(4), 0))
        self.app._link(rodape, "Conferir com os logs", self.conferir).pack(side="left", padx=(esp(4), 0))
        self.app._link_versao(rodape).pack(side="right")
        self.caixa_saida = self.app._cartao(pai, bg=COR["console"])
        self.saida = visual.Console(self.caixa_saida)  # rolagem propria (v1.13.4)
        self.saida.pack(fill="x", padx=esp(1), pady=esp(1))  # margem: o texto quadrado cobriria os cantos

        # barra de baixo responsiva (usuario, 06/11/2026): botoes a esquerda, Parar a direita e as opcoes (Passo a
        # passo, NFs a lancar) no meio; se nao couberem na largura (janela estreita), descem para uma linha propria.
        # So aparecem os botoes que servem agora (usuario, 09/11/2026): parado = Iniciar/Continuar da linha N e
        # Simular; executando = Continuar (so na pausa) e Parar (`_botoes`)
        barra = self.barra_baixo = self.antes_do_console = tk.Frame(pai, bg=COR["fundo"])
        barra.pack(side="bottom", fill="x", pady=(esp(3), esp(3)))
        barra.columnconfigure(2, weight=1)
        botoes = tk.Frame(barra, bg=COR["fundo"])
        botoes.grid(row=0, column=0, sticky="w")
        self.b_iniciar = visual.Botao(botoes, text="Iniciar preenchimento", style="Primario.TButton", command=self.iniciar)
        self.b_simular = visual.Botao(botoes, text="Simular", style="Secundario.TButton", command=self.simular)
        self.b_continuar = visual.Botao(botoes, text="Continuar", style="Primario.TButton",
                                      command=self.continuar)
        self.botoes_visiveis = None
        opcoes = self.opcoes_barra = tk.Frame(barra, bg=COR["fundo"])
        self.c_passo = ttk.Checkbutton(opcoes, text="Passo a passo (0,5 s entre ações)", variable=self.passo_a_passo)
        self.c_passo.pack(side="left")
        # quantidade de NFs a lancar: so digitos (ate 4); vazio = todas (escrito em cinza dentro do campo). A linha do
        # tempo previsto mostra "N de M nota(s)"
        tk.Label(opcoes, text="NFs a lançar:", bg=COR["fundo"], fg=COR["texto"], font=fonte("pequeno")).pack(
            side="left", padx=(esp(4), esp(2)))
        so_numeros = (pai.register(lambda novo: novo == "" or (novo.isdigit() and len(novo) <= 4)), "%P")
        self.e_qtd = self.app._campo(opcoes, self.qtd_nfs, largura=64, validate="key", validatecommand=so_numeros)
        self.e_qtd.pack(side="left")
        self.dica_qtd = tk.Label(opcoes, text="todas", bg=COR["cartao"], fg=COR["suave"], font=fonte("pequeno"), cursor="xterm")
        self.dica_qtd.bind("<Button-1>", lambda _e: self.e_qtd.focus_set())
        for evento in ("<FocusIn>", "<FocusOut>"):
            self.e_qtd.bind(evento, lambda _e: self._dica_qtd(), add="+")
        self.b_parar = visual.Botao(barra, text="Parar", style="Perigo.TButton", command=self.parar.set)
        embaixo = [None]

        def arrumar(_evento=None):
            largura = barra.winfo_width()
            if largura <= 1:
                return
            precisa = (botoes.winfo_reqwidth() + opcoes.winfo_reqwidth()
                       + (self.b_parar.winfo_reqwidth() if self.b_parar.winfo_manager() else 0) + 2 * px(14) + px(8))
            descer = largura < precisa
            if descer == embaixo[0]:
                return
            embaixo[0] = descer
            if descer:
                opcoes.grid(row=1, column=0, columnspan=4, sticky="w", pady=(esp(3), 0))
            else:
                opcoes.grid(row=0, column=1, sticky="w", padx=(esp(4), 0), pady=0)
            if not self.caminho:
                opcoes.grid_remove()
        opcoes.grid(row=0, column=1, sticky="w", padx=(esp(4), 0))
        barra.bind("<Configure>", arrumar)
        botoes.bind("<Configure>", arrumar)  # o Iniciar muda de texto ("Continuar da linha N") e de largura

        # andamento num bloco so (usuario, 09/11/2026): status a esquerda, tempo previsto a direita, barra embaixo
        progresso = self.progresso = tk.Frame(pai, bg=COR["fundo"])
        progresso.pack(side="bottom", fill="x", pady=(esp(3), 0))
        progresso.columnconfigure(0, weight=1)
        self.status = tk.Label(progresso, text="", bg=COR["fundo"], fg=COR["suave"], font=fonte("pequeno"), anchor="w",
                               justify="left", wraplength=px(500))
        self.status.grid(row=0, column=0, sticky="w")
        # tempo previsto (antes de iniciar e durante a execucao; `_atualizar_previsao`, a cada segundo)
        self.previsao = tk.Label(progresso, text="", bg=COR["fundo"], fg=COR["texto"], font=fonte("pequeno", forte=True),
                                 anchor="e", justify="right")
        self.barra = visual.BarraFina(progresso)
        self.barra.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(esp(2), 0))
        self.barra.grid_remove()  # aparece com a planilha (`_arrumar_andamento`)

        def quebrar(_evento=None):
            livre = progresso.winfo_width() - (self.previsao.winfo_reqwidth() + px(16)
                                               if self.previsao.winfo_manager() else 0)
            self.status.configure(wraplength=max(livre, px(200)))
        progresso.bind("<Configure>", quebrar)
        self.previsao.bind("<Configure>", quebrar)
        self._atualizar_previsao()

        # tabela: so depois de carregar a planilha; sem planilha, a area de arrastar ocupa o lugar (`_arrumar_vazia`).
        # Sem filtros (usuario, 09/11/2026): o robo para na 1a pausa ou erro, entao Pausadas/Erros nunca passam de 1;
        # a contagem de concluidas/pendentes fica no cartao da planilha (`_resumo`)
        self.cartao = self.app._cartao(pai)
        self.tabela = self._montar_tabela(self.cartao, (
            ("linha", "Linha", 56, "center"), ("nota", "Nota (chave)", 120, "w"), ("item", "Item", 100, "w"),
            ("oper", "Oper SPM", 80, "w"), ("nat_oper", "Nat Oper", 70, "w"), ("qtd", "Quantidade", 90, "e"), ("unit", "Valor Unit", 100, "e"),
            ("serie_ref", "Série NF Ref", 90, "w"), ("nf_ref", "NF Ref", 80, "w"),
            ("status", "Status", 170, "w")), estica=None)
        self.tabela.tag_configure("nota_par", background=COR["zebra"])
        self.tabela.tag_configure("nota_impar", background=COR["cartao"])
        self.tabela.tag_configure("ok", background=COR["ok_fundo"], foreground=COR["ok"])
        self.tabela.tag_configure("ok_serie", background=COR["ok_serie_fundo"], foreground=COR["ok_serie_texto"])
        self.tabela.tag_configure("erro", background=COR["erro_fundo"], foreground=COR["erro"])
        self.tabela.tag_configure("executando", background=COR["azul_fundo"], foreground=COR["texto"])
        self.tabela.tag_configure("pausado", background=COR["aviso_fundo"], foreground=COR["aviso"])
        self.dica = None
        self.tabela.bind("<Motion>", self._dica_serie)
        self.tabela.bind("<Leave>", lambda _e: self._esconder_dica())
        self._repovoar()
        self._mostrar_console()

    def _repovoar(self):
        self.iids = {}
        for indice, nota in enumerate(self.notas):
            zebra = "nota_par" if indice % 2 else "nota_impar"  # zebra por nota: os itens da mesma nota ficam juntos
            for posicao, r in enumerate(nota["itens"]):
                self.iids[r["linha"]] = self.tabela.insert("", "end", values=self._valores(nota, r, posicao),
                                                           tags=self._tags(r["linha"], zebra))
        self._pintar_zona()
        self._arrumar_vazia()
        self.barra.configure(maximum=max(len(self.registros), 1), value=self._feitas())
        self._status(*self.status_atual)
        self.saida.configure(state="normal")
        self.saida.delete("1.0", "end")
        for texto in self.historico[-200:]:
            self.saida.insert("end", texto + "\n", visual.tipo_mensagem(texto) or ())
        self.saida.see("end")
        self.saida.configure(state="disabled")
        self._botoes()
        self._atualizar_previsao()

    def _valores(self, nota, r, posicao):
        chave = f"…{nota['chave'][-6:]}" if posicao == 0 else "  ↳"
        return (r["linha"], chave, r["item"], r["oper"], r.get("nat_oper", ""), r["qtd"], casas(r["unit"]),
                r.get("serie_ref", ""), r.get("nf_ref", ""), self._texto_estado(r["linha"]))

    def _texto_estado(self, linha):
        nome = self.estados.get(linha, "pendente")
        if nome == "ok" and linha in self.serie_ponto:
            return visual.ESTADOS["ok"] + ", Série com '.'"
        if nome == "erro" and linha in self.negocio:
            return visual.ESTADOS["erro"] + ": Negócio inválido"
        return visual.ESTADOS[nome]

    def _tags(self, linha, zebra):
        nome = self.estados.get(linha, "pendente")
        # nota lancada com "." na Serie: verde mais escuro, como na planilha (usuario, 09/11/2026)
        if nome == "ok" and linha in self.serie_ponto:
            return ("ok_serie",)
        # concluida = fundo verde (usuario, 06/11/2026); a zebra so nas linhas sem fundo proprio (ela venceria)
        return (nome,) if nome in ("erro", "executando", "pausado", "ok") else (zebra, nome)

    def _zebra(self, linha):
        indice = next((i for i, n in enumerate(self.notas) if any(r["linha"] == linha for r in n["itens"])), 0)
        return "nota_par" if indice % 2 else "nota_impar"

    def _atualizar_linha(self, linha):
        iid = self.iids.get(linha)
        if iid:
            self.tabela.set(iid, "status", self._texto_estado(linha))
            self.tabela.item(iid, tags=self._tags(linha, self._zebra(linha)))

    def _arrumar_andamento(self):
        """Barra so durante a execucao ou a atualizacao (como na SNAC0234)."""
        com_texto = bool(self.caminho or self.app.baixando or self.status_atual[0])
        self.barra.grid() if self.ocupado or self.app.baixando else self.barra.grid_remove()
        self.status.grid() if com_texto else self.status.grid_remove()
        self.progresso.pack_configure(pady=(esp(3), 0) if com_texto else 0)

    def _arrumar_vazia(self):
        """Sem planilha: so a area de arrastar (grande), sem a tabela vazia. Com planilha: cartao compacto e tabela."""
        self._arrumar_andamento()
        # Passo a passo e NFs a lancar so servem com planilha
        self.opcoes_barra.grid() if self.caminho else self.opcoes_barra.grid_remove()
        if not self.caminho:
            self.cartao.pack_forget()
            self.zona.pack_configure(fill="both", expand=True)
        else:
            self.zona.pack_configure(fill="x", expand=False)
            self.cartao.pack(fill="both", expand=True, pady=(esp(3), 0))

    def _resumo(self):
        """Texto do cartao da planilha: notas, itens e, sem erros, concluidas e pendentes (contadas por nota)."""
        texto = f"{qtd(len(self.notas), 'nota', 'notas')}, {qtd(len(self.registros), 'item', 'itens')}"
        if self.erros:
            return texto + f", {qtd(len(self.erros), 'erro', 'erros')} na planilha"
        feitas = sum(1 for n in self.notas if all(self.estados.get(r["linha"]) == "ok" for r in n["itens"]))
        com_erro = sum(1 for n in self.notas if all(r["linha"] in self.negocio for r in n["itens"]))
        return texto + (f", {qtd(feitas, 'concluída', 'concluídas')}, "
                       + (f"{qtd(com_erro, 'com erro (Negócio inválido)', 'com erro (Negócio inválido)')}, " if com_erro else "")
                       + f"{qtd(len(self.notas) - feitas - com_erro, 'pendente', 'pendentes')}")

    def _atualizar_resumo(self):
        try:
            if getattr(self, "rotulo_resumo", None) and self.caminho:
                self.rotulo_resumo.configure(text=self._resumo())
        except tk.TclError:
            pass  # cartao sendo refeito

    # ---------- dica da nota com "." na Serie ----------
    def _dica_serie(self, evento):
        linha = self._linha_sob_o_mouse(evento)
        if not linha or linha not in self.serie_ponto or self.estados.get(linha) != "ok":
            self._esconder_dica()
            return
        texto = ("O SRP disse que o Documento Recebimento já existia: o robô apagou a Chave e pôs '.' no fim da Série.\n"
                 "Na planilha: verde mais escuro e comentário na CHAVE NF.")
        self._mostrar_dica(evento, texto)

    def _dica_qtd(self):
        """'todas' em cinza dentro do campo NFs a lancar, enquanto ele estiver vazio e sem o cursor."""
        try:
            vazio = not self.qtd_nfs.get() and self.app.focus_get() not in (self.e_qtd, getattr(self.e_qtd, "_entry", None))
            if vazio:
                self.dica_qtd.place(in_=self.e_qtd, relx=0.5, rely=0.5, anchor="center")
                self.dica_qtd.lift()
            else:
                self.dica_qtd.place_forget()
        except (tk.TclError, AttributeError, KeyError):
            pass

    def _pintar_zona(self):
        for filho in self.zona.winfo_children():
            filho.destroy()
        if not self.caminho:
            self._pintar_zona_vazia()
            return
        self.zona.configure(cursor="", highlightbackground=COR["borda"], highlightthickness=1)
        for evento in ("<Button-1>", "<Enter>", "<Leave>"):
            self.zona.unbind(evento)
        acoes = tk.Frame(self.zona, bg=COR["cartao"])
        acoes.pack(side="right", padx=esp(4))
        recarregar = self.app._link(acoes, "Recarregar", self.recarregar, cor="texto", bg=COR["cartao"])
        recarregar.pack(side="right")
        trocar = self.app._link(acoes, "Trocar planilha", self.escolher, cor="texto", bg=COR["cartao"])
        trocar.pack(side="right", padx=(0, esp(4)))
        self.links_planilha = (recarregar, trocar)
        textos = tk.Frame(self.zona, bg=COR["cartao"])
        textos.pack(side="left", fill="x", expand=True, padx=esp(3), pady=esp(2))
        caminho = Path(self.caminho)
        tk.Label(textos, text=visual.abreviar(caminho.name, 40), bg=COR["cartao"], fg=COR["texto"],
                 font=fonte("corpo", forte=True)).pack(side="left")
        self.rotulo_resumo = tk.Label(textos, text=self._resumo(), bg=COR["cartao"],
                                      fg=COR["erro"] if self.erros else COR["suave"], font=fonte("pequeno"))
        self.rotulo_resumo.pack(side="left", padx=(esp(3), 0))

    def _pintar_zona_vazia(self):
        """Sem planilha (usuario, 09/11/2026): a zona ocupa o lugar da tabela (`_arrumar_vazia`); desenho comum as duas
        abas em `App._zona_vazia` (borda tracejada, Escolher planilha, Abrir a ultima, colunas exigidas)."""
        self.app._zona_vazia(self.zona, "Abra a planilha da SNAC0236", snac0236.TITULOS.values(), self.escolher,
                             self.carregar, "ultima_0236")

    # ---------- planilha ----------
    def escolher(self):
        caminho = filedialog.askopenfilename(title="Planilha da SNAC0236", filetypes=[("Excel", "*.xlsx *.xlsm"), ("Todos", "*.*")])
        if caminho:
            self.carregar(caminho)

    def recarregar(self):
        if self.caminho and not self.ocupado:
            self.carregar(self.caminho)

    def carregar(self, caminho):
        if self.ocupado:
            return
        try:
            registros, notas, erros = snac0236.carregar(caminho)
        except Exception as erro:
            self.app.avisar("Não consegui ler a planilha", str(erro), tipo="erro")
            return
        self.caminho, self.registros, self.notas, self.erros, self.estados = caminho, registros, notas, erros, {}
        self.app._lembrar_planilha("ultima_0236", caminho)  # atalho "Abrir a ultima" na tela sem planilha
        self.pintadas = set()
        self.serie_ponto = {r["linha"] for r in registros if r.get("serie_ponto")}  # o verde mais escuro da planilha
        self.negocio = {r["linha"] for r in registros if r.get("negocio")}  # ja deram o erro: o robo pula
        self.estados.update(dict.fromkeys(self.negocio, "erro"))
        self.escrever(f"Planilha {Path(caminho).name}: {len(notas)} nota(s), {len(registros)} item(ns).")
        # notas ja pintadas de verde na planilha = ja feitas: o robo pula e segue pelas outras (usuario, 06/11/2026)
        verdes, partidas = [], []
        for nota in notas:
            cores = [r.get("verde") for r in nota["itens"]]
            if all(cores):
                verdes.append(nota)
                for r in nota["itens"]:
                    self.estados[r["linha"]] = "ok"
                    self.pintadas.add(r["linha"])
            elif any(cores):
                partidas.append(nota)
        if verdes:
            pendentes = [n for n in notas if n not in verdes]
            self.escrever(f"{len(verdes)} nota(s) já pintada(s) de verde na planilha: o robô pula essas"
                          + (f" e começa pela linha {pendentes[0]['itens'][0]['linha']}." if pendentes else
                             " (todas as notas)."))
        for nota in partidas:
            linhas = ", ".join(str(r["linha"]) for r in nota["itens"] if r.get("verde"))
            self.escrever(f"Aviso: a nota …{nota['chave'][-6:]} tem só parte das linhas em verde ({linhas}); "
                          "o robô digita a nota inteira. Se ela já foi integrada, pinte todas as linhas dela de verde.")
        for erro in erros[:30]:
            self.escrever(f"Erro: {erro}")
        if len(erros) > 30:
            self.escrever(f"Erro: ... e mais {len(erros) - 30}.")
        if erros:
            self._status(f"{qtd(len(erros), 'erro', 'erros')} na planilha: corrija no Excel e clique em Recarregar", "erro")
        elif not notas:
            self._status("A planilha não tem linhas preenchidas", "aviso")
        elif len(verdes) == len(notas):
            self._status("Todas as notas já estão em verde na planilha (concluídas)", "ok")
        else:
            self._status(f"Pronta: {len(notas) - len(verdes)} de {qtd(len(notas), 'nota', 'notas')} a fazer. Simular mostra as "
                         "teclas sem digitar", "suave")
        for iid in self.iids.values():
            self.tabela.delete(iid)
        self.iids = {}
        self._repovoar()
        self.tabela.yview_moveto(0)  # a tabela reaparece (tela vazia antes) e abria rolada para o fim

    # ---------- execucao ----------
    def _feitas(self):
        return sum(1 for r in self.registros if self.estados.get(r["linha"]) == "ok")

    def _pendentes(self):
        return [n for n in self.notas if any(self.estados.get(r["linha"]) != "ok" for r in n["itens"])
                and not all(r["linha"] in self.negocio for r in n["itens"])]  # com erro "Negocio invalido": pula

    def _limite_nfs(self):
        """Quantidade de NFs digitada (None = vazio ou 0 = todas)."""
        texto = self.qtd_nfs.get().strip()
        return int(texto) if texto.isdigit() and int(texto) > 0 else None

    def _lote(self):
        """Notas que o Iniciar vai lancar: as pendentes, so as primeiras `_limite_nfs` se houver numero."""
        pendentes = self._pendentes()
        limite = self._limite_nfs()
        return pendentes[:limite] if limite else pendentes

    def _mudou_qtd(self):
        try:
            self._dica_qtd()
            self._atualizar_previsao()
        except (tk.TclError, AttributeError):
            pass  # aba ainda nao montada

    def _botoes(self):
        pronto = bool(self.notas) and not self.erros and not self.ocupado and not self.app.ocupado
        pendentes = self._pendentes()
        retomar = pronto and pendentes and len(pendentes) < len(self.notas)
        self.b_iniciar.configure(state="normal" if pronto and pendentes else "disabled",
                                 text=f"Continuar da linha {pendentes[0]['itens'][0]['linha']}" if retomar else "Iniciar preenchimento")
        self.c_passo.configure(state="disabled" if self.ocupado else "normal")
        self.e_qtd.configure(state="disabled" if self.ocupado else "normal")
        # so os botoes que servem agora (usuario, 09/11/2026): sem os blocos cinza desativados
        if self.ocupado:
            visiveis = ()  # na pausa, o Continuar e o da faixa amarela
        else:
            visiveis = (self.b_iniciar, self.b_simular) if pronto else ()  # sem planilha: o botao fica na zona
        if visiveis != self.botoes_visiveis:
            self.botoes_visiveis = visiveis
            if self.ocupado:
                self.app.focus_set()  # uma tecla do robo nunca aciona um botao do app
            for botao in (self.b_iniciar, self.b_simular, self.b_continuar):
                botao.pack_forget()
            for indice, botao in enumerate(visiveis):
                botao.pack(side="left", padx=(esp(2) if indice else 0, 0))
        if self.ocupado and not self.b_parar.winfo_manager():
            self.b_parar.grid(row=0, column=3, sticky="e", padx=(esp(4), 0))
        elif not self.ocupado and self.b_parar.winfo_manager():
            self.b_parar.grid_remove()
        for link in getattr(self, "links_planilha", ()):
            if link.winfo_exists():
                link.configure(state="disabled" if self.ocupado else "normal", cursor="" if self.ocupado else "hand2")
        self._arrumar_andamento()
        self._dica_qtd()
        self._mostrar_pausa()

    def simular(self):
        for nota in self.notas:
            self.escrever(f"Nota …{nota['chave'][-6:]}: {snac0236.descrever(nota)}")
        self.abrir_console()
        self._status(f"Simulação de {qtd(len(self.notas), 'nota', 'notas')} nos Detalhes (nada foi digitado)", "suave")

    def iniciar(self):
        if not self._lote() or not self._pular_ja_integradas():
            return
        notas = self._lote()
        if not notas:
            return
        faltam = len(self._pendentes())
        itens = sum(len(n["itens"]) for n in notas)
        resto = (f" Das {faltam} pendentes, ficam {faltam - len(notas)} para depois (NFs a lançar: {len(notas)})."
                 if len(notas) < faltam else "")
        if not self.app.perguntar(
                f"Preencher {qtd(len(notas), 'nota', 'notas')} ({qtd(itens, 'item', 'itens')}) na SNAC0236?",
                f"A partir da linha {notas[0]['itens'][0]['linha']}.{resto} Tempo previsto: "
                f"{snac0236.texto_duracao(snac0236.custo_previsto(notas))}, sem contar as pausas (a previsão se ajusta "
                "depois da 1ª nota).", sim="Iniciar",
                lista=["Depois de Iniciar você terá 5 segundos para clicar no campo Chave Acesso NF-e (vazio).",
                       "O robô clica em Integrar no fim de cada nota e segue para a próxima; se algo não conferir, "
                       "ele pausa para você conferir.",
                       f"Se a planilha {Path(self.caminho).name} estiver aberta no Excel, ela será salva e fechada "
                       "(só ela)."]):
            return
        if not self._fechar_planilha_no_excel():
            return
        self._criar_aba_lancados()
        for n in notas:
            for r in n["itens"]:
                self._estado(r["linha"], "pendente")
        self.parar.clear()
        self.retomar.clear()
        self.ocupado = self.app.ocupado = True
        self.avisou_excel = False
        self.execucao = {"inicio": time.time(), "notas": notas, "feitas": 0, "gasto": 0.0, "tempo_pausado": 0.0,
                         "pausado_desde": None}
        self.app._atualizar_botoes()
        self._botoes()
        self._status("Iniciando…", "destaque")
        self.app.contagem(self, "Clique no campo Chave Acesso NF-e no SRP")
        self._atualizar_previsao()
        self.pausar.clear()
        self.soltar_atalhos, falhas = atalhos_globais({VK_F8: lambda: self.fila.put(("parar",)),
                                                       VK_F9: lambda: self.fila.put(("pausa",))})
        self.escrever("Aviso: F8/F9 já estão em uso por outro programa; use os botoes ou o mouse no canto." if falhas
                      else "Atalhos: F9 pausa ao fim da nota (e continua), F8 para.")
        intervalo = 0.5 if self.passo_a_passo.get() else 0
        if intervalo:
            self.escrever("Passo a passo ligado: 0,5 s antes de cada ação; a próxima ação aparece aqui e na linha de status.")
        self.thread = threading.Thread(target=self._rodar, args=(notas, intervalo), daemon=True)
        self.thread.start()

    def _criar_aba_lancados(self):
        """Cria a aba "Lançados" na planilha ao iniciar (usuario, 20/11/2026), se ainda nao existir: o pintor copia
        para la as linhas de cada nota integrada. Falha so avisa: o robo e a pintura de verde seguem."""
        avisos = []
        try:
            with self.trava_pintura:
                como = pintar_linhas(self.caminho, [], lancados={}, avisos=avisos)
        except Exception as erro:
            self._avisar_pintura(f"Aviso: não criei a aba {ABA_LANCADOS} na planilha ({erro}). As notas integradas "
                                 "continuam sendo pintadas de verde.")
            return
        for aviso in avisos:
            self._avisar_pintura(f"Aviso: {aviso}.")
        if como:
            self._avisar_pintura(f"Planilha: aba {ABA_LANCADOS} criada; as notas integradas são copiadas para lá"
                                 + (" (no Excel aberto, falta salvar)." if como == "excel" else "."))

    def _fechar_planilha_no_excel(self):
        """Salva e fecha no Excel SO a planilha carregada no robo (usuario, 06/11/2026): assim as notas concluidas sao
        pintadas direto no arquivo. Se ela mudou no Excel depois de carregada, recarrega e nao inicia (o usuario
        confere). Devolve False para nao iniciar."""
        try:
            fechou = fechar_no_excel(self.caminho)
        except Exception as erro:  # nao impede o preenchimento: pinta no Excel aberto
            self.escrever(f"Aviso: não salvei nem fechei a planilha no Excel ({erro}). As notas concluídas serão "
                          "pintadas no Excel aberto.")
            return True
        if not fechou:
            return True
        self.escrever(f"Planilha {Path(self.caminho).name} salva e fechada no Excel.")
        try:
            registros, _, erros = snac0236.carregar(self.caminho)
        except Exception:
            registros, erros = None, True
        if registros == self.registros and not erros:
            return True
        self.carregar(self.caminho)
        # registros com a cor: linha pintada de verde no Excel antes do Iniciar tambem conta como alteracao
        self.app.avisar("Planilha alterada", "A planilha tinha alterações no Excel, que foram salvas. Recarreguei a "
                        "planilha: confira as linhas e clique em Iniciar de novo.", tipo="aviso")
        return False

    def _rodar(self, notas, intervalo):
        try:
            snac0236.executar(notas, janela_trecho=JANELA_SRP, pausa=PAUSA_TECLAS, render=RENDER, espera=ESPERA,
                              parar=self.parar, aviso=self.fila.put, estado=self._avisar_estado, retomar=self.retomar,
                              intervalo=intervalo, pausar=self.pausar,
                              serie_ponto=lambda linhas: self.fila.put(("serie_ponto", tuple(linhas))),
                              negocio=lambda linhas: self.fila.put(("negocio", tuple(linhas))))
        finally:
            self.fila.put(("fim",))

    def continuar(self):
        if self.ocupado and self.pausado:
            self.escrever("Continuando: o robô volta ao Citrix e confere onde está o cursor.")
            self.pausado = False
            self.msg_pausa = ""
            self._botoes()
            self.retomar.set()

    # ---------- eventos da fila (Pagina._tratar) ----------
    def _ao_fim(self):
        if self.soltar_atalhos:
            self.soltar_atalhos()
            self.soltar_atalhos = None
        self.ocupado = self.pausado = False
        self.app.ocupado = False
        self.app._atualizar_botoes()
        self._fim()
        visual.piscar_barra(self.app)

    def _ao_negocio(self, linhas):
        """Nota com o erro "Negocio invalido": pinta de COR_NEGOCIO (sem copiar para a aba Lancados) e comenta na CHAVE NF."""
        self.negocio.update(linhas)
        for linha in linhas:
            self._atualizar_linha(linha)
        if self.caminho:
            texto = (f"Robô SRP ({datetime.now():%d/%m/%Y %H:%M}): o SRP deu o erro ACNC9003, NEGÓCIO INVÁLIDO "
                     "P/FILIAL/CCU, depois do Integrar.")
            self.fila_pintar.put((self.caminho, list(linhas), COR_NEGOCIO, {linhas[0]: texto}, {}))

    def _ao_serie_ponto(self, linhas):
        self.serie_ponto.update(linhas)
        for linha in linhas:
            self._atualizar_linha(linha)

    # ---------- tempo previsto ----------
    def _tique(self):
        try:
            self._atualizar_previsao()
        except (tk.TclError, AttributeError):
            pass  # widgets sendo refeitos (tema/monitor) ou a aba ainda nao montada
        finally:
            self.app.after(1000, self._tique)

    def _tempo_util(self, agora=None):
        """Segundos desde o Iniciar, sem o tempo pausado (a previsao nao conta o tempo parado esperando o usuario)."""
        e, agora = self.execucao, agora or time.time()
        pausado = e["tempo_pausado"] + (agora - e["pausado_desde"] if e["pausado_desde"] else 0)
        return agora - e["inicio"] - pausado

    def _contar_execucao(self, nome):
        e = self.execucao
        if not e:
            return
        agora = time.time()
        if nome == "pausado" and not e["pausado_desde"]:
            e["pausado_desde"] = agora
        elif nome != "pausado" and e["pausado_desde"]:
            e["tempo_pausado"] += agora - e["pausado_desde"]
            e["pausado_desde"] = None
        feitas = sum(1 for n in e["notas"] if all(self.estados.get(r["linha"]) == "ok" for r in n["itens"]))
        if feitas > e["feitas"]:
            e["feitas"], e["gasto"] = feitas, self._tempo_util(agora)

    def _atualizar_previsao(self):
        e = self.execucao
        if not (e and self.ocupado):
            # antes de iniciar (planilha importada sem erros): previsao das notas que faltam (usuario, 06/11/2026)
            # com "NFs a lancar" preenchido: so as primeiras N pendentes (usuario, 06/11/2026)
            pendentes = self._lote() if self.notas and not self.erros and not self.ocupado else []
            if not pendentes:
                self.previsao.grid_remove()
                return
            itens = sum(len(n["itens"]) for n in pendentes)
            faltam = len(self._pendentes())
            termino = time.strftime("%H:%M", time.localtime(time.time() + snac0236.custo_previsto(pendentes)))
            self.previsao.configure(text=f"{len(pendentes)}" + (f" de {faltam}" if len(pendentes) < faltam else "")
                                         + f" {'nota' if faltam == 1 else 'notas'}, {qtd(itens, 'item', 'itens')}, "
                                         f"{snac0236.texto_duracao(snac0236.custo_previsto(pendentes))}, término "
                                         f"~{termino} (sem pausas)")
            self._mostrar_previsao()
            return
        notas, feitas = e["notas"], e["feitas"]
        util = self._tempo_util()
        texto = f"Nota {min(feitas + 1, len(notas))} de {len(notas)}, {visual.duracao(time.time() - e['inicio'])}"
        if feitas >= len(notas):
            texto += ", terminando…"
        else:
            # previsto para as que faltam menos o que a nota atual ja levou (a contagem desce a cada segundo)
            resta = snac0236.tempo_previsto(notas[:feitas], notas[feitas:], e["gasto"]) - (util - e["gasto"])
            resta = max(resta, snac0236.SEG_NOTA * 0.1 * (len(notas) - feitas))
            termino = time.strftime("%H:%M", time.localtime(time.time() + resta))
            texto += f", faltam {snac0236.texto_duracao(resta)}, término ~{termino}"
            if e["pausado_desde"]:
                texto += "\npausado: o tempo parado não entra na conta"
            elif not feitas:
                texto += "\nestimativa inicial: se ajusta depois da 1ª nota"
        self.previsao.configure(text=texto)
        self._mostrar_previsao()

    def _mostrar_previsao(self):
        if not self.previsao.winfo_manager():
            self.previsao.grid(row=0, column=1, sticky="ne", padx=(esp(4), 0))

    def _fim(self):
        if self.execucao:
            e, self.execucao = self.execucao, None
            self.escrever(f"Tempo total: {visual.duracao(time.time() - e['inicio'])} ({e['feitas']} de "
                          f"{len(e['notas'])} nota(s) concluída(s)).")
        self._atualizar_previsao()
        feitas, total = self._feitas(), len(self.registros)
        if total and feitas == total:
            self._status("Tudo concluído", "ok")
        elif not sem_acentos(self.status_atual[0]).startswith(("Erro", "Interrompido", "Nao iniciei")):
            self._status(f"Parado: {feitas} de {total} {'item concluído' if total == 1 else 'itens concluídos'}", "aviso")
        self._botoes()

    def _estado(self, linha, nome):
        anterior = self.estados.get(linha)
        self.estados[linha] = nome
        if nome == "pausado":
            self.pausado = True
            if anterior != "pausado":  # o usuario costuma estar no Citrix: som e o botao piscando na barra de tarefas
                self.app.bell()
                visual.piscar_barra(self.app)
        elif nome == "executando":
            self.pausado = False
        self._contar_execucao(nome)
        if nome == "ok" and self.ocupado:
            self._pintar_nota(linha)
        self._atualizar_linha(linha)
        self._atualizar_resumo()
        iid = self.iids.get(linha)
        if iid and nome in ("executando", "pausado"):
            self.tabela.see(iid)
        self.barra.configure(value=self._feitas())
        self._botoes()

    # ---------- linhas concluidas pintadas na planilha ----------
    def _pintar_nota(self, linha):
        """Nota da `linha` toda concluida: manda as linhas dela para o pintor (uma vez por nota)."""
        nota = next((n for n in self.notas if any(r["linha"] == linha for r in n["itens"])), None)
        if not nota or not self.caminho:
            return
        linhas = [r["linha"] for r in nota["itens"]]
        if all(self.estados.get(n) == "ok" for n in linhas) and not set(linhas) <= self.pintadas:
            self.pintadas.update(linhas)
            self.fila_pintar.put(self._pedido_pintura(nota))

    def _pedido_pintura(self, nota, quando=None, em=None):
        """(planilha, linhas, cor, comentarios, lancados) para o pintor. Nota com "." na Serie: verde mais escuro e
        comentario na CHAVE NF da 1a linha (usuario, 09/11/2026). `quando`: data do log em que isso aconteceu (texto);
        `em`: data e hora da integracao (datetime; sem ela, agora), que vai para a coluna LANCADO EM da aba Lançados."""
        linhas = [r["linha"] for r in nota["itens"]]
        lancados = dict.fromkeys(linhas, em or datetime.now().replace(second=0, microsecond=0))
        if not set(linhas) & self.serie_ponto:
            return self.caminho, linhas, VERDE_CONCLUIDA, {}, lancados
        texto = (f"Robô SRP ({quando or f'{datetime.now():%d/%m/%Y %H:%M}'}): o SRP disse que o Documento "
                 "Recebimento já existia; o robô apagou a Chave e pôs '.' no fim da Série.")
        return self.caminho, linhas, VERDE_SERIE_PONTO, {linhas[0]: texto}, lancados

    def _pintor(self):
        """Thread unica: uma gravacao da planilha por vez; junta as notas que terminaram enquanto pintava."""
        while True:
            pedidos = [self.fila_pintar.get()]
            while True:
                try:
                    pedidos.append(self.fila_pintar.get_nowait())
                except queue.Empty:
                    break
            try:
                self._pintar(pedidos)
            finally:
                for _ in pedidos:  # o fechar da janela espera a fila zerar (unfinished_tasks)
                    self.fila_pintar.task_done()

    def _pintar(self, pedidos):
        """Grava os pedidos (planilha, linhas, cor, comentarios, lancados), juntando os da mesma planilha e cor."""
        with self.trava_pintura:
            self._gravar_pedidos(pedidos)

    def _gravar_pedidos(self, pedidos):
        juntos = {}  # (planilha, cor) -> (linhas, comentarios, lancados)
        for caminho, linhas, cor, comentarios, lancados in pedidos:
            grupo = juntos.setdefault((caminho, cor), ([], {}, {}))
            grupo[0].extend(linhas)
            grupo[1].update(comentarios)
            grupo[2].update(lancados)
        for (caminho, cor), (linhas, comentarios, lancados) in juntos.items():
            lista = ", ".join(str(n) for n in sorted(linhas))
            serie = " (verde mais escuro e comentário na CHAVE NF: '.' na Série)" if cor == VERDE_SERIE_PONTO else ""
            tom = "vermelho (Negócio inválido)" if cor == COR_NEGOCIO else "verde"
            avisos = []
            try:
                como = pintar_linhas(caminho, linhas, cor, comentarios, lancados, avisos)
            except Exception as erro:  # pintar nunca para o robo
                self._avisar_pintura(f"Aviso: não pintei de {tom} a(s) linha(s) {lista} na planilha "
                                     f"{Path(caminho).name} ({erro}).")
                continue
            if como == "excel" and not self.avisou_excel:
                self.avisou_excel = True
                self._avisar_pintura("Aviso: a planilha está aberta no Excel: pinto as linhas concluídas lá; salve "
                                     "a planilha no Excel para manter as cores.")
            if caminho == self.caminho:  # a planilha carregada passa a ter essas linhas verdes (o Iniciar compara)
                for r in self.registros:
                    if r["linha"] in linhas:
                        r["verde"] = cor != COR_NEGOCIO
                        r["negocio"] = cor == COR_NEGOCIO
                        r["serie_ponto"] = cor == VERDE_SERIE_PONTO
            for aviso in avisos:
                self._avisar_pintura(f"Aviso: {aviso}.")
            copiadas = f" e copiada(s) para a aba {ABA_LANCADOS}" if not avisos and cor != COR_NEGOCIO else ""
            self._avisar_pintura(f"  Planilha: linha(s) {lista} pintada(s) de {tom}{serie}{copiadas}"
                                 + (" (no Excel aberto, falta salvar)" if como == "excel" else " (arquivo gravado)"))

    def _avisar_pintura(self, texto):
        """Mensagem da pintura no console e no log da execucao (usuario, 09/11/2026: antes so ia para o console)."""
        self.fila.put(texto)
        snac0236.registrar_no_log("  pintura: " + texto.strip())

    # ---------- conferir a planilha com os logs (usuario, 09/11/2026) ----------
    def _ler_conferencia(self):
        """(notas da planilha relidas, com a cor atual de cada linha; resultado de conferir_com_logs; logs) ou None."""
        try:
            _, notas, _ = snac0236.carregar(self.caminho)
            logs = snac0236.notas_nos_logs(pasta_logs())
        except Exception as erro:
            self.app.avisar("Não consegui ler a planilha ou os logs", str(erro), tipo="erro")
            return None
        return notas, snac0236.conferir_com_logs(notas, logs), logs

    def _linhas(self, nota):
        linhas = [r["linha"] for r in nota["itens"]]
        return str(linhas[0]) if len(linhas) == 1 else f"{linhas[0]}-{linhas[-1]}"

    def _pintar_lancadas(self, notas, logs):
        """Pinta na hora (nao pelo pintor: o Iniciar confere a planilha logo depois) as notas que o robo integrou e que
        nao estao verdes, e marca como concluidas no app."""
        pedidos = []
        for nota in notas:
            info = logs.get(nota["chave"][-6:], {})
            linhas = [r["linha"] for r in nota["itens"]]
            if info.get("serie_ponto"):
                self.serie_ponto.update(linhas)
            for linha in linhas:
                self._estado(linha, "ok")
            self.pintadas.update(linhas)
            pedidos.append(self._pedido_pintura(nota, f"log de {info.get('quando', '?')}", info.get("em")))
        self._pintar(pedidos)

    def conferir(self):
        """Confere a planilha carregada com os logs da SNAC0236 (ultimos 30 dias) e mostra no console: notas lancadas
        e nao pintadas (oferece pintar), verdes sem o 'Integrado com Sucesso' nos logs, verdes fora dos logs e as
        lancadas com '.' na Serie."""
        if not self.caminho:
            self.app.avisar("Conferir com os logs", "Carregue a planilha da SNAC0236 primeiro.")
            return
        if self.ocupado:
            return
        lido = self._ler_conferencia()
        if not lido:
            return
        _notas, achado, logs = lido
        nome = Path(self.caminho).name
        self.escrever(f"Conferência de {nome} com os logs ({len(logs)} nota(s) nos logs dos últimos 30 dias; os logs "
                      "guardam só os 6 últimos dígitos da chave):")

        def lista(notas_, extra=lambda n: ""):
            return "; ".join(f"linha {self._linhas(n)} (…{n['chave'][-6:]}{extra(n)})" for n in notas_)

        quando = lambda n: f", {logs[n['chave'][-6:]]['quando']}"  # noqa: E731
        nao = achado["nao_pintadas"]
        self.escrever(f"Aviso: {len(nao)} nota(s) integrada(s) pelo robô e sem verde na planilha: {lista(nao, quando)}."
                      if nao else "  Nenhuma nota integrada pelo robô ficou sem verde.")
        sem = achado["sem_confirmacao"]
        if sem:
            motivo = lambda n: (", terminada à mão" if logs[n['chave'][-6:]]["a_mao"]  # noqa: E731
                                else ", sem 'Integrado com Sucesso'")
            self.escrever(f"Aviso: {len(sem)} nota(s) verde(s) sem a confirmação do SRP nos logs (confira no SRP): "
                          f"{lista(sem, motivo)}.")
        fora = achado["fora_dos_logs"]
        if fora:
            self.escrever(f"  {len(fora)} nota(s) verde(s) que não aparecem nos logs (pintadas à mão ou lançadas há "
                          f"mais de 30 dias): {lista(fora)}.")
        serie = achado["serie_ponto"]
        if serie:
            self.escrever(f"  {len(serie)} nota(s) lançada(s) com '.' na Série (o SRP disse que já existia): "
                          f"{lista(serie, quando)}.")
        if not (nao or sem):
            self._status(f"Conferência: a planilha bate com os logs ({nome})", "ok")
            return
        self._status(f"Conferência: {len(nao)} sem verde, {len(sem)} sem confirmação (veja os detalhes)", "aviso")
        if nao and self.app.perguntar(
                "Pintar de verde agora?", f"{qtd(len(nao), 'nota foi integrada', 'notas foram integradas')} pelo robô (o "
                f"SRP disse 'Integrado com Sucesso') e {'não está verde' if len(nao) == 1 else 'não estão verdes'} na "
                "planilha:", sim="Pintar de verde", nao="Agora não",
                lista=[f"linha {self._linhas(n)}  (…{n['chave'][-6:]})" for n in nao], titulo_janela="Conferir com os logs"):
            self._pintar_lancadas([n for n in self.notas if n["chave"] in {x["chave"] for x in nao}], logs)
            self._status(f"{qtd(len(nao), 'nota pintada', 'notas pintadas')} de verde (veja os detalhes)", "ok")

    def _pular_ja_integradas(self):
        """Antes do Iniciar: notas do lote que os logs dizem integradas com sucesso (e nao estao verdes). Lancar de
        novo daria a janela "ja existe" e o robo poria '.' na Serie, duplicando o documento. Pergunta: pintar e pular
        (Sim), lancar assim mesmo (Nao) ou cancelar. Devolve False para nao iniciar."""
        try:
            logs = snac0236.notas_nos_logs(pasta_logs())
        except Exception:
            return True
        lote = self._lote()
        ja = [n for n in lote if logs.get(n["chave"][-6:], {}).get("sucesso")]
        if not ja:
            return True
        resposta = visual.dialogo(
            self.app, "Notas já integradas",
            f"Segundo os logs, {qtd(len(ja), 'nota deste lote já foi integrada', 'notas deste lote já foram integradas')} "
            "pelo robô (o SRP disse 'Integrado com Sucesso'), mas não estão verdes na planilha. Lançar de novo faria o "
            "SRP dizer que o documento já existe e o robô poria '.' na Série (documento duplicado).",
            [("Cancelar", None, "Secundario.TButton"), ("Lançar assim mesmo", False, "Perigo.TButton"),
             ("Pintar de verde e pular", True, "Primario.TButton")], tipo="aviso", padrao=2, cancelar=None,
            lista=[f"linha {self._linhas(n)}  (…{n['chave'][-6:]}, {logs[n['chave'][-6:]]['quando']})" for n in ja])
        if resposta is None:
            return False
        if resposta:
            self.escrever(f"Aviso: {len(ja)} nota(s) já integrada(s) segundo os logs: pintadas de verde e puladas "
                          f"(linhas {', '.join(self._linhas(n) for n in ja)}).")
            self._pintar_lancadas(ja, logs)
        return True

    # ---------- mensagens ----------
    def escrever(self, texto):
        tipo = self._escrever_console(texto)
        if tipo in ("erro", "aviso") and not self.console_aberto:  # erro e aviso nao ficam escondidos
            self.console_aberto = True
            self._mostrar_console()
        if self.ocupado and not texto.startswith("  "):
            cor = "erro" if tipo == "erro" else "aviso" if "PAUSADO" in texto or tipo == "aviso" else "destaque"
            self._status(texto if len(texto) < 220 else texto[:217] + "…", cor)
            if "PAUSADO" in texto:  # o texto inteiro vai na faixa de pausa; o status so diz o estado
                self.msg_pausa = texto
                self._status("Pausado: o robô espera você clicar em Continuar", "aviso")
                self._mostrar_pausa()

    def _mostrar_pausa(self):
        """Faixa amarela entre a planilha e a tabela enquanto o robo estiver pausado. O texto vem da mensagem com
        PAUSADO: 'Nota ...123456 (linha 6): motivo. PAUSADO: o que fazer.' -> titulo, motivo e instrucao."""
        try:
            if not (self.ocupado and self.pausado):
                self.faixa_pausa.pack_forget()
                return
            antes, _, depois = self.msg_pausa.partition("PAUSADO")
            nota = re.match(r"\s*(.*?\(linha \d+\))\s*:\s*(.*)", antes, re.S)
            titulo = "Pausado" + (f": {nota.group(1)}" if nota else "")
            motivo = (nota.group(2) if nota else antes).strip().rstrip(".").strip()
            instrucao = depois.lstrip(".: ").strip() or "Resolva no SRP e clique em Continuar."
            self.pausa_titulo.configure(text=titulo.replace("...", "…"))
            self.pausa_motivo.configure(text=motivo[:1].upper() + motivo[1:])
            self.pausa_instrucao.configure(text=instrucao[:1].upper() + instrucao[1:])
            if motivo:
                self.pausa_motivo.pack(fill="x", pady=(esp(1), 0), before=self.pausa_instrucao)
            else:
                self.pausa_motivo.pack_forget()
            if not self.faixa_pausa.winfo_manager():
                self.faixa_pausa.pack(fill="x", pady=(esp(3), 0), after=self.zona)
        except (tk.TclError, AttributeError):
            pass  # aba ainda nao montada
