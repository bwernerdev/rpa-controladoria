"""Base comum das abas (v1.14.0): o que a SNAC0234 (o proprio App) e a SNAC0236 (Pagina0236) faziam igual, cada uma
com a sua copia. Cada aba define `TELA` (nome nas falhas registradas), `CHAVE_CONSOLE` (preferencia dos Detalhes no
config.json) e `raiz` (a janela Tk: o App e a raiz dele mesmo) e tem `fila`, `saida`, `caixa_saida`, `b_console`,
`status`, `historico`, `console_aberto`, `dica`, `status_atual`, `execucao`, `registros`, `iids`, `estados`, `filtro`
e o `_tratar(item)` das mensagens do robo. Para o inicio e o fim da execucao: `_iniciar_robo` e `_fechar_execucao`."""
import queue
import threading
import tkinter as tk
from tkinter import ttk
from types import SimpleNamespace

import visual
from core import VK_F8, VK_F9, atalhos_globais, registrar_falha_tela
from visual import COR, esp, fonte, px

# o robo procura a janela do Citrix por este trecho do titulo; render = espera maxima (s) pela tela do SRP depois de
# uma tecla; espera = contagem (s) antes de digitar, para o usuario clicar no campo
JANELA_SRP = "Desktop Viewer"
RENDER = 4.0
ESPERA = 5


class Pagina:
    TELA = ""
    CHAVE_CONSOLE = ""
    UNIDADE = ""  # "linha"/"nota": o que o F9 espera terminar
    raiz = None
    FILTROS = ()  # (chave, titulo, estados que o filtro mostra; None = todas)

    # ---------- fila do robo ----------
    def _drenar(self):
        """Trata as mensagens da thread do robo. Cada mensagem tem o seu try e o reagendamento fica no finally (ate a
        v1.13.4 uma excecao aqui parava o laco de vez, ou descartava a mensagem do fim e a aba ficava ocupada)."""
        try:
            while True:
                try:
                    item = self.fila.get_nowait()
                except queue.Empty:
                    break
                try:
                    self._tratar(item)
                except Exception:
                    registrar_falha_tela(f"mensagem da {self.TELA}: {item!r}"[:300])
        finally:
            self.raiz.after(100, self._drenar)

    def _tratar(self, item):
        """Mensagem da fila: texto (vai para os Detalhes) ou evento com nome, (nome, *dados), tratado por
        `_ao_<nome>(*dados)`: 'estado' (linha, estado), 'fim', 'parar'/'pausa' (F8/F9) e os proprios de cada aba.
        Evento desconhecido = AttributeError, registrado pelo `_drenar` (o laco segue)."""
        if isinstance(item, str):
            self.escrever(item)
            return
        nome, *dados = item
        getattr(self, f"_ao_{nome}")(*dados)

    def _ao_estado(self, linha, nome):
        self._estado(linha, nome)

    def _avisar_estado(self, linha, nome):
        """Callback `estado` do executar (roda na thread do robo): vira o evento 'estado' na fila."""
        self.fila.put(("estado", linha, nome))

    def _ao_parar(self):
        """F8 durante a execucao."""
        if self.ocupado:
            self.escrever("F8: parando.")
            self.parar.set()

    def _ao_pausa(self):
        """F9 durante a execucao: pausa ao fim da linha/nota atual ou, na pausa, continua."""
        if not self.ocupado:
            return
        if self.pausado:
            self.continuar()
        elif not self.pausar.is_set():
            self.pausar.set()
            self.escrever(f"F9: o robô pausa ao terminar a {self.UNIDADE} atual.")
            self._status(f"Pausando ao fim da {self.UNIDADE}…", "aviso")

    # ---------- inicio e fim da execucao ----------
    def _iniciar_robo(self, alvo, args, texto_contagem):
        """F8/F9, contagem no status e a thread do robo. A contagem vem depois das mensagens: escritas depois dela,
        trocavam o status e a paravam (acontecia na SNAC0236)."""
        self.parar.clear()
        self.retomar.clear()
        self.pausar.clear()
        self.soltar_atalhos, falhas = atalhos_globais({VK_F9: lambda: self.fila.put(("pausa",)),
                                                       VK_F8: lambda: self.fila.put(("parar",))})
        self.escrever("Aviso: F8/F9 já estão em uso por outro programa; use os botões ou o mouse no canto." if falhas
                      else f"Atalhos: F9 pausa ao fim da {self.UNIDADE} (e continua), F8 para.")
        self.raiz.contagem(self, texto_contagem)
        self.thread = threading.Thread(target=alvo, args=args, daemon=True)
        self.thread.start()

    def _ao_fim(self):
        if self.soltar_atalhos:
            self.soltar_atalhos()
            self.soltar_atalhos = None
        self.ocupado = self.pausado = False
        self.pausar.clear()
        visual.piscar_barra(self.raiz)
        self._fechar_execucao()
        if self.raiz.atualizacao_pendente:  # achada durante o preenchimento (das duas abas)
            self.raiz.after(1500, lambda: self.raiz._oferecer_atualizacao(self.raiz.atualizacao_pendente))

    def _chamar_atencao(self):
        """Pausa: o usuario costuma estar no Citrix. Som, a janela volta e o botao pisca na barra de tarefas."""
        self.raiz.bell()
        self.raiz.deiconify()
        self.raiz.lift()
        visual.piscar_barra(self.raiz)

    # ---------- faixa de pausa e andamento ----------
    def _montar_faixa(self, pai):
        """Faixa amarela da pausa (titulo, motivo, o que fazer e Continuar); quem mostra e esconde e a aba."""
        self.faixa_pausa = visual.Cartao(pai, bg=COR["aviso_fundo"], borda=COR["aviso_borda"])
        textos = tk.Frame(self.faixa_pausa, bg=COR["aviso_fundo"])
        textos.pack(side="left", fill="both", expand=True, padx=esp(4), pady=esp(3))
        self.pausa_titulo, self.pausa_motivo, self.pausa_instrucao = (
            tk.Label(textos, text="", bg=COR["aviso_fundo"], fg=COR[cor], font=letra, anchor="w", justify="left")
            for cor, letra in (("aviso", fonte("subtitulo", forte=True)), ("texto", fonte("corpo")),
                               ("suave", fonte("pequeno"))))
        self.pausa_titulo.pack(fill="x")
        self.pausa_instrucao.pack(fill="x", pady=(esp(0.5), 0))
        visual.Botao(self.faixa_pausa, text="Continuar", style="Primario.TButton", command=self.continuar).pack(
            side="right", padx=esp(4))
        textos.bind("<Configure>", lambda e: [r.configure(wraplength=max(e.width, px(200)))
                                              for r in (self.pausa_motivo, self.pausa_instrucao)])

    def _preencher_faixa(self, titulo, motivo, instrucao):
        self.pausa_titulo.configure(text=titulo)
        self.pausa_motivo.configure(text=motivo)
        self.pausa_instrucao.configure(text=instrucao[:1].upper() + instrucao[1:])
        if motivo:
            self.pausa_motivo.pack(fill="x", pady=(esp(1), 0), before=self.pausa_instrucao)
        else:
            self.pausa_motivo.pack_forget()

    def _planilha_aberta(self):
        raise NotImplementedError

    def _arrumar_andamento(self):
        """Barra so durante a execucao ou a atualizacao (parada so ocupava lugar). O status aparece com a planilha ou
        sempre que tiver texto (erros, download); sem nada, sem as margens do bloco vazio."""
        com_texto = bool(self._planilha_aberta() or self.raiz.baixando or self.status_atual[0])
        self.barra.grid() if self.execucao or self.raiz.baixando else self.barra.grid_remove()
        self.status.grid() if com_texto else self.status.grid_remove()
        self.progresso.pack_configure(pady=(esp(3), 0) if com_texto else 0)

    # ---------- filtros da tabela ----------
    def _montar_filtros(self, pai):
        """Filtros da tabela com a contagem de cada estado; filtro zerado some."""
        filtros = self.filtros = tk.Frame(pai, bg=COR["fundo"])
        self.botoes_filtro = {}
        for chave, titulo, _ in self.FILTROS:
            rotulo = tk.Label(filtros, text=titulo, bg=COR["fundo"], fg=COR["suave"], font=fonte("pequeno"), cursor="hand2",
                              padx=esp(3), pady=esp(1))
            rotulo.pack(side="left", padx=(0, esp(1)))
            rotulo.configure(takefocus=1)
            for tecla in ("<Button-1>", "<Return>", "<space>"):
                rotulo.bind(tecla, lambda _e, c=chave: self.filtrar(c))
            for evento, sim in (("<Enter>", True), ("<FocusIn>", True), ("<Leave>", False), ("<FocusOut>", False)):
                rotulo.bind(evento, lambda _e, r=rotulo, c=chave, s=sim: r.configure(
                    font=fonte("pequeno", forte=c == self.filtro) + (("underline",) if s else ())))
            self.botoes_filtro[chave] = (rotulo, titulo)
        self.filtros_visiveis = None
        return filtros

    def filtrar(self, chave):
        self.filtro = chave
        alvo = {c: estados for c, _, estados in self.FILTROS}[chave]
        posicao = 0
        for r in self.registros:
            iid = self.iids.get(r["linha"])
            if not iid:
                continue
            if alvo is None or self.estados.get(r["linha"], "pendente") in alvo:
                self.tabela.move(iid, "", posicao)
                posicao += 1
            else:
                self.tabela.detach(iid)
        self._contar_filtros()

    def _contar_filtros(self):
        visiveis = []
        for chave, _, estados in self.FILTROS:
            rotulo, titulo = self.botoes_filtro[chave]
            total = len(self.registros) if estados is None else sum(
                1 for r in self.registros if self.estados.get(r["linha"], "pendente") in estados)
            ativo = chave == self.filtro
            rotulo.configure(text=f"{titulo}  {total}", bg=COR["azul_fundo"] if ativo else COR["fundo"],
                             fg=COR["destaque"] if ativo else (COR["erro"] if chave == "erros" and total else COR["suave"]),
                             font=fonte("pequeno", forte=ativo))
            if estados is None or total or ativo:
                visiveis.append(rotulo)
        if visiveis != self.filtros_visiveis:
            self.filtros_visiveis = visiveis
            for rotulo, _ in self.botoes_filtro.values():
                rotulo.pack_forget()
            for rotulo in visiveis:
                rotulo.pack(side="left", padx=(0, esp(1)))

    def _refiltrar(self):
        """Depois de uma linha mudar de estado."""
        if self.filtro == "todas":
            self._contar_filtros()
        else:
            self.filtrar(self.filtro)

    # ---------- status e Detalhes ----------
    def _status(self, texto, cor="suave"):
        self.status_atual = (texto, cor)
        self.status.configure(text=texto, fg=COR[cor])
        self._arrumar_andamento()

    def _escrever_console(self, texto):
        """Guarda no historico e escreve nos Detalhes com a cor do tipo; devolve o tipo (erro/aviso/ok/...)."""
        self.historico.append(texto)
        tipo = visual.tipo_mensagem(texto)
        self.saida.configure(state="normal")
        self.saida.insert("end", texto + "\n", tipo or ())
        self.saida.see("end")
        self.saida.configure(state="disabled")
        return tipo

    def abrir_console(self):
        """Abre os Detalhes sem mudar a preferencia salva (o Simular e os erros abrem sozinhos)."""
        if not self.console_aberto:
            self.console_aberto = True
            self._mostrar_console()

    def alternar_console(self):
        self.console_aberto = not self.console_aberto
        self.raiz.config_usuario[self.CHAVE_CONSOLE] = self.console_aberto
        self.raiz.salvar_config()
        self._mostrar_console()

    def _mostrar_console(self):
        """Mostra ou esconde a caixa dos Detalhes logo acima de `antes_do_console` (a barra dos botoes da aba)."""
        if self.console_aberto:
            if not self.caixa_saida.winfo_manager():
                self.caixa_saida.pack(side="bottom", fill="x", before=self.antes_do_console)
            self.saida.see("end")
        else:
            self.caixa_saida.pack_forget()
        if self.console_aberto:  # "Copiar" so serve com os Detalhes abertos
            self.b_copiar.pack(side="left", padx=(esp(4), 0), after=self.b_console)
        else:
            self.b_copiar.pack_forget()
        self.b_console.configure(text="Detalhes ▾" if self.console_aberto else "Detalhes ▸")

    def copiar(self):
        self.raiz.clipboard_clear()
        self.raiz.clipboard_append("\n".join(self.historico[-2000:]))
        self._status("Detalhes copiados", "ok")

    # ---------- tabela ----------
    def _montar_tabela(self, cartao, colunas, estica=None):
        """Treeview das linhas da planilha dentro do cartao, com a barra de rolagem fina. `colunas` = (chave, titulo,
        largura em px a 96 dpi, ancora); `estica` = chave da unica coluna que estica (None = todas esticam)."""
        chaves = tuple(c[0] for c in colunas)
        tabela = ttk.Treeview(cartao, columns=chaves, show="headings", height=3)
        for chave, titulo, largura, ancora in colunas:
            tabela.heading(chave, text=titulo, anchor=ancora)
            tabela.column(chave, width=px(largura), minwidth=px(50), anchor=ancora, stretch=estica in (None, chave))
        rolagem = self.raiz._rolagem(cartao, tabela.yview)

        def rolar(inicio, fim):  # a barra so aparece quando ha o que rolar
            rolagem.set(inicio, fim)
            if float(inicio) <= 0 and float(fim) >= 1:
                rolagem.pack_forget()
            elif not rolagem.winfo_manager():
                rolagem.pack(side="right", fill="y", padx=(0, esp(1)), pady=esp(2), before=tabela)
        tabela.configure(yscrollcommand=rolar)
        # o ttk nem sempre avisa quando a tabela aparece ou cresce
        tabela.bind("<Configure>", lambda _e: tabela.after_idle(lambda: tabela.winfo_exists() and rolar(*tabela.yview())), add="+")
        rolagem.pack(side="right", fill="y", padx=(0, esp(1)), pady=esp(2))
        tabela.pack(side="left", fill="both", expand=True, padx=esp(1), pady=esp(1))  # margem: cantos redondos
        visual.marcar_foco(tabela, cartao)
        return tabela

    # ---------- dica no mouse e no teclado ----------
    def _texto_dica(self, linha, coluna=None):
        """Texto da dica da linha (None = sem dica); `coluna` ("#4") so com o mouse."""
        return None

    def _ligar_dicas(self):
        """A dica aparece com o mouse sobre a linha e tambem na linha em foco pelo teclado (setas)."""
        tabela = self.tabela
        tabela.bind("<Motion>", self._dica_do_mouse)
        for evento in ("<Leave>", "<FocusOut>"):
            tabela.bind(evento, lambda _e: self._esconder_dica(), add="+")
        tabela.bind("<FocusIn>", self._focar_tabela, add="+")
        tabela.bind("<KeyRelease>", self._dica_do_teclado)

    def _dica_do_mouse(self, evento):
        linha = self._linha_sob_o_mouse(evento)
        texto = linha and self._texto_dica(linha, self.tabela.identify_column(evento.x))
        if texto:
            self._mostrar_dica(evento, texto)
        else:
            self._esconder_dica()

    def _focar_tabela(self, _evento=None):
        """Sem linha em foco as setas do Treeview nao andam: ao entrar pelo teclado, foca a primeira."""
        linhas = self.tabela.get_children()
        if linhas and not self.tabela.focus():
            self.tabela.focus(linhas[0])
            self.tabela.selection_set(linhas[0])
        self._dica_do_teclado()

    def _dica_do_teclado(self, _evento=None):
        iid = self.tabela.focus()
        linha = next((n for n, i in self.iids.items() if i == iid), None) if iid else None
        texto = linha and self._texto_dica(linha)
        caixa = texto and self.tabela.bbox(iid)
        if not caixa:
            self._esconder_dica()
            return
        self._mostrar_dica(SimpleNamespace(x_root=self.tabela.winfo_rootx() + px(40),
                                           y_root=self.tabela.winfo_rooty() + caixa[1] + caixa[3] - 12), texto)

    # ---------- a caixa da dica ----------
    def _mostrar_dica(self, evento, texto):
        """Dica (tooltip) perto do mouse; com o mesmo texto ja aberto, so acompanha o mouse."""
        if self.dica and getattr(self.dica, "texto", None) == texto:
            self.dica.geometry(f"+{evento.x_root + 14}+{evento.y_root + 12}")
            return
        self._esconder_dica()
        self.dica = tk.Toplevel(self.raiz)
        self.dica.texto = texto
        self.dica.overrideredirect(True)
        tk.Label(self.dica, text=texto, bg=COR["texto"], fg=COR["fundo"], font=fonte("pequeno"), padx=esp(2),
                 pady=esp(1), justify="left").pack()
        self.dica.geometry(f"+{evento.x_root + 14}+{evento.y_root + 12}")

    def _esconder_dica(self):
        if getattr(self, "dica", None):
            self.dica.destroy()
            self.dica = None

    def _linha_sob_o_mouse(self, evento):
        iid = self.tabela.identify_row(evento.y)
        return next((linha for linha, i in self.iids.items() if i == iid), None) if iid else None
