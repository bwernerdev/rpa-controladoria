"""SNAC0236: planilha (formatos, agrupamento por chave) e preenchimento com um SRP simulado (Enter entre campos)."""
import contextlib
import json
import pathlib
import re
import tempfile
import threading
import unittest
from datetime import datetime
from unittest import mock

from PIL import Image

import core
import simulador
import snac0236

CHAVE_A = "1" * 40 + "0001"  # chaves ficticias
CHAVE_B = "2" * 40 + "0002"
CHAVE_C, CHAVE_D = "3" * 40 + "0003", "4" * 40 + "0004"

# palavras da tela (texto, esq, topo, larg, alt), como o palavras_tela devolve
PALAVRAS = [
    ("Chave", 10, 100, 40, 12), ("Acesso", 55, 100, 45, 12), ("NF-e", 105, 100, 25, 12),
    ("Filial", 10, 130, 35, 12), ("Física:", 50, 130, 40, 12), ("Filial", 500, 130, 35, 12), ("Pagamento:", 540, 130, 70, 12),
    ("Data", 10, 160, 30, 12), ("Emissão:", 45, 160, 55, 12), ("Entrada:", 200, 160, 50, 12),
    ("Valor", 400, 190, 35, 12), ("Total", 440, 190, 35, 12), ("Documento:", 480, 190, 70, 12),
    ("Frete:", 10, 220, 40, 12), ("Série:", 650, 64, 40, 12),
    ("Integrar", 500, 300, 50, 12), ("Coleta", 600, 300, 40, 12), ("Frete", 645, 300, 35, 12),
    ("Item", 10, 370, 30, 12), ("Documento", 45, 370, 70, 12), ("Recebimento", 120, 370, 90, 12),
    ("tem", 240, 400, 30, 12), ("Descrição", 400, 400, 60, 12), ("Spm", 900, 400, 30, 12), ("Nat", 990, 385, 30, 12),
    ("Oper", 990, 400, 30, 12), ("(ltd.", 1050, 400, 40, 12), ("Fiscal", 1095, 400, 40, 12), ("Unitario", 1180, 400, 60, 12),
    ("Fiscal", 1245, 400, 40, 12),
    # Rateio (grade de tributos e botao); no simulador a tela inteira sempre devolve estas palavras
    ("Ident", 800, 560, 40, 12), ("Tributo", 800, 575, 50, 12), ("Base", 990, 575, 35, 12), ("Calculo", 1030, 575, 50, 12),
    ("Aliquota", 1100, 575, 55, 12), ("Lancamento", 1190, 575, 75, 12), ("COFINS", 150, 600, 50, 12),
    ("ALIQUOTA", 205, 600, 60, 12), ("ZERO", 270, 600, 35, 12), ("ICMS", 150, 660, 35, 12), ("TERCEIROS", 190, 660, 75, 12),
    ("Tributos", 700, 800, 55, 12), ("OK", 760, 800, 20, 12),
]
TRIBUTOS_OK = (700, 800, 780, 812)
AVISO = [(p, 300 + 60 * i, 450, 55, 12) for i, p in enumerate(
    ["Este", "documento", "possui", "frete", "com", "ICMS", "PAGO", "no", "LTCC,", "por", "isso", "foi", "alterado", "o", "Frete", "para", "CIF."])]
RESUMO = [(p, 300 + 60 * i, 480, 55, 12) for i, p in enumerate(["ae", "dos", "Tributos", "Documento", "Confirmar", "Cancelar"])]
LTCC = [(p, 300 + 60 * i, 450, 55, 12)
        for i, p in enumerate(["Informe", "o", "Centro", "de", "Custo", "e", "Conta", "Contabil", "para", "Frete", "LTCC"])] + [
    ("Frete", 1000, 470, 50, 12), ("LTCC", 1055, 470, 45, 12),  # cabecalho da grade (nao e o botao)
    ("Voltar", 430, 700, 90, 12), ("Frete", 1000, 700, 50, 12), ("LTC", 1055, 700, 45, 12)]
BOTAO_LTCC = (1000, 700, 1100, 712)
REFERENCIA = [(p, 300 + 70 * i, 450, 65, 12) for i, p in enumerate(
    ["Nota", "Fiscal", "de", "Referência", "emitida", "pelo", "Faturamento"])] + [
    ("Escolha", 300, 480, 60, 12), ("a", 365, 480, 10, 12), ("Nota", 380, 480, 35, 12), ("Fiscal", 420, 480, 45, 12),
    ("Faturamento", 470, 480, 90, 12),
    ("030", 400, 520, 30, 12), ("00765", 450, 520, 50, 12), ("0000087445", 520, 520, 90, 12), ("1", 630, 520, 10, 12),
    ("99999", 660, 520, 50, 12), ("1", 730, 520, 10, 12), ("OK", 700, 760, 20, 12)]
BOTAO_OK_REF = (700, 760, 720, 772)
# lista "Natureza de Operacao" que o SRP abre depois do Nat Oper digitado (print de 24/11/2026)
NATUREZA = [("Natureza", 260, 410, 70, 12), ("de", 335, 410, 20, 12), ("Operação", 360, 410, 70, 12),
            ("Find", 260, 450, 35, 12), ("1949%", 300, 450, 50, 12), ("Cód.", 260, 480, 35, 12), ("Descrição", 400, 480, 70, 12),
            ("1949", 260, 500, 40, 12), ("OUTRAS", 400, 500, 60, 12), ("ENTRADAS", 465, 500, 80, 12),
            ("Find", 600, 700, 35, 12), ("OK", 700, 700, 20, 12), ("Cancel", 760, 700, 50, 12)]
BOTAO_OK_NAT = (700, 700, 720, 712)
# Rateio da OPER SPM 542: so a linha 101 ICMS S/ TRANSFERENCIA (print de 24/11/2026), na altura da 1a linha (600)
PALAVRAS_542 = [p for p in PALAVRAS if p[0] not in ("COFINS", "ALIQUOTA", "ZERO", "ICMS", "TERCEIROS")] + [
    ("ICMS", 150, 600, 35, 12), ("S/", 190, 600, 15, 12), ("TRANSFERENCIA", 210, 600, 100, 12)]
# Rateio da 542 com a linha 108 DIF. ALIQUOTAS antes da 101 (print de 26/11/2026)
PALAVRAS_DIF = [p for p in PALAVRAS_542 if p[2] != 600] + [
    ("108", 110, 600, 25, 12), ("DIF.", 150, 600, 30, 12), ("ALIQUOTAS", 185, 600, 75, 12),
    ("ICMS", 150, 630, 35, 12), ("S/", 190, 630, 15, 12), ("TRANSFERENCIA", 210, 630, 100, 12)]
SUCESSO = [(p, 300 + 80 * i, 450, 75, 12) for i, p in enumerate(["Documento", "Integrado", "com", "Sucesso."])]
NEGOCIO = [(p, 300 + 90 * i, 450, 80, 12) for i, p in enumerate(["ERRO", "ACNC9003", "NEGOCIO", "INVALIDO"])]
BOTAO_AJUSTAR = (800, 700, 860, 712)
JA_EXISTE = [(p, 300 + 70 * i, 450, 65, 12) for i, p in enumerate(
    ["Documento", "Recebimento", "184598", "já", "existe,", "foi", "integrado", "no", "sistema", "em", "15/10/2010"])] + [("OK", 700, 700, 20, 12)]


def acessoria(geral, documento, diferenca):
    """Palavras da janela "Valor Calculado para Documento" (despesa acessoria), uma linha por frase; numeros ficticios."""
    linhas = [["----", "Valor", "Calculado", "para", "Documento", "----"], ["Total", "Geral.......:", geral],
              ["Total", "Documento:", documento], ["Total", "Acessoria..:", diferenca],
              ["Botão", "<Ajustar>", "para", "integrar", "este", "valor"], ["Botão", "<Cancelar>", "para", "usuário", "conferi"]]
    palavras = [(p, 300 + 65 * i, 450 + 25 * n, 60, 12) for n, linha in enumerate(linhas) for i, p in enumerate(linha)]
    return palavras + [("Cancelar", 600, 700, 70, 12), ("Ajustar", *BOTAO_AJUSTAR[:2], 60, 12)]
# janela "Forms" FRM-40815 por cima da grade de tributos ao entrar no Rateio (26/11/2026)
FRM = [(p, 300 + 130 * i, 520, 120, 12) for i, p in enumerate(
    ["FRM-40815:", "Variable", "GLOBAL.CD_EMPRESA_1", "does", "not", "exist."])] + [("OK", 1150, 560, 20, 12)]
BOTAO_OK_FRM = (1150, 560, 1170, 572)
BARRA = (250, 400, 1300, 430)  # barra de titulo azul das janelas pos-Integrar
AREA = (230, 395, 1320, 900)  # snac0236.area_dialogo da BARRA na tela 1600x900
LINHAS_TRIBUTO = {"199": 600, "198": 630, "114": 660}  # y de cada linha da grade de tributos
COLUNAS_TRIBUTO = {"ident": 800, "base": 1000, "aliquota": 1100, "lancamento": 1200}
CAIXAS = {"chave": (140, 100, 400, 112), "filial1": (100, 130, 130, 142), "filial2": (140, 130, 170, 142),
          "data": (110, 160, 170, 172), "valor_total": (560, 190, 650, 202), "frete": (60, 220, 110, 232)}
INTEGRAR = (500, 300, 550, 312)


class SRP0236:
    """Formulario como lista de campos; Enter avanca um. Campos sem nome sao os que o robo pula com Enter."""

    def __init__(self, recusar=(), integrar_volta_para_chave=True, extras_filial=0, sem_cor=(), parado=(), extras_rateio=0,
                 colunas_tributo=("ident", "base", "aliquota"), transferencia=False):  # o Lancamento nao para (SRP real)
        self.colunas_tributo = colunas_tributo  # campos de cada linha de tributo em que o Enter para
        # transferencia: grade de tributos da OPER SPM 542, so a linha 101 ICMS S/ TRANSFERENCIA (24/11/2026)
        self.linhas_tributo = {"101": 600} if transferencia else LINHAS_TRIBUTO
        self.extras_rateio = extras_rateio  # Enter a mais (alem dos 7) ate o Rateio abrir
        self.parado = set(parado)  # nomes de campo em que o Enter nao faz nada (nem aviso)
        self.sem_cor = set(sem_cor)  # indices do cabecalho cujo foco nao fica ciano (ex.: a lista Lemg)
        self.extras_filial = extras_filial  # campos a mais entre a 2a parte da filial e a Data (ex.: Filial Fiscal editavel)
        self.recusar = set(recusar)  # nomes de campo em que o Enter nao avanca (aviso)
        self.volta = integrar_volta_para_chave
        self.lock = threading.Lock()
        self.indice, self.linha_grade, self.alerta = 0, 0, False
        self.atual, self.integradas, self.reintegrou = {}, [], 0
        self.com_aviso_frete, self.aviso_frete, self.fechou_aviso = False, False, 0
        self.resumo, self.confirmou = False, 0  # "Resumo dos Tributos do Documento", depois do aviso do frete
        self.ltcc, self.sucesso, self.sucessos = False, False, 0  # janela do Frete LTCC e "Integrado com Sucesso"
        self.sem_barra, self.recorte_vazio = False, False  # barra azul nao achada / recorte sem as palavras da janela
        self.leituras, self.recortes = 0, 0
        self.cliques_chave, self.avisos_no_1o, self.enter_no_ltcc = 0, False, 0
        # janelas do 1o Integrar escondidas nas primeiras `atraso_janela` consultas da barra (SRP lento, 24/11/2026)
        self.atraso_janela, self.escondida, self.enters_escondida = 0, 0, 0
        self.muda_sem_janela, self.cor_extra = False, 0  # a tela muda sem janela antes dela aparecer (24/11/2026 15:14)
        self.ignora_cliques = False  # cliques no Item e no Ident Tributo que nao mudam o foco
        self.clique_item_passa = False  # o foco passa por outro campo antes de chegar no Item (SRP real, 04/11 19:20)
        self.cliques_item, self.cliques_ident, self.enters = 0, 0, 0
        # conteudo que o SRP ja traz no campo (Ident do ICMS TERCEIROS = 1, 05/11/2026). Chegando pelo Enter o texto vem
        # selecionado (digitar substitui); pelo clique o cursor fica no fim (digitar acrescenta).
        self.iniciais = {"t114ident": "1", "serie": "1", "natoper": "1102",  # Nat Oper que o SRP traz (ficticio)
                         "t101ident": "2", "t101base": "250.00", "t101aliquota": ".0000"}  # ICMS S/ TRANSFERENCIA
        # Tributos OK deixa o foco no Item da mesma linha (SRP real, 05/11/2026); seta para baixo vai a linha de baixo
        self.ok_desce = False  # True: o Tributos OK ja desce para o Item da linha de baixo
        self.ignora_seta = False  # seta para baixo que nao faz nada
        self.setas = 0
        # janela "Nota fiscal de referencia do faturamento" depois do 1o Integrar (SRP real, 05/11/2026)
        self.com_referencia, self.referencia, self.sem_ok_ref = False, False, False  # sem_ok_ref: OCR nao le o OK
        self.ok_referencia, self.enters_referencia = 0, 0
        self.com_negocio, self.negocio, self.negocio_ok = 0, False, 0  # erro depois do Integrar
        self.ref_no_caminho = None  # Enter depois do Frete em que abre a janela da NF de referencia (SRP real, 05/11/2026)
        self.selecionado = True
        # janela "Valor Calculado para Documento" logo depois do 1o Integrar (SRP real, 06/11/2026): Ajustar segue com o
        # aviso do frete; Enter cai no Cancelar (foco no botao)
        self.com_acessoria, self.acessoria, self.ajustou, self.cancelou = None, None, 0, 0
        # janela "Documento Recebimento ... ja existe" no Enter depois da Chave (SRP real, 09/11/2026); com "." na Serie
        # o documento passa (a nao ser que `existe_com_ponto`)
        self.existe, self.ja_existe, self.ok_existe, self.existe_com_ponto = set(), False, 0, False
        # campo em que o SRP so processa o Enter depois de `lento[campo]` s; campo em que o Enter abre uma janela
        # qualquer (palavras) e o foco fica parado (09/11/2026: Enter depois do ICMS parado 4,5 s)
        self.lento, self.janela_no_enter, self.janela_extra = {}, {}, None
        # lista "Natureza de Operacao" no Enter depois do Nat Oper digitado (24/11/2026): o foco fica no Nat Oper por
        # tras; OK (ou Enter) fecha. `lov_desce`: o OK ja leva ao Qtd.Fiscal; `sem_ok_nat`: o OCR nao le o OK
        self.lov_natoper, self.natureza, self.lov_desce, self.sem_ok_nat = False, False, False, False
        self.oks_natureza, self.enters_natureza, self.lov_vista = 0, 0, set()
        # janela FRM-40815 nas `frm_rateio` primeiras entradas no Rateio (foco ja no Ident); `sem_ok_frm`: OCR nao le o OK
        self.frm_rateio, self.frm, self.sem_ok_frm, self.oks_frm, self.enters_frm = 0, False, False, 0, 0
        self.rateio_sem_barra = False  # a barra da janela Rateios nao e achada (o robo le a tela mesmo assim, mais tarde)

    def campos(self):
        cab = (["chave", None, None, "serie", None, "filial1", "filial2", None] + [None] * self.extras_filial + ["data"] + [None] * 6
               + ["valor_total", "frete"] + [None] * 9)
        tributos = [f"t{cod}{col}" for cod in self.linhas_tributo for col in self.colunas_tributo]
        rateio = ["oper", "natoper", "qtd", "qtdfisica", "unit", "icms"] + [None] * (6 + self.extras_rateio) + tributos
        return cab, rateio

    def onde(self):
        """(nome do campo ou None, caixa)."""
        cab, rateio = self.campos()
        if self.indice < len(cab):
            nome = cab[self.indice]
            return nome, CAIXAS.get(nome) or (700, 20 + self.indice * 15, 760, 30 + self.indice * 15)
        resto = self.indice - len(cab)
        ciclo = 1 + len(rateio)
        k, j = divmod(resto, ciclo)
        if j == 0:
            return f"item{k}", (235, 430 + 20 * k, 290, 442 + 20 * k)
        colunas = {"oper": 885, "natoper": 975, "qtd": 1070, "unit": 1200}  # x da coluna na grade (linha k)
        nome = rateio[j - 1]
        if nome in colunas:
            x = colunas[nome]
            return f"{nome}{k}", (x, 430 + 20 * k, x + 60, 442 + 20 * k)
        if nome and nome.startswith("t1"):  # grade de tributos do Rateio
            x, y = COLUNAS_TRIBUTO[nome[4:]], self.linhas_tributo[nome[1:4]]
            return f"{nome}{k}", (x, y, x + 60, y + 12)
        if j > 5:  # depois do Valor Unit a grade rola: o foco fica parado na borda direita (como no SRP real em 4K)
            return (f"{nome}{k}" if nome else None), (1400, 500, 1460, 510)
        return (f"{nome}{k}" if nome else None), (1400, 500 + 15 * j, 1460, 510 + 15 * j)

    def titulo(self):
        """Titulo da coluna acima do campo em foco (o robo le antes de digitar Valor Unit e ICMS)."""
        nome = (self.onde()[0] or "").rstrip("0123456789")
        return [{"icms": ("Vir oms tem doc forn", 0, 0, 50, 10),
                 # recorte do rotulo da linha do Rateio (nota seguinte, posicoes salvas)
                 "t114ident": ("ICMS TERCEIROS", 0, 0, 60, 10), "t101ident": ("ICMS S/ TRANSFERENCIA", 0, 0, 90, 10),
                 # recorte do rotulo de uma linha acima da linha alvo (DIF. ALIQUOTAS, 26/11/2026)
                 **{f"t108{c}": ("108 DIF. ALIQUOTAS", 0, 0, 90, 10) for c in COLUNAS_TRIBUTO}}.get(
            nome, ("Outra", 0, 0, 30, 10))]

    def caixa(self, _janela=None):
        if self.referencia:  # foco na celula Filial da grade da janela
            return (450, 520, 500, 532)
        nome = self.onde()[0] or ""
        # Valor Unit: no SRP real fica amarelo (sem ciano)
        return None if self.indice in self.sem_cor or nome.startswith("unit") else self.onde()[1]

    def captura(self, _janela=None):
        """Tela muda a cada campo (no SRP real a grade rola ao entrar no Valor Unit)."""
        return Image.new("RGB", (1600, 900), ((self.indice * 97 + self.cor_extra) % 256,) * 3)

    def tela(self, _janela=None, _fixos=(), _imagem=None):
        return self.caixa(), self.alerta or self.frm

    def janela_por_cima(self):
        if self.escondida:
            return False
        return (self.negocio or self.janela_extra or self.frm or self.natureza or self.ja_existe or self.referencia or self.acessoria
                or self.aviso_frete
                or self.resumo
                or self.ltcc or self.sucesso)

    def palavras_janelas(self):
        if self.escondida:
            return []
        return ((self.janela_extra or []) + ([p for p in FRM if not (self.sem_ok_frm and p[0] == "OK")] if self.frm else [])
                + (JA_EXISTE if self.ja_existe else [])
                + ([p for p in NATUREZA if not (self.sem_ok_nat and p[0] == "OK")] if self.natureza else [])
                + ([p for p in REFERENCIA if not (self.sem_ok_ref and p[0] == "OK")] if self.referencia else [])
                + (acessoria(*self.acessoria) if self.acessoria else []) + (AVISO if self.aviso_frete else [])
                + (RESUMO if self.resumo else []) + (LTCC if self.ltcc else [])
                + (SUCESSO if self.sucesso else []) + (NEGOCIO if self.negocio else []))

    def barras(self, imagem):
        self.leituras += 1
        if self.escondida:
            self.escondida -= 1
            if self.muda_sem_janela and self.escondida == self.atraso_janela - 3:
                self.cor_extra = 50
            return []
        # a janela Rateios tambem tem barra azul (24/11/2026): o robo so le a tela procurando o Rateio com ela
        aberta = self.janela_por_cima() or (self.rateio_aberto() and not self.rateio_sem_barra)
        return [BARRA] if aberta and not self.sem_barra and imagem.size == (1600, 900) else []

    def recorte(self):
        """Palavras das janelas no recorte AREA (coordenadas do recorte)."""
        self.recortes += 1
        if self.recorte_vazio:
            return []
        return [(p, x - AREA[0], y - AREA[1], w, h) for p, x, y, w, h in self.palavras_janelas()]

    def teclas(self, texto, pause=0):
        with self.lock:
            if texto == "{ENTER}" and self.escondida:
                self.enters_escondida += 1
            nome = self.onde()[0]
            base = nome.rstrip("0123456789") if nome else None
            if texto == "{ENTER}" and self.frm:  # Enter = OK da FRM-40815: o foco fica no Ident
                self.frm, self.enters_frm = False, self.enters_frm + 1
                return
            if texto == "{ENTER}" and self.natureza:  # Enter na lista = OK na linha selecionada
                self.natureza, self.enters_natureza = False, self.enters_natureza + 1
                self.indice += 1 if self.lov_desce else 0
                return
            if texto == "{ENTER}" and base == "natoper" and self.lov_natoper and nome in self.atual and nome not in self.lov_vista:
                self.enters += 1
                self.natureza = True  # o cursor fica no Nat Oper; depois do OK o valor vale e o Enter segue
                self.lov_vista.add(nome)
                return
            if texto == "{ENTER}" and self.ja_existe:  # OK: o foco fica na Chave
                self.ja_existe, self.ok_existe = False, self.ok_existe + 1
                return
            if texto == "{ENTER}" and self.referencia:  # no SRP real a janela fechou no 7o Enter
                self.enters_referencia += 1
                if self.enters_referencia >= 7:
                    self.referencia = False
                return
            if texto == "{ENTER}" and self.acessoria:  # Enter = Cancelar: volta ao documento
                self.acessoria, self.cancelou = None, self.cancelou + 1
                return
            if texto == "{ENTER}" and self.aviso_frete:  # OK no aviso do frete: vem o Resumo dos Tributos
                self.aviso_frete, self.fechou_aviso, self.resumo = False, self.fechou_aviso + 1, True
                return
            if texto == "{ENTER}" and self.resumo:  # Confirmar no Resumo: vem a janela do Frete LTCC
                self.resumo, self.confirmou, self.ltcc = False, self.confirmou + 1, True
                return
            if texto == "{ENTER}" and self.ltcc:  # no SRP real o Enter roda sem fim nessa janela
                self.enter_no_ltcc += 1
                return
            if texto == "{ENTER}" and self.negocio:  # OK no erro: tela limpa, nao integrada
                self.negocio, self.negocio_ok, self.indice = False, self.negocio_ok + 1, 1
                return
            if texto == "{ENTER}" and self.sucesso:  # OK no "Integrado com Sucesso": tela vazia, foco no CNPJ
                self.sucesso, self.sucessos, self.indice = False, self.sucessos + 1, 1
                return
            if texto == "{DOWN}":
                self.setas += 1
                cab, rateio = self.campos()
                resto = self.indice - len(cab)
                if not self.ignora_seta and resto >= 0 and resto % (1 + len(rateio)) == 0:
                    self.indice += 1 + len(rateio)  # Item da linha de baixo
                return
            if texto == "{ENTER}":
                self.enters += 1
                if base in self.recusar:
                    self.alerta = True
                    return
                if base in self.parado:
                    return
                if base in self.lento:  # o SRP processa o Enter so depois de um tempo
                    def andar():
                        with self.lock:
                            self.indice += 1
                            self.selecionado = True
                    threading.Timer(self.lento.pop(base), andar).start()
                    return
                if base in self.janela_no_enter:
                    self.janela_extra = self.janela_no_enter.pop(base)
                    return
                serie = self.atual.get("serie", self.iniciais["serie"])
                if (base == "chave" and self.atual.get("chave") in self.existe) or (
                        base == "serie" and serie.endswith(".") and self.existe_com_ponto):
                    self.ja_existe = True
                    return
                self.indice += 1
                self.selecionado = True
                if self.frm_rateio and (self.onde()[0] or "").startswith("t1") and not (base or "").startswith("t1"):
                    self.frm, self.frm_rateio = True, self.frm_rateio - 1
                cab = self.campos()[0]
                if self.ref_no_caminho and self.indice == cab.index("frete") + self.ref_no_caminho:
                    self.referencia = True
            elif nome:
                valor = "" if self.selecionado else self.atual.get(nome, self.iniciais.get(base, ""))
                for tecla in re.findall(r"\{[^}]*\}|[^{]+", texto):
                    if tecla == "{END}":  # tira a selecao: o texto do campo volta, cursor no fim
                        if self.selecionado:
                            valor = self.atual.get(nome, self.iniciais.get(base, ""))
                        self.selecionado = False
                    elif tecla.startswith("{BACKSPACE"):
                        partes = tecla.strip("{}").split()
                        valor = valor[:max(len(valor) - (int(partes[1]) if len(partes) > 1 else 1), 0)]
                    else:
                        valor += "," if tecla == "{,}" else tecla
                self.selecionado = False
                self.atual[nome] = valor

    def rateio_aberto(self):
        return (self.onde()[0] or "").startswith("t1")

    def clicar(self, x, y):
        with self.lock:
            chave = CAIXAS["chave"]
            if chave[0] <= x <= chave[2] and chave[1] <= y <= chave[3]:  # clique no campo Chave Acesso NF-e
                self.indice, self.cliques_chave = 0, self.cliques_chave + 1
                return
            if self.frm and BOTAO_OK_FRM[0] <= x <= BOTAO_OK_FRM[2] and BOTAO_OK_FRM[1] <= y <= BOTAO_OK_FRM[3]:
                self.frm, self.oks_frm = False, self.oks_frm + 1
                return
            if self.natureza and BOTAO_OK_NAT[0] <= x <= BOTAO_OK_NAT[2] and BOTAO_OK_NAT[1] <= y <= BOTAO_OK_NAT[3]:
                self.natureza, self.oks_natureza = False, self.oks_natureza + 1
                self.indice += 1 if self.lov_desce else 0
                return
            if self.referencia and BOTAO_OK_REF[0] <= x <= BOTAO_OK_REF[2] and BOTAO_OK_REF[1] <= y <= BOTAO_OK_REF[3]:
                self.referencia, self.ok_referencia = False, self.ok_referencia + 1
                return
            if self.acessoria and BOTAO_AJUSTAR[0] <= x <= BOTAO_AJUSTAR[2] and BOTAO_AJUSTAR[1] <= y <= BOTAO_AJUSTAR[3]:
                self.acessoria, self.ajustou, self.aviso_frete = None, self.ajustou + 1, True
                return
            if self.ltcc and BOTAO_LTCC[0] <= x <= BOTAO_LTCC[2] and BOTAO_LTCC[1] <= y <= BOTAO_LTCC[3]:
                self.ltcc, self.sucesso = False, True
                return
            if TRIBUTOS_OK[0] <= x <= TRIBUTOS_OK[2] and TRIBUTOS_OK[1] <= y <= TRIBUTOS_OK[3] and self.rateio_aberto():
                cab, rateio = self.campos()  # fecha o Rateio: foco no Item da mesma linha da grade
                k = (self.indice - len(cab)) // (1 + len(rateio))
                self.indice = len(cab) + (k + int(self.ok_desce)) * (1 + len(rateio))
                return
            cab, rateio = self.campos()
            if self.indice < len(cab) and self.indice > cab.index("frete") and 235 <= x <= 290 and 430 <= y <= 442:
                self.cliques_item += 1  # 1a linha da grade, coluna Item
                if self.clique_item_passa:
                    self.indice = cab.index("frete") + 3

                    def chegar():
                        with self.lock:
                            self.indice = len(cab)
                    threading.Timer(0.1, chegar).start()
                elif not self.ignora_cliques:
                    self.indice = len(cab)
                return
            if self.rateio_aberto():
                for nome in rateio:
                    if nome and nome.startswith("t1"):
                        cx, cy = COLUNAS_TRIBUTO[nome[4:]], self.linhas_tributo[nome[1:4]]
                        if cx <= x <= cx + 60 and cy <= y <= cy + 12:
                            self.cliques_ident += 1
                            if not self.ignora_cliques:
                                self.selecionado = False
                                k = (self.indice - len(cab)) // (1 + len(rateio))
                                self.indice = len(cab) + k * (1 + len(rateio)) + 1 + rateio.index(nome)
                            return
            if INTEGRAR[0] <= x <= INTEGRAR[2] and INTEGRAR[1] <= y <= INTEGRAR[3]:
                if not self.atual:  # 2o clique (depois dos 7 Enter): conta, mas nao e outra nota
                    self.reintegrou += 1
                    self.aviso_frete = self.com_aviso_frete
                    self.indice, self.alerta = 0, False
                    return
                self.integradas.append(self.atual)
                if self.com_negocio:
                    self.com_negocio, self.negocio = self.com_negocio - 1, True
                self.referencia = self.com_referencia
                self.acessoria = self.com_acessoria
                self.aviso_frete = self.avisos_no_1o  # janelas logo depois do 1o Integrar (sem o 2o)
                self.escondida = self.atraso_janela
                self.atual = {}
                if self.volta:
                    self.indice, self.alerta = 0, False


@contextlib.contextmanager
def ambiente(srp, palavras=PALAVRAS):
    pasta = pathlib.Path(tempfile.mkdtemp())
    trocas = {
        "send_keys": srp.teclas, "caixa_foco": srp.caixa, "estado_tela": srp.tela,
        "capturar": srp.captura,
        # tela inteira: as palavras; recorte acima do foco: o titulo da coluna; recorte do Integrar: o botao
        "palavras_tela": lambda imagem, t, escala=2: (list(palavras) + srp.palavras_janelas() if imagem.size == (1600, 900) else
                                            srp.recorte() if imagem.size == (AREA[2] - AREA[0], AREA[3] - AREA[1]) else
                                            srp.titulo() if imagem.height < 60 or imagem.width < 120 else
                                            [("Tributos", 300, 80, 55, 12), ("OK", 360, 80, 20, 12)] if srp.rateio_aberto() else
                                            [("Integrar", 300, 80, 50, 12)]),
        "caminho_tesseract": lambda: pathlib.Path("tesseract-falso"),
        "titulo_janela_ativa": lambda: "Corporativo - Desktop Viewer", "mouse_no_canto": lambda: False, "handle_ativo": lambda: 1,
        "janela_citrix": lambda trecho: simulador.Janela(), "problema_tela": lambda retangulo, imagem: None,
        "pasta_logs": lambda: pasta, "caixas_cor": lambda imagem, cor: [],
    }
    with contextlib.ExitStack() as pilha:
        for nome, valor in trocas.items():
            pilha.enter_context(mock.patch.object(core, nome, valor))
        pilha.enter_context(mock.patch.object(snac0236, "clicar", srp.clicar))
        pilha.enter_context(mock.patch.object(snac0236, "ler_estado", srp.tela))
        pilha.enter_context(mock.patch.object(snac0236, "barras_dialogo", srp.barras))
        pilha.enter_context(mock.patch.object(snac0236, "foco_tela", srp.caixa))
        pilha.enter_context(mock.patch.object(snac0236, "arquivo_posicoes", lambda: pasta / "posicoes_0236.json"))
        # sem janela depois do 1o Integrar o robo espera ESPERA_JANELA_INTEGRAR (20 s) antes dos Enter: aqui, quase nada
        pilha.enter_context(mock.patch.object(snac0236, "ESPERA_JANELA_INTEGRAR", 0.2))
        yield pasta


def nota(chave, itens, filial=("30", "46"), data="01/11/2026", total="47407.28", frete="CIF"):
    regs = [{"linha": 2 + i, "chave": chave, "filial1": filial[0], "filial2": filial[1], "data": data, "valor_total": total,
             "frete": frete, **item} for i, item in enumerate(itens)]
    notas, erros = snac0236.agrupar_notas(regs)
    assert not erros, erros
    return notas[0]


def item(codigo, oper="5101", qtd="2", unit="10.5", icms="1.89", icms_t="0", aliq="0"):
    return {"item": codigo, "oper": oper, "qtd": qtd, "unit": unit, "icms": icms, "icms_terceiro": icms_t, "aliquota_icms": aliq}


def rodar(srp, notas, com_continuar=True, ao_pausar=None, intervalo=0, serie_ponto=None, pausar=None):
    avisos, estados = [], []
    retomar = threading.Event() if com_continuar else None

    def estado(linha, nome):
        estados.append((linha, nome))
        if nome == "pausado" and com_continuar:
            def soltar():
                if ao_pausar:
                    ao_pausar(srp)
                retomar.set()
            threading.Timer(0.05, soltar).start()

    with mock.patch.object(snac0236.time, "sleep", lambda s: None if s >= 0.1 else threading.Event().wait(s)):
        codigo = snac0236.executar(notas, "Desktop Viewer", 0, 0.3, 0, threading.Event(), avisos.append, estado, retomar,
                                   intervalo, serie_ponto=serie_ponto, pausar=pausar)
    return codigo, [core.sem_acentos(a) for a in avisos], estados  # as mensagens tem acento desde a v1.14.0


class Planilha(unittest.TestCase):
    def gravar(self, linhas):
        from openpyxl import Workbook
        wb = Workbook()
        ws = wb.active
        ws.append(["CHAVE NF", "FILIAL FISCAL", "DATA EMISSÃO", "VALOR TOTAL DOCUMENTO", "FRETE", "ITEM", "OPER SPM",
                   "QTD FISCAL", "VALOR UNIT", "VALOR DO ICMS", "BASE CALC. ICMS", "ALIQUOTA"])
        for linha in linhas:
            ws.append(linha)
        caminho = pathlib.Path(tempfile.mkdtemp()) / "nota.xlsx"
        wb.save(caminho)
        return caminho

    def test_formatar_valor(self):
        for texto in ("1.500", "47.407", "1.234.567"):
            self.assertIn("formate a célula como Número", snac0236.formatar_valor(texto)[1])
        for valor, esperado in ((47.407, "47.407"), ("47407.28", "47407.28"), ("1,500", "1.500"), ("0.500", "0.500"),
                                (33.333333333333336, "33.333333"), (100.00000000000001, "100"), (0.0000001, "0.0000001")):
            self.assertEqual(snac0236.formatar_valor(valor), (esperado, None))

    def test_formatos_e_agrupamento(self):
        caminho = self.gravar([
            [CHAVE_A, "30 46", datetime(2026, 11, 1), 47407.28, "cif", 900135, "5101", 2, 10.5, 180, 1500.5, 12],
            [CHAVE_A, None, None, None, None, "900266", 5101, 1.25, "3,75", None, None],
            [CHAVE_B, "30 47", "02/11/2026", "1200", "FOB", 900135, 5102, 1, 1200, 0, 0],
        ])
        _registros, notas, erros = snac0236.carregar(caminho)
        self.assertEqual(erros, [])
        self.assertEqual([len(n["itens"]) for n in notas], [2, 1])
        a = notas[0]
        self.assertEqual((a["filial1"], a["filial2"], a["data"], a["valor_total"], a["frete"]), ("30", "46", "01/11/2026", "47407.28", "CIF"))
        self.assertEqual((a["itens"][1]["qtd"], a["itens"][1]["unit"], a["itens"][1]["icms"]), ("1.25", "3.75", ""))
        self.assertEqual(notas[1]["frete"], "FOB")
        self.assertEqual(snac0236.valores_rateio(a["itens"][0]), {"ident": "1", "base": "1500.5", "aliquota": "12"})
        self.assertEqual(snac0236.valores_rateio(a["itens"][1]),
                         {"ident": "0", "base": "0", "aliquota": "0"})

    def test_chave_em_branco_e_item_da_nota_de_cima(self):
        caminho = self.gravar([
            [CHAVE_A, "30 46", datetime(2026, 11, 1), 47407.28, "CIF", 900135, 5101, 2, 10.5, 180, 1500.5, 12],
            [None, None, None, None, None, 900266, 5101, 1, 3.75, 0, 0, 0],
            [CHAVE_B, "30 47", "02/11/2026", 1200, "FOB", 900135, 5102, 1, 1200, 0, 0, 0],
            [None, None, None, None, None, 900266, 5102, 3, 1, 0, 0, 0],
        ])
        _, notas, erros = snac0236.carregar(caminho)
        self.assertEqual(erros, [])
        self.assertEqual([[i["item"] for i in n["itens"]] for n in notas], [["900135", "900266"], ["900135", "900266"]])
        self.assertEqual(snac0236.valores_rateio(notas[0]["itens"][1]), {"ident": "0", "base": "0", "aliquota": "0"})

    def test_linhas_pintadas_de_verde(self):
        from openpyxl import load_workbook
        from openpyxl.styles import PatternFill
        from openpyxl.styles.colors import Color
        caminho = self.gravar([
            [CHAVE_A, "30 46", "01/11/2026", 10, "CIF", 900135, 5101, 1, 1, 0, 0, 0],
            [None, None, None, None, None, 900266, 5101, 1, 1, 0, 0, 0],
            [CHAVE_B, "30 47", "02/11/2026", 10, "FOB", 900135, 5102, 1, 1, 0, 0, 0],
            [CHAVE_C, "30 48", "03/11/2026", 10, "CIF", 900135, 5101, 1, 1, 0, 0, 0],
            [CHAVE_D, "30 49", "04/11/2026", 10, "CIF", 900135, 5101, 1, 1, 0, 0, 0],
        ])
        livro = load_workbook(caminho)
        aba = livro.active
        def pintar(linha, cor, ate=12):
            for coluna in range(1, ate + 1):
                aba.cell(row=linha, column=coluna).fill = PatternFill("solid", fgColor=cor)
        pintar(2, core.VERDE_CONCLUIDA)  # nota A: o robo pintou as 2 linhas (a 2a com o cabecalho vazio)
        pintar(3, core.VERDE_CONCLUIDA)
        pintar(4, Color(theme=6, tint=0.6))  # nota B: verde do tema, a mao (accent3 = 9BBB59 no tema do openpyxl)
        pintar(5, "FFFF00")  # nota C: amarelo nao e verde
        pintar(6, "00B050", ate=5)  # nota D: so parte das celulas
        livro.save(caminho)
        registros, _, erros = snac0236.carregar(caminho)
        self.assertEqual(erros, [])
        self.assertEqual([r["verde"] for r in registros], [True, True, True, False, False])
        self.assertEqual([r["serie_ponto"] for r in registros], [False] * 5)

    def test_verde_da_serie_com_ponto(self):
        """Nota pintada com VERDE_SERIE_PONTO ('.' na Serie): continua verde e o app sabe qual e."""
        from openpyxl import load_workbook
        from openpyxl.styles import PatternFill
        caminho = self.gravar([
            [CHAVE_A, "30 46", "01/11/2026", 10, "CIF", 900135, 5101, 1, 1, 0, 0, 0],
            [CHAVE_B, "30 47", "02/11/2026", 10, "FOB", 900135, 5102, 1, 1, 0, 0, 0],
        ])
        livro = load_workbook(caminho)
        for linha, cor in ((2, core.VERDE_SERIE_PONTO), (3, core.VERDE_CONCLUIDA)):
            for coluna in range(1, 13):
                livro.active.cell(row=linha, column=coluna).fill = PatternFill("solid", fgColor=cor)
        livro.save(caminho)
        registros, _, erros = snac0236.carregar(caminho)
        self.assertEqual(erros, [])
        self.assertEqual([(r["verde"], r["serie_ponto"]) for r in registros], [(True, True), (True, False)])

    def test_fundo_verde(self):
        from openpyxl.styles import PatternFill
        from openpyxl.styles.colors import Color
        tema = core.cores_do_tema(None) or ["FFFFFF", "000000", "E7E6E6", "44546A", "4472C4", "ED7D31", "A5A5A5", "FFC000",
                                             "5B9BD5", "70AD47"]
        for cor, esperado in (("C6EFCE", True), ("00B050", True), ("92D050", True), ("FFFF00", False), ("00FFFF", False),
                              ("FFFFFF", False), ("FFC7CE", False), ("E2EFDA", True), ("D9D9D9", False), ("FFEB9C", False),
                              (Color(theme=9), True), (Color(theme=9, tint=0.8), True),
                              (Color(theme=4), False), (Color(theme=9, tint=-0.5), True)):
            self.assertEqual(core.fundo_verde(PatternFill("solid", fgColor=cor), tema), esperado, cor)
        self.assertFalse(core.fundo_verde(PatternFill(fgColor="C6EFCE")))  # sem preenchimento solido
        self.assertFalse(core.fundo_verde(PatternFill("solid", fgColor=Color(theme=9)), []))  # sem tema: nao adivinha

    def test_chave_em_branco_com_cabecalho(self):
        caminho = self.gravar([
            [CHAVE_A, "30 46", "01/11/2026", 10, "CIF", 900135, 5101, 1, 1, 0, 0, 0],
            [None, "30 47", None, None, None, 900266, 5101, 1, 1, 0, 0, 0],
        ])
        _, _, erros = snac0236.carregar(caminho)
        self.assertTrue(any("linha 3: CHAVE NF em branco com o cabeçalho preenchido" in e for e in erros), erros)

    def test_erros(self):
        caminho = self.gravar([
            [1.11e43, "3046", "31/02/2026", "47.407,28", 150, "900135", None, 1, 1, 0, 0],
            [CHAVE_A, "30 46", "01/11/2026", 10, None, "900135", "5101", 1, 1, 0, 5, 0],
            [CHAVE_A, "30 47", "01/11/2026", 10, None, "900266", "5101", 1, 1, 0, 0],
            [CHAVE_B, "30 46", "01/11/2026", 10, None, "900135", "5101", 1, 1, 0, 0],
            [CHAVE_A, "30 46", "01/11/2026", 10, None, "900135", "5101", 1, 1, 0, 0],
            [CHAVE_A, "30 46", "01/11/2026", 10, "CIF", "900135", "5101", 1, 1, 0, 1500, 0.12],
            [CHAVE_A, "30 46", "01/11/2026", 10, "CIF", "900135", "5101", 1, 1, 0, 1500, 120],
        ])
        _, _, erros = snac0236.carregar(caminho)
        texto = core.sem_acentos("\n".join(erros))  # as mensagens tem acento desde a v1.14.0
        for trecho in ("linha 2: a CHAVE NF esta como numero", "linha 2: FILIAL FISCAL precisa de 2 partes", "linha 2: data invalida",
                       "linha 2: VALOR TOTAL DOCUMENTO: valor invalido", "linha 4: FILIAL FISCAL diferente", "linha 2: FRETE invalido: 150",
                       "linha 3: FRETE em branco",
                       "linha 6: a CHAVE NF ...110001 ja apareceu antes", "OPER SPM em branco",
                       "linha 3: BASE CALC. ICMS e ALIQUOTA precisam ser os dois 0",
                       "linha 7: ALIQUOTA 0.12 parece porcentagem do Excel", "linha 8: ALIQUOTA invalida: 120"):
            self.assertIn(trecho, texto)

    def gravar_cabecalho(self, base):
        from openpyxl import Workbook
        wb = Workbook()
        wb.active.append(["CHAVE NF", "FILIAL FISCAL", "DATA EMISSÃO", "VALOR TOTAL DOCUMENTO", "FRETE", "ITEM", "OPER SPM",
                          "QTD FISCAL", "VALOR UNIT", "VALOR DO ICMS"] + base + ["ALIQUOTA"])
        wb.active.append([CHAVE_A, "30 46", "01/11/2026", 10, "CIF", "900135", "5101", 1, 1, 180] + [1500] * len(base) + [12])
        caminho = pathlib.Path(tempfile.mkdtemp()) / "nota.xlsx"
        wb.save(caminho)
        return caminho

    def test_nome_antigo_da_base(self):
        _, notas, erros = snac0236.carregar(self.gravar_cabecalho(["ICMS TERCEIROS (BASE DE CALCULO NF)"]))
        self.assertEqual(erros, [])
        self.assertEqual(snac0236.valores_rateio(notas[0]["itens"][0]), {"ident": "1", "base": "1500", "aliquota": "12"})

    def test_base_em_duas_colunas(self):
        with self.assertRaises(ValueError) as erro:
            snac0236.ler_planilha(self.gravar_cabecalho(["ICMS TERCEIROS (BASE DE CALCULO NF)", "BASE CALC. ICMS"]))
        self.assertIn("Duas colunas para a base", str(erro.exception))

    def test_le_a_aba_dos_dados_mesmo_com_a_lancados_ativa(self):
        """Planilha salva com a aba "Lançados" aberta: o robo le a aba dos dados, nao a copia das integradas."""
        from openpyxl import load_workbook
        caminho = self.gravar([
            [CHAVE_A, "30 46", datetime(2026, 11, 1), 47407.28, "CIF", 900135, 5101, 2, 10.5, 180, 1500.5, 12],
            [CHAVE_B, "30 47", "02/11/2026", "1200", "FOB", 900135, 5102, 1, 1200, 0, 0],
        ])
        livro = load_workbook(caminho)
        copia = livro.create_sheet("Lançados")
        for linha in list(livro.active.iter_rows(max_row=2, values_only=True)):
            copia.append(linha)
        livro.active = 1
        livro.save(caminho)
        _registros, notas, erros = snac0236.carregar(caminho)
        self.assertEqual((erros, len(notas)), ([], 2))

    def test_coluna_faltando(self):
        from openpyxl import Workbook
        wb = Workbook()
        wb.active.append(["CHAVE NF", "ITEM"])
        caminho = pathlib.Path(tempfile.mkdtemp()) / "x.xlsx"
        wb.save(caminho)
        with self.assertRaises(ValueError):
            snac0236.ler_planilha(caminho)


class CdEmpresa(unittest.TestCase):
    """OPER SPM preenchida manda; CD EMPRESA (30 = 542, 36 = 536) so completa a em branco (14/12/2026)."""

    def carregar(self, oper, empresa):
        from openpyxl import Workbook
        wb = Workbook()
        wb.active.append(["CHAVE NF", "FILIAL FISCAL", "DATA EMISSÃO", "VALOR TOTAL DOCUMENTO", "FRETE", "ITEM", "OPER SPM",
                          "QTD FISCAL", "VALOR UNIT", "VALOR DO ICMS", "BASE CALC. ICMS", "ALIQUOTA", "CD EMPRESA"])
        wb.active.append([CHAVE_A, "30 46", "01/11/2026", 10, "CIF", 900135, oper, 1, 10, 0, 0, 0, empresa])
        caminho = pathlib.Path(tempfile.mkdtemp()) / "nota.xlsx"
        wb.save(caminho)
        return snac0236.carregar(caminho)

    def test_coluna(self):
        for titulo in ("CD EMPRESA", "Cd Empresa", "cd empresa"):
            self.assertEqual(snac0236.chave_coluna(titulo), "cd_empresa", titulo)

    def test_empresa_define_a_oper(self):
        for oper, empresa, esperado in ((None, 30, "542"), (None, "36", "536"), (599, 30, "599"), (542, 36, "542"),
                                        (5101, None, "5101")):
            registros, _notas, erros = self.carregar(oper, empresa)
            self.assertEqual((erros, registros[0]["oper"]), ([], esperado), (oper, empresa))

    def test_empresa_desconhecida(self):
        _registros, _notas, erros = self.carregar(None, 31)
        self.assertTrue(any("CD EMPRESA '31'" in e for e in erros), erros)


class ReferenciaSnac(unittest.TestCase):
    """Janela "Nota Fiscal de Referencia do SNAC" depois da OPER SPM 599 (14/12/2026)."""

    def abrir(self, r, texto="Nota Fiscal de Referência do SNAC", volta=(550, 525, 600, 539), coluna=True):
        robo = mock.Mock(tesseract="t", janela=None, render=1, fixos=(), ref_atual=(CHAVE_A, r), rotulos={}, lidas=[])
        robo.local.return_value = robo.diagnostico.return_value = ""
        robo.enter_na_referencia.side_effect = lambda campo, foco: (foco[0], foco[1] + 30, foco[2], foco[3] + 30)
        palavras = [(p, 0, 0, 1, 1) for p in texto.split()]
        with mock.patch.object(core, "capturar"), mock.patch.object(core, "palavras_tela", return_value=palavras), \
             mock.patch.object(snac0236, "barras_dialogo", side_effect=[[(0, 0, 500, 20)], [], []]), \
             mock.patch.object(snac0236, "area_dialogo", return_value=(0, 0, 500, 400)), \
             mock.patch.object(snac0236, "posicao_ok", return_value=coluna), \
             mock.patch.object(snac0236, "aguardar", return_value=volta):
            foco = snac0236.Execucao0236.janela_snac(robo, (100, 100, 200, 115))
        self.teclas = robo.teclar.call_count
        return robo, foco

    def test_preenche_cnpj_serie_documento(self):
        robo, foco = self.abrir({"serie_ref": "602", "nf_ref": "450436"})
        self.assertEqual([c.args[0] for c in robo.digitar.call_args_list], [CHAVE_A[6:14], CHAVE_A[14:18], "602", "450436"])
        self.assertEqual((self.teclas, foco), (1, (550, 525, 600, 539)))

    def test_cursor_fora_da_oper_e_da_nat_oper_pausa(self):
        with self.assertRaises(snac0236.Travou):
            self.abrir({"serie_ref": "602", "nf_ref": "450436"}, coluna=False)

    def test_texto_digitado_nao_conta_como_cursor_andando(self):
        robo = mock.Mock(janela=None, render=1, fixos=())
        caixas = [((274, 422, 291, 436), False), ((397, 422, 553, 436), False)]  # Serie encurtada, depois Documento
        with mock.patch.object(core, "capturar"), \
             mock.patch.object(snac0236, "ler_estado", side_effect=caixas):
            foco = snac0236.Execucao0236.enter_na_referencia(robo, "serie_ref", (251, 422, 291, 436))
        self.assertEqual(foco, (397, 422, 553, 436))

    def test_sem_as_colunas_pausa_sem_digitar(self):
        with self.assertRaises(snac0236.Travou):
            self.abrir({"serie_ref": "", "nf_ref": "450436"})

    def test_outra_janela_nao_mexe(self):
        robo, foco = self.abrir({}, "Atenção Registro de Portaria")
        self.assertEqual((robo.digitar.call_count, foco), (0, (100, 100, 200, 115)))

    def test_colunas(self):
        self.assertEqual((snac0236.chave_coluna("SÉRIE NF REF"), snac0236.chave_coluna("NF REF")), ("serie_ref", "nf_ref"))


class GradeRolada(unittest.TestCase):
    """10o item da nota: a seta rola a grade e o cursor fica na mesma altura (log de 14/12/2026)."""

    def descer(self, rolou):
        foco = (170, 711, 223, 725)
        robo = mock.Mock(janela=None, render=1, fixos=(), rotulos={}, lidas=[])
        robo.local.return_value = ""
        with mock.patch.object(core, "capturar"), mock.patch.object(core, "send_keys"), \
             mock.patch.object(snac0236, "posicao_ok", return_value=True), \
             mock.patch.object(snac0236, "aguardar", return_value=foco), \
             mock.patch.object(snac0236, "mudou_acima", return_value=rolou):
            return snac0236.Execucao0236.descer_para_item(robo, foco, foco)

    def test_grade_rolou_segue(self):
        self.assertEqual(self.descer(True), (170, 711, 223, 725))

    def test_grade_parada_pausa(self):
        with self.assertRaises(snac0236.Travou):
            self.descer(False)


class PassouDaLinha(unittest.TestCase):
    """6o item da nota: a linha dele na grade fica abaixo da ICMS TERCEIROS salva (log de 14/12/2026)."""

    def test_linha_do_item_na_grade_nao_conta(self):
        linha, grade = (300, 605, 700, 619), (890, 641, 988, 655)
        self.assertFalse(snac0236.passou_da_linha((905, 641, 989, 655), linha, grade))
        self.assertTrue(snac0236.passou_da_linha((344, 650, 378, 664), linha, grade))  # no Rateio, abaixo da linha
        self.assertFalse(snac0236.passou_da_linha((344, 605, 378, 619), linha, grade))


class NatOper(unittest.TestCase):
    """Nat Oper pela UF do emitente (2 primeiros digitos da chave; 42 = SC): 1949 dentro, 2949 fora, so na OPER SPM 542.
    A coluna NAT OPER da planilha e opcional; preenchida, vale sobre a regra."""
    SC, SP = "42" + "1" * 42, "35" + "1" * 42  # chaves ficticias (so a UF importa)

    def gravar(self, linhas, titulo="NAT OPER"):
        from openpyxl import Workbook
        wb = Workbook()
        ws = wb.active
        ws.append(["CHAVE NF", "FILIAL FISCAL", "DATA EMISSÃO", "VALOR TOTAL DOCUMENTO", "FRETE", "ITEM", "OPER SPM", titulo,
                   "QTD FISCAL", "VALOR UNIT", "VALOR DO ICMS", "BASE CALC. ICMS", "ALIQUOTA"])
        for linha in linhas:
            ws.append(linha)
        caminho = pathlib.Path(tempfile.mkdtemp()) / "nota.xlsx"
        wb.save(caminho)
        return caminho

    def test_serie_e_nf_ref_com_letras(self):
        item = [self.SC, "30 46", "01/11/2026", 10, "CIF", 900135, 542, None, 1, 1, 0, 0, 0]
        caminho = self.gravar([item], titulo="SÉRIE NF REF")
        from openpyxl import load_workbook
        for valor, ok in (("A1", True), ("1.", False)):
            wb = load_workbook(caminho)
            wb.active["H2"] = valor
            wb.save(caminho)
            registros, erros = snac0236.ler_planilha(caminho)
            self.assertEqual((registros[0]["serie_ref"], erros == []), (valor, ok))

    def test_regra_pela_chave(self):
        self.assertEqual(snac0236.nat_oper_da_chave(self.SC), "1949")
        self.assertEqual(snac0236.nat_oper_da_chave(self.SP), "2949")
        self.assertEqual(snac0236.nat_oper_da_chave(self.SC, "542"), "1949")
        self.assertEqual(snac0236.nat_oper_da_chave(self.SP, "5101"), "")  # outra operacao: nao mexe
        self.assertEqual(snac0236.nat_oper_da_chave("", "542"), "")
        self.assertEqual(snac0236.nat_oper_da_chave(self.SC, "599"), "1102")
        self.assertEqual(snac0236.nat_oper_da_chave(self.SP, "599"), "2102")
        for titulo in ("NAT OPER", "Nat Oper", "NAT. OPER", "Natureza de Operação"):
            self.assertEqual(snac0236.chave_coluna(titulo), "nat_oper", titulo)
        self.assertIsNone(snac0236.chave_coluna("NAT"))

    def test_planilha_preenchida_manda(self):
        caminho = self.gravar([
            [self.SC, "30 46", "01/11/2026", 10, "CIF", 900135, 542, 2949, 1, 1, 0, 0, 0],  # diverge da chave: vale a planilha
            [None, None, None, None, None, 900266, 599, None, 1, 1, 0, 0, 0],  # em branco: vale a chave da nota (SC)
            [self.SP, "30 46", "01/11/2026", 10, "CIF", 900135, 5101, 1102, 1, 1, 0, 0, 0],
        ])
        _, notas, erros = snac0236.carregar(caminho)
        self.assertEqual(erros, [])
        self.assertEqual([[i["nat_oper"] for i in n["itens"]] for n in notas], [["2949", "1102"], ["1102"]])

    def test_nat_oper_invalido(self):
        caminho = self.gravar([[self.SC, "30 46", "01/11/2026", 10, "CIF", 900135, 599, "11 02", 1, 1, 0, 0, 0]])
        _, _notas, erros = snac0236.carregar(caminho)
        self.assertTrue(any("NAT OPER inválido" in e for e in erros), erros)

    def test_planilha_sem_a_coluna(self):
        caminho = Planilha.gravar(self, [[self.SP, "30 46", "01/11/2026", 10, "CIF", 900135, 542, 1, 1, 0, 0, 0]])
        _, notas, erros = snac0236.carregar(caminho)
        self.assertEqual(erros, [])
        self.assertEqual(notas[0]["itens"][0]["nat_oper"], "2949")

    def srp_542(self):
        """SRP com a grade de tributos da 542 (so ICMS S/ TRANSFERENCIA); usar com `ambiente(srp, palavras=PALAVRAS_542)`."""
        return SRP0236(transferencia=True, extras_rateio=3)  # no SRP real o Ident veio no 11o Enter (log de 24/11/2026)

    def test_digita_no_srp_so_na_542(self):
        srp = self.srp_542()
        notas = [nota(self.SC, [item("900135", oper="542"), item("900266", oper="542")]),
                 nota(self.SP, [item("900135", oper="542")])]
        notas[1]["itens"][0]["linha"] = 4
        with ambiente(srp, palavras=PALAVRAS_542):
            codigo, avisos, _ = rodar(srp, notas)
        self.assertEqual(codigo, 0, avisos)
        a, b = srp.integradas
        self.assertEqual((a["oper0"], a["natoper0"], a["qtd0"]), ("542", "1949", "2"))  # o 1102 do SRP foi apagado
        self.assertEqual((a["natoper1"], a["qtd1"]), ("1949", "2"))
        self.assertEqual((b["natoper0"], b["qtd0"]), ("2949", "2"))

    def test_outra_operacao_nao_mexe_no_nat_oper(self):
        srp = SRP0236()
        srp.lov_natoper = True  # so abriria com um Nat Oper digitado
        notas = [nota(self.SC, [item("900135", oper="5101"), item("900266", oper="5101")])]
        self.assertIn("(Nat Oper sem mexer)", snac0236.descrever(notas[0]))
        with ambiente(srp):
            codigo, avisos, _ = rodar(srp, notas)
        self.assertEqual(codigo, 0, avisos)
        a = srp.integradas[0]
        self.assertEqual((a["qtd0"], a["qtd1"], srp.oks_natureza), ("2", "2", 0))
        self.assertFalse([n for n in a if n.startswith("natoper")])  # o Nat Oper que o SRP trouxe fica
        self.assertEqual(a["t114ident0"], "0")  # linha ICMS TERCEIROS, como antes

    def test_janela_natureza_de_operacao_fecha_com_enter(self):
        """Enter depois do 1949 abre a lista "Natureza de Operacao" com o cursor parado no Nat Oper (print de 24/11/2026):
        Enter na lista (= OK; no SRP real o OK nunca foi lido pelo OCR), Enter ate o Qtd.Fiscal."""
        srp = self.srp_542()
        srp.lov_natoper = True
        with ambiente(srp, palavras=PALAVRAS_542) as pasta:
            codigo, avisos, _ = rodar(srp, [nota(self.SC, [item("900135", oper="542"), item("900266", oper="542")])])
            log = core.sem_acentos(next(pasta.glob("*snac0236.log")).read_text(encoding="utf-8"))
        self.assertEqual((codigo, len(srp.integradas)), (0, 1), avisos)
        self.assertEqual((srp.oks_natureza, srp.enters_natureza), (0, 2), avisos)
        self.assertIn("Natureza de Operacao: dei Enter", log)
        a = srp.integradas[0]
        self.assertEqual((a["natoper0"], a["qtd0"], a["natoper1"], a["qtd1"]), ("1949", "2", "1949", "2"))

    def test_janela_natureza_ok_ja_desce_para_o_qtd(self):
        srp = self.srp_542()
        srp.lov_natoper, srp.lov_desce = True, True
        with ambiente(srp, palavras=PALAVRAS_542):
            codigo, avisos, _ = rodar(srp, [nota(self.SP, [item("900135", oper="542")])])
        self.assertEqual((codigo, len(srp.integradas)), (0, 1), avisos)
        self.assertEqual(srp.enters_natureza, 1)
        self.assertEqual((srp.integradas[0]["natoper0"], srp.integradas[0]["qtd0"]), ("2949", "2"))

    def test_janela_natureza_sem_o_ok_lido_fecha_com_enter(self):
        srp = self.srp_542()
        srp.lov_natoper, srp.sem_ok_nat = True, True
        with ambiente(srp, palavras=PALAVRAS_542):
            codigo, avisos, _ = rodar(srp, [nota(self.SC, [item("900135", oper="542")])])
        self.assertEqual((codigo, len(srp.integradas)), (0, 1), avisos)
        self.assertEqual((srp.oks_natureza, srp.enters_natureza), (0, 1))
        self.assertEqual(srp.integradas[0]["qtd0"], "2")

    def test_outra_janela_depois_do_nat_oper_pausa(self):
        srp = self.srp_542()
        srp.janela_no_enter = {"natoper": [("Erro", 300, 450, 40, 12), ("qualquer", 345, 450, 70, 12)]}
        with ambiente(srp, palavras=PALAVRAS_542):
            codigo, avisos, _ = rodar(srp, [nota(self.SC, [item("900135", oper="542")])], com_continuar=False)
        self.assertEqual(codigo, 1)
        self.assertTrue(any("apareceu uma janela do SRP depois do Nat Oper ('erro qualquer')" in a for a in avisos), avisos)
        self.assertEqual(srp.integradas, [])

    def test_rateio_da_542_zera_a_linha_icms_s_transferencia(self):
        """OPER SPM 542: a grade de tributos so tem a linha ICMS S/ TRANSFERENCIA (cod. 101; Ident 2, Base 250.00 e
        Aliquota .0000 vindos do SRP; print de 24/11/2026). Sem imposto na planilha: Ident 0, Base 0 e Aliquota 0 nela."""
        srp = self.srp_542()
        with ambiente(srp, palavras=PALAVRAS_542) as pasta:
            codigo, avisos, _ = rodar(srp, [nota(self.SC, [item("900135", oper="542")])])
            log = core.sem_acentos(next(pasta.glob("*snac0236.log")).read_text(encoding="utf-8"))
        self.assertEqual((codigo, len(srp.integradas)), (0, 1), avisos)
        nota_srp = srp.integradas[0]
        self.assertEqual({n: v for n, v in nota_srp.items() if n.startswith("t")},
                         {"t101ident0": "0", "t101base0": "0", "t101aliquota0": "0"})
        self.assertIn("ICMS S/ TRANSFERENCIA: cheguei no Ident Tributo", log)
        self.assertNotIn("rateio", json.loads((pasta / "posicoes_0236.json").read_text()))  # so a "rateio_transferencia"

    def test_rateio_da_542_posicoes_salvas_de_outra_tela(self):
        """26/11/2026, outra maquina: posicoes salvas de uma tela diferente; o foco chegou no Ident fora delas e os Enter
        passaram por Ident, Base e Aliquota sem digitar. Agora descarta as salvas, le a tela e zera."""
        srp = self.srp_542()
        with ambiente(srp, palavras=PALAVRAS_542) as pasta:
            rodar(srp, [nota(self.SC, [item("900135", oper="542")])])
            salvo = json.loads((pasta / "posicoes_0236.json").read_text())
        velho = {k: [v[0], v[1] + 45, v[2], v[3] + 45] if isinstance(v, list) and len(v) == 4 else v
                 for k, v in salvo["rateio_transferencia"].items()}
        srp = self.srp_542()
        with ambiente(srp, palavras=PALAVRAS_542) as pasta:
            (pasta / "posicoes_0236.json").write_text(json.dumps({**salvo, "rateio_transferencia": velho}))
            codigo, avisos, _ = rodar(srp, [nota(self.SC, [item("900135", oper="542")])])
            log = core.sem_acentos(next(pasta.glob("*snac0236.log")).read_text(encoding="utf-8"))
        self.assertEqual((codigo, len(srp.integradas)), (0, 1), avisos)
        self.assertEqual({n: v for n, v in srp.integradas[0].items() if n.startswith("t")},
                         {"t101ident0": "0", "t101base0": "0", "t101aliquota0": "0"})
        self.assertIn("posicoes salvas nao batem", log)

    def test_rateio_da_542_sem_os_titulos_base_e_aliquota(self):
        """26/11/2026, tela pequena: o OCR nao leu Base/Aliquota; o campo vai pela ordem do Enter (Ident, Base, Aliquota)."""
        srp = self.srp_542()
        palavras = [p for p in PALAVRAS_542 if not (p[2] == 575 and p[0] in ("Base", "Calculo", "Aliquota"))]
        with ambiente(srp, palavras=palavras) as pasta:
            codigo, avisos, _ = rodar(srp, [nota(self.SC, [item("900135", oper="542")])])
            log = core.sem_acentos(next(pasta.glob("*snac0236.log")).read_text(encoding="utf-8"))
        self.assertEqual((codigo, len(srp.integradas)), (0, 1), avisos)
        self.assertEqual({n: v for n, v in srp.integradas[0].items() if n.startswith("t")},
                         {"t101ident0": "0", "t101base0": "0", "t101aliquota0": "0"})
        self.assertIn("campo pela ordem do Enter", log)

    def test_rateio_da_542_posicoes_salvas_e_sem_ler_antes_da_janela(self):
        """Velocidade (24/11/2026: ~19 s por nota lendo a tela inteira): antes da barra da janela Rateios nao le a tela;
        a 2a nota da 542 usa as posicoes da 1a (conferidas num recorte); as da grade do ICMS TERCEIROS ficam no arquivo."""
        srp = self.srp_542()
        notas = [nota(self.SC, [item("900135", oper="542")]), nota(self.SP, [item("900135", oper="542")])]
        notas[1]["itens"][0]["linha"] = 3
        with ambiente(srp, palavras=PALAVRAS_542) as pasta:
            (pasta / "posicoes_0236.json").write_text(json.dumps({"janela": [1366, 768], "rateio": {"terceiros": [1, 2, 3, 4]}}))
            codigo, avisos, _ = rodar(srp, notas)
            log = core.sem_acentos(next(pasta.glob("*snac0236.log")).read_text(encoding="utf-8"))
            salvo = json.loads((pasta / "posicoes_0236.json").read_text())
        self.assertEqual((codigo, len(srp.integradas)), (0, 2), avisos)
        self.assertEqual(log.count("Rateio lido no Enter"), 1)  # so na 1a nota
        self.assertIn("ICMS S/ TRANSFERENCIA conferido no recorte", log)
        self.assertIn("Enter 8: sem a janela do Rateio na tela; nao leio ainda", log)
        self.assertEqual(log.count("leitura da tela procurando o Rateio"), 1)
        self.assertEqual(salvo["rateio"], {"terceiros": [1, 2, 3, 4]})  # a grade das outras operacoes continua salva
        self.assertIn("terceiros", salvo["rateio_transferencia"])
        self.assertEqual([n["t101ident0"] for n in srp.integradas], ["0", "0"])

    def test_rateio_da_542_zera_a_dif_aliquotas_sem_imposto(self):
        """Linha 108 DIF. ALIQUOTAS antes da ICMS S/ TRANSFERENCIA (Ident 2, Base 300.00, Aliquota 5.0000 do SRP; print de
        26/11/2026): sem imposto na planilha, Ident, Base e Aliquota 0 nas duas linhas; a 2a nota usa as posicoes salvas."""
        srp = self.srp_542()
        srp.linhas_tributo = {"108": 600, "101": 630}
        srp.iniciais.update({"t108ident": "2", "t108base": "300.00", "t108aliquota": "5.0000"})
        notas = [nota(self.SC, [item("900135", oper="542")]), nota(self.SP, [item("900135", oper="542")])]
        notas[1]["itens"][0]["linha"] = 3
        with ambiente(srp, palavras=PALAVRAS_DIF) as pasta:
            codigo, avisos, _ = rodar(srp, notas)
            log = core.sem_acentos(next(pasta.glob("*snac0236.log")).read_text(encoding="utf-8"))
        self.assertEqual((codigo, len(srp.integradas)), (0, 2), avisos)
        for nota_srp in srp.integradas:
            self.assertEqual({n: v for n, v in nota_srp.items() if n.startswith("t")},
                             {f"t{cod}{c}0": "0" for cod in ("108", "101") for c in ("ident", "base", "aliquota")})
        self.assertEqual(log.count("DIF. ALIQUOTAS no Rateio"), 2, log)

    def test_dif_aliquotas_com_cst_e_campo_sem_cor_antes_da_base(self):
        """31/12/2026: a grade ganhou "Classificação Tributária"; na linha 108, depois do Ident o Enter para no CST
        (estreito, fora das colunas digitadas) e num campo sem ciano antes da Base. So Enter neles, nada digitado."""
        codigo, avisos, srp = self.rodar_dif_com_cst()
        self.assertEqual((codigo, len(srp.integradas)), (0, 1), avisos)
        self.assertEqual({n: v for n, v in srp.integradas[0].items() if n.startswith("t")},
                         {f"t{cod}{c}0": "0" for cod in ("108", "101") for c in ("ident", "base", "aliquota")})

    def test_dif_aliquotas_na_duvida_pausa_sem_digitar_no_cst(self):
        sem_titulo = [p for p in PALAVRAS_DIF if "base" not in p[0].lower() and "calc" not in p[0].lower()]
        self.assertLess(len(sem_titulo), len(PALAVRAS_DIF))
        for palavras, sem_cor in ((sem_titulo, ("t108classe",)), (PALAVRAS_DIF, ("t108classe", "t108aliquota"))):
            with self.subTest(sem_cor=sem_cor):
                _, avisos, srp = self.rodar_dif_com_cst(palavras, sem_cor)
                self.assertIn("PAUSADO", " ".join(avisos))
                self.assertNotIn("t108cst0", srp.atual)

    def rodar_dif_com_cst(self, palavras=PALAVRAS_DIF, sem_cor=("t108classe",)):
        class ComCst(SRP0236):
            def campos(self):
                cab, rateio = super().campos()
                i = rateio.index("t108ident") + 1
                return cab, rateio[:i] + ["t108cst", "t108classe"] + rateio[i:]

            def onde(self):
                cab, rateio = self.campos()
                j = (self.indice - len(cab)) % (1 + len(rateio))
                nome = rateio[j - 1] if self.indice >= len(cab) and j else None
                if nome in ("t108cst", "t108classe"):
                    return f"{nome}0", (900, 600, 908, 612)  # estreito, a direita do Ident
                return super().onde()

            def caixa(self, _janela=None):
                return None if (self.onde()[0] or "").startswith(sem_cor) else super().caixa(_janela)

        base = self.srp_542()
        srp = ComCst(transferencia=True)
        srp.__dict__.update({k: v for k, v in base.__dict__.items() if k != "lock"})
        srp.linhas_tributo = {"108": 600, "101": 630}
        srp.iniciais.update({"t108ident": "2", "t108base": "300.00", "t108aliquota": "5.0000"})
        with ambiente(srp, palavras=palavras):
            codigo, avisos, _ = rodar(srp, [nota(self.SC, [item("900135", oper="542")])])
        return codigo, avisos, srp

    def test_rateio_da_542_com_imposto_nao_mexe_na_dif_aliquotas(self):
        srp = self.srp_542()
        srp.linhas_tributo = {"108": 600, "101": 630}
        with ambiente(srp, palavras=PALAVRAS_DIF):
            codigo, avisos, _ = rodar(srp, [nota(self.SC, [item("900135", oper="542", icms_t="300.00",
                                                                  aliq="5")])])
        self.assertEqual((codigo, len(srp.integradas)), (0, 1), avisos)
        tributos = {n: v for n, v in srp.integradas[0].items() if n.startswith("t")}
        self.assertFalse([n for n in tributos if n.startswith("t108")], tributos)
        self.assertEqual(tributos["t101ident0"], "1")

    def test_rateio_com_a_janela_frm_40815(self):
        """26/11/2026: as vezes a janela "FRM-40815: Variable GLOBAL.CD_EMPRESA_1 does not exist." abre por cima da grade
        de tributos, foco ja no Ident. O robo clica no OK e zera a linha 101 (e a DIF. ALIQUOTAS) como sempre."""
        for linhas, palavras in (({"101": 600}, PALAVRAS_542), ({"108": 600, "101": 630}, PALAVRAS_DIF)):
            with self.subTest(linhas=list(linhas)):
                srp = self.srp_542()
                srp.linhas_tributo, srp.frm_rateio = linhas, 1
                srp.iniciais.update({"t108ident": "2", "t108base": "300.00", "t108aliquota": "5.0000"})
                with ambiente(srp, palavras=palavras) as pasta:
                    codigo, avisos, _ = rodar(srp, [nota(self.SC, [item("900135", oper="542")])])
                    log = core.sem_acentos(next(pasta.glob("*snac0236.log")).read_text(encoding="utf-8"))
                self.assertEqual((codigo, len(srp.integradas), srp.oks_frm, srp.enters_frm), (0, 1, 1, 0), avisos)
                self.assertEqual({n: v for n, v in srp.integradas[0].items() if n.startswith("t")},
                                 {f"t{cod}{c}0": "0" for cod in linhas for c in ("ident", "base", "aliquota")})
                self.assertIn("FRM-40815 no Rateio: fechei (clique", log)

    def test_rateio_com_a_janela_frm_40815_sem_o_ok_lido(self):
        srp = self.srp_542()
        srp.frm_rateio, srp.sem_ok_frm = 1, True
        with ambiente(srp, palavras=PALAVRAS_542):
            codigo, avisos, _ = rodar(srp, [nota(self.SC, [item("900135", oper="542")])])
        self.assertEqual((codigo, srp.oks_frm, srp.enters_frm), (0, 0, 1), avisos)
        self.assertEqual(srp.integradas[0]["t101ident0"], "0")

    def test_rateio_sem_a_barra_le_a_tela_mais_tarde(self):
        srp = self.srp_542()
        srp.extras_rateio, srp.rateio_sem_barra = 6, True  # barra nao achada: le do 11o Enter em diante
        with ambiente(srp, palavras=PALAVRAS_542):
            codigo, avisos, _ = rodar(srp, [nota(self.SC, [item("900135", oper="542")])])
        self.assertEqual((codigo, len(srp.integradas)), (0, 1), avisos)
        self.assertEqual(srp.integradas[0]["t101ident0"], "0")

    def test_rateio_da_542_sem_a_linha_pausa(self):
        srp = self.srp_542()
        with ambiente(srp):  # tela com a linha ICMS TERCEIROS: nao e a da 542
            codigo, avisos, _ = rodar(srp, [nota(self.SC, [item("900135", oper="542")])], com_continuar=False)
        self.assertEqual(codigo, 1)
        self.assertTrue(any("linha ICMS S/ TRANSFERENCIA" in a for a in avisos), avisos)
        self.assertEqual(srp.integradas, [])

    def test_rotulo_nat_oper_junto_do_dm(self):
        palavras = [p for p in PALAVRAS if p[0] != "Oper"] + [("Oper", 990, 400, 30, 12), ("DM", 1022, 400, 12, 12)]
        rotulos = snac0236.localizar_rotulos(palavras)
        self.assertEqual(rotulos["nat_oper"][:3], (990, 400, 1034))
        self.assertTrue(snac0236.posicao_ok("nat_oper", (975, 430, 1035, 442), rotulos))
        self.assertTrue(snac0236.natureza_operacao(snac0236.normalizar("Natureza de Operação Find 1949% Cód. Descrição")))


class Logs(unittest.TestCase):
    """Conferir a planilha com os logs (usuario, 09/11/2026); numeros ficticios."""
    LOG = ("10:00:01 +  0.1s OK Nota ...000001 (linha 2): 1 item(ns) em 40.0s; integrada com sucesso.\n"
           "10:01:00 +  0.1s Nota ...000002: o SRP disse que o Documento Recebimento ja existe; apaguei a Chave e pus "
           "'.' no fim da Serie.\n"
           "10:01:40 +  0.1s OK Nota ...000002 (linhas 3-4): 2 item(ns) em 70.0s; integrada com sucesso.\n"
           "10:02:00 +  0.1s OK Nota ...000003 (linha 5): terminada a mao.\n"
           "10:03:00 +  0.1s OK Nota ...000004 (linha 6): 1 item(ns) em 41.0s.\n")

    def test_notas_nos_logs(self):
        with tempfile.TemporaryDirectory() as pasta:
            pasta = pathlib.Path(pasta)
            (pasta / "20261109-100000-snac0236.log").write_text(self.LOG, encoding="utf-8")
            (pasta / "20261109-100000.log").write_text("OK Nota ...000009 (linha 2): x; integrada com sucesso.", encoding="utf-8")
            logs = snac0236.notas_nos_logs(pasta)
        self.assertEqual(set(logs), {"000001", "000002", "000003", "000004"})  # so os logs da SNAC0236
        self.assertTrue(logs["000001"]["sucesso"] and not logs["000001"]["serie_ponto"])
        self.assertTrue(logs["000002"]["sucesso"] and logs["000002"]["serie_ponto"])
        self.assertEqual((logs["000003"]["a_mao"], logs["000003"]["sucesso"]), (True, False))
        self.assertEqual((logs["000004"]["sem_confirmacao"], logs["000004"]["sucesso"]), (True, False))
        self.assertEqual(logs["000001"]["quando"], "09/11 10:00")

    def test_notas_nos_logs_com_acento(self):
        """Logs da v1.14.0 em diante tem acento ('terminada a mão', 'já existe'): o Conferir le igual aos antigos."""
        log = (self.LOG.replace("terminada a mao", "terminada a mão").replace("ja existe", "já existe")
               .replace("Serie", "Série"))
        self.assertNotEqual(log, self.LOG)
        with tempfile.TemporaryDirectory() as pasta:
            pasta = pathlib.Path(pasta)
            (pasta / "20261120-100000-snac0236.log").write_text(log, encoding="utf-8")
            logs = snac0236.notas_nos_logs(pasta)
        self.assertTrue(logs["000002"]["sucesso"] and logs["000002"]["serie_ponto"])
        self.assertEqual((logs["000003"]["a_mao"], logs["000003"]["sucesso"]), (True, False))

    def test_notas_nos_logs_compactados(self):
        """Logs com mais de 2 dias ficam no zip do mes: o Conferir le dentro dele."""
        import zipfile
        with tempfile.TemporaryDirectory() as pasta:
            pasta = pathlib.Path(pasta)
            with zipfile.ZipFile(pasta / "arquivo-202611.zip", "w") as zipado:
                zipado.writestr("20261101-100000-snac0236.log", self.LOG)
            (pasta / "20261109-100000-snac0236.log").write_text(
                "OK Nota ...000007 (linha 9): 1 item(ns) em 40.0s; integrada com sucesso.", encoding="utf-8")
            logs = snac0236.notas_nos_logs(pasta)
        self.assertEqual(set(logs), {"000001", "000002", "000003", "000004", "000007"})
        self.assertEqual((logs["000001"]["quando"], logs["000007"]["quando"]), ("01/11 10:00", "09/11 10:00"))

    def test_negocio_invalido_nao_conta_como_interrompida(self):
        log = ("10:00:00 +  0.1s   nota ...000001: clique 1 em Integrar em (500, 300)\n"
               "10:00:05 +  0.1s Nota ...000001 (linha 2): o SRP mostrou 'NEGÓCIO INVÁLIDO P/FILIAL/CCU' (dei OK); nota marcada como Erro.\n")
        with tempfile.TemporaryDirectory() as pasta:
            (pathlib.Path(pasta) / "20261215-100000-snac0236.log").write_text(log, encoding="utf-8")
            logs = snac0236.notas_nos_logs(pathlib.Path(pasta))
        self.assertFalse(logs["000001"]["interrompida"])

    def test_notas_nos_logs_interrompidas(self):
        """Clique em Integrar sem "OK Nota" depois = pode estar integrada; um OK posterior (mesmo em outro log) resolve."""
        clique = "10:00:00 +  0.1s   nota ...{}: clique 1 em Integrar em (500, 300)\n"
        ok = "10:00:30 +  0.1s OK Nota ...{} (linha 2): 1 item(ns) em 40.0s; integrada com sucesso.\n"
        with tempfile.TemporaryDirectory() as pasta:
            pasta = pathlib.Path(pasta)
            (pasta / "20261109-100000-snac0236.log").write_text(
                clique.format("000001") + ok.format("000001") + clique.format("000002") + clique.format("000003"), encoding="utf-8")
            (pasta / "20261110-100000-snac0236.log").write_text(ok.format("000003"), encoding="utf-8")
            logs = snac0236.notas_nos_logs(pasta)
        self.assertEqual({s: n["interrompida"] for s, n in logs.items()}, {"000001": False, "000002": True, "000003": False})

    def test_conferir_com_logs(self):
        def n(sufixo, verde):
            return {"chave": "1" * 38 + sufixo, "itens": [{"linha": int(sufixo), "verde": verde}]}
        logs = {"000001": {"sucesso": True, "a_mao": False, "sem_confirmacao": False, "serie_ponto": False},
                "000002": {"sucesso": True, "a_mao": False, "sem_confirmacao": False, "serie_ponto": True},
                "000003": {"sucesso": False, "a_mao": True, "sem_confirmacao": False, "serie_ponto": False}}
        notas = [n("000001", False), n("000002", True), n("000003", True), n("000005", True), n("000006", False)]
        achado = snac0236.conferir_com_logs(notas, logs)
        sufixos = {k: [x["chave"][-6:] for x in v] for k, v in achado.items()}
        self.assertEqual(sufixos, {"nao_pintadas": ["000001"], "sem_confirmacao": ["000003"],
                                   "fora_dos_logs": ["000005"], "serie_ponto": ["000002"]})

    def test_registrar_no_log_depois_da_execucao(self):
        srp = SRP0236()
        with ambiente(srp) as pasta:
            rodar(srp, [nota(CHAVE_A, [item("900135")])])
            snac0236.registrar_no_log("  pintura: Planilha: linha(s) 2 pintada(s) de verde (arquivo gravado)")
            texto = core.sem_acentos(next(pasta.glob("*-snac0236.log")).read_text(encoding="utf-8"))
        self.assertTrue(texto.rstrip().endswith("pintura: Planilha: linha(s) 2 pintada(s) de verde (arquivo gravado)"))


class PassoAPasso(unittest.TestCase):
    def test_anuncia_e_espera_cada_acao(self):
        srp = SRP0236()
        inicio = __import__("time").time()
        with ambiente(srp):
            codigo, avisos, _ = rodar(srp, [nota(CHAVE_A, [item("900135")])], intervalo=0.01)
        self.assertEqual(codigo, 0, avisos)
        passos = [a for a in avisos if a.startswith("Passo a passo:")]
        enters = sum(n for _, n in snac0236.SEQ_CABECALHO + snac0236.SEQ_ITEM)
        # 11 campos + 4 do ICMS TERCEIROS, os Enter combinados, os Enter ate o Rateio e na linha, Tributos OK e Integrar
        self.assertGreater(len(passos), 15 + enters + 2)
        self.assertIn("Passo a passo: clicar em Tributos OK", passos)
        self.assertIn("Passo a passo: digitar '30' em Filial Fisica (1a parte)", passos)
        self.assertEqual(passos[-9:], ["Passo a passo: clicar em Integrar"]
                         + [f"Passo a passo: Enter {i} de 7 depois do Integrar" for i in range(1, 8)]
                         + ["Passo a passo: clicar em Integrar de novo"])
        self.assertGreater(__import__("time").time() - inicio, 0.01 * len(passos) * 0.9)


class Tela(unittest.TestCase):
    def test_foco_data_selecionada_com_texto(self):
        # Data Emissao preenchida pelo SRP: sem ciano, fundo azul da selecao com a data em branco por cima
        imagem = Image.new("RGB", (800, 300), "white")
        imagem.paste((72, 100, 141), (400, 100, 560, 138))
        for x in range(410, 550, 7):  # tracos brancos do texto
            imagem.paste((255, 255, 255), (x, 108, x + 2, 130))
        caixa = snac0236.foco_unido(imagem)
        self.assertGreaterEqual(caixa[3] - caixa[1], 30, caixa)  # o campo inteiro, nao so uma faixa no alto
        self.assertLessEqual(abs((caixa[1] + caixa[3]) / 2 - 119), 3, caixa)

    def test_foco_data_selecionada_tela_pequena(self):
        # Citrix em 1366x768 (05/11/2026): campo de 14 px, selecao de 11 px e a data em tracos brancos de 1 px
        imagem = Image.new("RGB", (1366, 768), "white")
        imagem.paste((72, 100, 141), (300, 0, 1366, 1))  # borda da janela no mesmo azul: nao conta
        imagem.paste((72, 100, 141), (140, 212, 190, 223))
        for x in range(142, 188, 3):  # digitos: tracos verticais de 1 px
            imagem.paste((255, 255, 255), (x, 214, x + 1, 221))
        imagem.paste((255, 255, 255), (142, 217, 188, 218))  # e um horizontal no meio
        caixa = snac0236.foco_unido(imagem)
        self.assertIsNotNone(caixa)
        self.assertLessEqual(abs((caixa[1] + caixa[3]) / 2 - 217.5), 2, caixa)
        self.assertLessEqual(abs(caixa[0] - 140), 3, caixa)
        self.assertLessEqual(abs(caixa[2] - 190), 3, caixa)

    def test_foco_unido(self):
        imagem = Image.new("RGB", (400, 100), "white")
        for x0, x1 in ((50, 60), (140, 160)):  # sobras do ciano a esquerda e a direita do texto selecionado
            imagem.paste((0, 255, 255), (x0, 20, x1, 40))
        imagem.paste((0, 255, 255), (300, 2, 330, 4))  # traco fino no alto da tela: nao e foco
        caixa = snac0236.foco_unido(imagem)
        self.assertLessEqual(caixa[0], 52)
        self.assertGreaterEqual(caixa[2], 157)
        self.assertIsNone(snac0236.foco_unido(Image.new("RGB", (50, 50), "white")))
        selecionado = Image.new("RGB", (400, 100), "white")  # campo branco com o texto selecionado (Data preenchida)
        selecionado.paste((72, 100, 141), (60, 20, 160, 40))
        selecionado.paste((72, 100, 141), (0, 0, 1, 100))  # borda de 1 px da janela, mesmo azul: nao e foco
        caixa = snac0236.foco_unido(selecionado)
        self.assertTrue(caixa and caixa[0] <= 64 and caixa[2] >= 156, caixa)

    def test_rotulo_mais_perto_a_esquerda(self):
        rotulos, lista = snac0236.localizar_rotulos(PALAVRAS), snac0236.frases(PALAVRAS)
        longe = (150, 160, 190, 172)  # Data com o comeco um pouco afastado do rotulo
        self.assertTrue(snac0236.posicao_ok("data", longe, rotulos, None, lista))
        self.assertFalse(snac0236.posicao_ok("data", (260, 160, 300, 172), rotulos, None, lista))  # campo Entrada
        self.assertFalse(snac0236.posicao_ok("valor_total", (700, 185, 760, 195), rotulos, None, lista))  # longe demais
        self.assertFalse(snac0236.posicao_ok("data", None, rotulos, None, lista))

    def test_rotulos(self):
        rotulos = snac0236.localizar_rotulos(PALAVRAS)
        self.assertEqual(set(rotulos), {"chave", "filial", "data", "valor_total", "frete", "item", "integrar", "oper", "nat_oper", "qtd", "unit"})
        self.assertEqual(rotulos["item"][:2], (240, 400))  # cabecalho da coluna, nao o titulo "Item Documento Recebimento"
        self.assertEqual(rotulos["frete"][:2], (10, 220))  # rotulo, nao o botao "Coleta Frete"
        self.assertTrue(snac0236.posicao_ok("chave", CAIXAS["chave"], rotulos))
        self.assertFalse(snac0236.posicao_ok("chave", CAIXAS["data"], rotulos))
        self.assertTrue(snac0236.posicao_ok("filial2", CAIXAS["filial2"], rotulos, CAIXAS["filial1"]))
        self.assertIsNone(snac0236.posicao_ok("data", CAIXAS["data"], {}))
        lista = snac0236.frases(PALAVRAS)
        self.assertEqual(snac0236.onde_esta(CAIXAS["frete"], lista), "frete")
        self.assertEqual(snac0236.onde_esta((235, 430, 290, 442), lista), "tem")


class RateioTelaPequena(unittest.TestCase):
    def test_ident_pelo_tributo_sozinho(self):
        # 1366x768 (05/11/2026): o OCR leu so a 2a linha do titulo "Ident / Tributo"
        palavras = [("Nome", 147, 408, 30, 9), ("Tributo", 180, 408, 29, 9), ("Tributo", 272, 408, 33, 9),
                    ("Tribut", 454, 407, 32, 10), ("Base", 524, 412, 30, 9), ("Calculo", 557, 412, 39, 9)]
        self.assertEqual(snac0236.localizar_rateio(palavras)["ident"], (272, 408, 305, 417))

    def test_junta_leituras_em_tela_pequena(self):
        leituras = {2: [("ICMS", 59, 467, 30, 8), ("TERCEIROS", 92, 467, 78, 8), ("Base", 524, 412, 30, 9),
                        ("Calculo", 557, 412, 39, 9), ("Aliquota", 613, 413, 38, 9), ("Lancamento", 700, 413, 57, 11),
                        ("Tributos", 365, 563, 40, 8), ("OK", 408, 563, 14, 8)],
                    4: [("Ident", 278, 393, 23, 8)]}
        imagem = Image.new("RGB", (1366, 768), "white")
        with mock.patch.object(core, "palavras_tela", lambda img, t, escala=2: leituras[escala]):
            achados = snac0236.ler_rateio(imagem, None)
        self.assertEqual(set(achados), {"terceiros", "ident", "base", "aliquota", "lancamento", "tributos_ok"})
        self.assertEqual(achados["ident"], (278, 393, 301, 401))

    def test_descricao_do_3o_item_nao_e_o_ident(self):
        # 1366x768 (06/11/2026): no Enter 7 o foco vai a Descricao do 3o item, na altura da linha ICMS TERCEIROS do
        # Rateio salvo; tomada pelo Ident, a conferencia falhava e o robo lia a tela inteira (~11 s a mais)
        salvo = {"terceiros": (59, 467, 170, 475), "base": (524, 412, 596, 421), "aliquota": (613, 413, 651, 422),
                 "lancamento": (700, 413, 757, 424), "ident": (275, 413, 307, 421), "tributos_ok": (367, 567, 424, 575)}
        descricao, ident = (203, 457, 410, 468), (275, 465, 302, 476)
        self.assertTrue(snac0236.na_linha(descricao, salvo["terceiros"]))  # mesma altura: so a largura separa
        self.assertFalse(snac0236.celula_ident(descricao, salvo))
        self.assertTrue(snac0236.celula_ident(ident, salvo))


class TituloAcima(unittest.TestCase):
    def recorte(self, caixa, topo_linha1=None):
        from PIL import Image
        tamanhos, original = [], snac0236.core.palavras_tela
        snac0236.core.palavras_tela = lambda img, _t, **_k: tamanhos.append(img.size) or [("icms", 0, 0, 10, 5)]
        try:
            self.assertEqual(snac0236.titulo_acima(Image.new("RGB", (1366, 768)), caixa, "tess", topo_linha1), "icms")
        finally:
            snac0236.core.palavras_tela = original
        return tamanhos[0]

    def test_3o_item_le_ate_acima_da_1a_linha(self):
        # 1366x768 (06/11/2026): linhas da grade a cada 18 px, campo de 10 px; 1a linha em 421, 3a em 457
        self.assertEqual(self.recorte((710, 421, 800, 431)), (110, 38))  # 1o item: 4 alturas acima, como antes
        self.assertEqual(self.recorte((710, 457, 800, 467), topo_linha1=421), (110, 74))  # 3o: desde 4 alturas acima da 1a


class BordaLidaComoTexto(unittest.TestCase):
    def test_sublinhado_entre_rotulo_e_chave_nao_barra(self):
        # fora do Citrix (26/11/2026): a borda do campo virou '_' no OCR, entre o rotulo e a Chave
        original, lidas = snac0236.core.palavras_tela, []
        snac0236.core.palavras_tela = lambda img, _t, **_k: [("Chave", 10, 100, 40, 12), ("Acesso", 55, 100, 50, 12),
                                                              ("_", 150, 102, 8, 10)]
        try:
            from PIL import Image
            rotulos = snac0236.ler_rotulos(Image.new("RGB", (500, 200)), "tess", lidas)
        finally:
            snac0236.core.palavras_tela = original
        self.assertTrue(snac0236.posicao_ok("chave", (165, 99, 400, 113), rotulos, None, lidas))


class TempoPrevisto(unittest.TestCase):
    def notas(self, *itens):
        return [{"itens": [{}] * n} for n in itens]

    def test_sem_nota_feita_usa_os_tempos_de_referencia(self):
        faltam = self.notas(1, 2, 1)
        esperado = 3 * snac0236.SEG_NOTA + snac0236.SEG_ITEM_EXTRA
        self.assertEqual(snac0236.tempo_previsto([], faltam, 0), esperado)

    def test_ritmo_medido_corrige_a_referencia(self):
        feitas, faltam = self.notas(1, 1), self.notas(1, 3)
        # 2 notas de 1 item levaram o dobro da referencia: o resto tambem vai levar o dobro
        gasto = 2 * 2 * snac0236.SEG_NOTA
        esperado = 2 * (2 * snac0236.SEG_NOTA + 2 * snac0236.SEG_ITEM_EXTRA)
        self.assertAlmostEqual(snac0236.tempo_previsto(feitas, faltam, gasto), esperado)

    def test_texto_duracao(self):
        self.assertEqual(snac0236.texto_duracao(6720), "~1 h 52 min")
        self.assertEqual(snac0236.texto_duracao(840), "~14 min")
        self.assertEqual(snac0236.texto_duracao(42), "~40 s")
        self.assertEqual(snac0236.texto_duracao(-3), "~5 s")


class NfReferencia(unittest.TestCase):
    def test_botao_ok_e_a_frase_ok_mais_baixa(self):
        self.assertEqual(snac0236.botao_ok_referencia(snac0236.frases(REFERENCIA)), BOTAO_OK_REF)
        self.assertTrue(snac0236.nf_referencia(snac0236.normalizar(" ".join(p[0] for p in REFERENCIA))))


class BarraDialogo(unittest.TestCase):
    def test_resumo_dos_tributos_variantes_do_ocr(self):
        self.assertTrue(snac0236.resumo_tributos("ae dos tributos documento confirmar cancelar"))
        self.assertTrue(snac0236.resumo_tributos("resume dos tributes do documento cofins see conftirmar | cancelar |"))
        self.assertFalse(snac0236.resumo_tributos("tributos ok integrar cancelar"))

    def test_barra_da_janela_por_cima(self):
        imagem = Image.new("RGB", (1600, 900), (240, 240, 240))
        imagem.paste((45, 132, 197), (2, 10, 1598, 40))  # barra da tela principal (largura toda): fica de fora
        imagem.paste((45, 132, 197), (300, 300, 900, 330))  # janela por cima
        imagem.paste((45, 132, 197), (100, 600, 400, 603))  # borda fina: fica de fora
        barras = snac0236.barras_dialogo(imagem)
        self.assertEqual(len(barras), 1, barras)
        self.assertLessEqual(max(abs(a - b) for a, b in zip(barras[0], (300, 300, 900, 330), strict=True)), 2, barras)
        area = snac0236.area_dialogo(imagem, barras)
        self.assertLessEqual(area[0], 300)
        self.assertGreaterEqual(area[2], 898)
        self.assertGreaterEqual(area[3], 300 + 0.6 * 600)  # janela de ate 0,6 da largura cabe no recorte

    def test_sem_janela_por_cima(self):
        imagem = Image.new("RGB", (1600, 900), (240, 240, 240))
        imagem.paste((45, 132, 197), (2, 10, 1598, 40))
        self.assertEqual(snac0236.barras_dialogo(imagem), [])


class Fluxo(unittest.TestCase):
    def test_duas_notas(self):
        srp = SRP0236()
        notas = [nota(CHAVE_A, [item("900135"), item("900266", qtd="1.25")]), nota(CHAVE_B, [item("900135")])]
        notas[1]["itens"][0]["linha"] = 4
        with ambiente(srp):
            codigo, avisos, estados = rodar(srp, notas)
        self.assertEqual(codigo, 0, avisos)
        self.assertEqual(len(srp.integradas), 2)
        self.assertEqual(srp.reintegrou, 2)  # Integrar, 7 Enter e Integrar de novo em cada nota
        a = srp.integradas[0]
        self.assertEqual((a["chave"], a["filial1"], a["filial2"], a["data"], a["valor_total"], a["frete"]),
                         (CHAVE_A, "30", "46", "01/11/2026", "47407.28", "CIF"))
        self.assertEqual((a["item0"], a["oper0"], a["qtd0"], a["unit0"], a["icms0"], a["t114ident0"]),
                         ("900135", "5101", "2", "10.5", "1.89", "0"))
        self.assertEqual((a["item1"], a["qtd1"]), ("900266", "1.25"))
        self.assertEqual(srp.integradas[1]["chave"], CHAVE_B)
        self.assertEqual(estados[-1], (4, "ok"))
        self.assertTrue(any("PAUSADO: confira a integracao" in a for a in avisos))

    def test_fora_do_citrix(self):
        """SNAC0236 aberta fora do Citrix: usa a janela em primeiro plano e confere o foco pelo titulo dela."""
        janela = simulador.Janela()
        janela.window_text = lambda: "SNAC0236 - Oracle"

        def sem_citrix(trecho):
            raise LookupError(trecho)
        srp = SRP0236()
        with ambiente(srp), mock.patch.object(core, "janela_citrix", sem_citrix), \
                mock.patch.object(core, "janela_ativa", lambda: janela), \
                mock.patch.object(core, "titulo_janela_ativa", lambda: "SNAC0236 - Oracle"):
            codigo, avisos, _ = rodar(srp, [nota(CHAVE_A, [item("900135")])])
        self.assertEqual(codigo, 0, avisos)
        self.assertEqual(len(srp.integradas), 1)
        with ambiente(srp), mock.patch.object(core, "janela_citrix", sem_citrix), \
                mock.patch.object(core, "janela_ativa", lambda: None):
            codigo, avisos, _ = rodar(srp, [nota(CHAVE_A, [item("900135")])])
        self.assertEqual(codigo, 1)
        self.assertTrue(any("nao achei a janela da SNAC0236" in a for a in avisos), avisos)

    def test_f9_pausa_entre_as_notas(self):
        """F9 (pausar) durante a 1a nota: ela termina, o robo pausa com o cursor ja na Chave da 2a e, no Continuar,
        segue com a 2a nota. A pausa atende o pedido (o evento volta a ficar limpo)."""
        srp = SRP0236()
        srp.com_aviso_frete = True  # caminho com "Integrado com Sucesso": sem F9, segue direto para a 2a nota
        notas = [nota(CHAVE_A, [item("900135")]), nota(CHAVE_B, [item("900135")])]
        notas[1]["itens"][0]["linha"] = 3
        pausar = threading.Event()
        pausar.set()
        with ambiente(srp):
            codigo, avisos, estados = rodar(srp, notas, pausar=pausar)
        self.assertEqual(codigo, 0, avisos)
        self.assertEqual([n["chave"] for n in srp.integradas], [CHAVE_A, CHAVE_B])
        f9 = [i for i, a in enumerate(avisos) if "F9: PAUSADO entre as notas" in a]
        self.assertEqual(len(f9), 1, avisos)
        self.assertIn((3, "pausado"), estados)
        self.assertLess(estados.index((2, "ok")), estados.index((3, "pausado")))
        self.assertFalse(pausar.is_set())

    def test_enter_a_mais_ate_o_campo_certo(self):
        srp = SRP0236(extras_filial=2)  # o SRP pede 2 Enter a mais antes da Data
        with ambiente(srp):
            codigo, avisos, _ = rodar(srp, [nota(CHAVE_A, [item("900135")])])
        self.assertEqual(codigo, 0, avisos)
        self.assertEqual(srp.integradas[0]["data"], "01/11/2026")
        self.assertEqual(srp.integradas[0]["valor_total"], "47407.28")

    def test_nao_chega_no_campo_pausa_sem_digitar(self):
        srp = SRP0236(extras_filial=6)  # alem do limite (previstos + 4)
        with ambiente(srp):
            codigo, avisos, _ = rodar(srp, [nota(CHAVE_A, [item("900135")])], com_continuar=False)
        self.assertEqual(codigo, 1)
        self.assertTrue(any("nao cheguei no campo Data Emissao com 6 Enter" in a for a in avisos), avisos)
        self.assertNotIn("data", srp.atual)

    def test_passa_por_campo_sem_cor(self):
        srp = SRP0236(sem_cor={10, 11})  # dois campos sem ciano entre a Data e o Valor Total (lista Lemg...)
        with ambiente(srp):
            codigo, avisos, _ = rodar(srp, [nota(CHAVE_A, [item("900135")])])
        self.assertEqual(codigo, 0, avisos)
        self.assertEqual(srp.integradas[0]["valor_total"], "47407.28")

    def test_campo_sem_cor_ja_visto_espera_pouco(self):
        srp = SRP0236(sem_cor={10, 11})
        esperas, original = [], snac0236.aguardar

        def aguardar(*a, **k):
            esperas.append(k.get("sem_cor", snac0236.SEM_COR))
            return original(*a, **k)
        notas = [nota(CHAVE_A, [item("900135")]), nota(CHAVE_B, [item("900266")])]
        notas[1]["itens"][0]["linha"] = 3
        with ambiente(srp), mock.patch.object(snac0236, "aguardar", aguardar):
            codigo, avisos, _ = rodar(srp, notas)
        self.assertEqual(codigo, 0, avisos)
        self.assertEqual(len(srp.integradas), 2)
        self.assertEqual(esperas.count(snac0236.SEM_COR_CONHECIDO), 2)  # so na 2a nota, nos 2 campos sem cor

    def test_campo_sem_cor_lembrado_na_execucao_seguinte(self):
        """24/11/2026: com 1 nota por execucao os campos sem cor custavam 1,2 s cada; o 2o Enter ja espera pouco."""
        esperas, original = [], snac0236.aguardar

        def aguardar(*a, **k):
            esperas.append(k.get("sem_cor", snac0236.SEM_COR))
            return original(*a, **k)
        srp = SRP0236(sem_cor={10, 11})
        with ambiente(srp) as pasta, mock.patch.object(snac0236, "aguardar", aguardar):
            codigo, avisos, _ = rodar(srp, [nota(CHAVE_A, [item("900135")])])
            self.assertEqual(codigo, 0, avisos)
            self.assertEqual(esperas.count(snac0236.SEM_COR_CONHECIDO), 0)
            self.assertEqual(len(json.loads((pasta / "posicoes_0236.json").read_text())["sem_cor"]), 2)
            salvo = (pasta / "posicoes_0236.json").read_text()
        srp2 = SRP0236(sem_cor={10, 11})  # outra execucao com o mesmo posicoes_0236.json
        with ambiente(srp2) as pasta2, mock.patch.object(snac0236, "aguardar", aguardar):
            (pasta2 / "posicoes_0236.json").write_text(salvo)
            codigo, avisos, _ = rodar(srp2, [nota(CHAVE_B, [item("900266")])])
        self.assertEqual(codigo, 0, avisos)
        self.assertEqual(esperas.count(snac0236.SEM_COR_CONHECIDO), 2)  # os 2 campos sem cor da 1a execucao

    def test_srp_lento_no_enter_espera_mais_antes_de_pausar(self):
        srp = SRP0236()
        srp.lento = {"icms": 0.45}  # mais que o render (0,3 s nos testes), menos que 2 vezes
        with ambiente(srp) as pasta:
            codigo, avisos, estados = rodar(srp, [nota(CHAVE_A, [item("900135")])])
            log = core.sem_acentos(next(pasta.glob("*snac0236.log")).read_text(encoding="utf-8"))
        self.assertEqual(codigo, 0, avisos)
        self.assertNotIn((2, "pausado"), estados[:-2])
        self.assertIn("Enter 1 depois do Valor do ICMS: o SRP demorou", log)
        self.assertEqual(srp.integradas[0]["icms0"], "1.89")

    def test_cursor_parado_le_a_janela_e_guarda_print(self):
        srp = SRP0236()
        srp.janela_no_enter = {"icms": [(p, 300 + 70 * i, 450, 65, 12) for i, p in enumerate(["Valor", "do", "ICMS", "invalido"])]}

        def usuario(srp):  # termina a nota a mao e volta o cursor para a Chave
            srp.janela_extra, srp.atual, srp.indice = None, {}, 0

        notas = [nota(CHAVE_A, [item("900135")]), nota(CHAVE_B, [item("900266")])]
        notas[1]["itens"][0]["linha"] = 3
        with ambiente(srp) as pasta:
            codigo, avisos, _ = rodar(srp, notas, ao_pausar=usuario)
            prints = list((pasta / "telas").glob("*-icms.png"))
        self.assertEqual(codigo, 0, avisos)
        self.assertTrue(any("nao saiu do lugar no Enter 1 depois do Valor do ICMS (janela do SRP na tela: 'valor do icms "
                            "invalido')" in a for a in avisos), avisos)
        self.assertEqual(len(prints), 1)
        self.assertEqual([n["chave"] for n in srp.integradas], [CHAVE_B])

    def test_cliques_no_item_e_no_ident_terceiros(self):
        srp = SRP0236()
        with ambiente(srp) as pasta:
            codigo, avisos, _ = rodar(srp, [nota(CHAVE_A, [item("900135")]), nota(CHAVE_B, [item("900266")])])
            log = core.sem_acentos(next(pasta.glob("*snac0236.log")).read_text(encoding="utf-8"))
        self.assertEqual(codigo, 0, avisos)
        # do Frete ao Item so Enter (o clique pulava a janela da NF de referencia, 05/11/2026)
        self.assertEqual((srp.cliques_item, srp.cliques_ident), (0, 2))
        # o Ident ja vinha com 1 e o clique nao seleciona: sem apagar antes ficaria "10" (sem imposto)
        self.assertIn("Item: cheguei com", log)
        self.assertIn("cliquei no Ident Tributo do ICMS TERCEIROS", log)
        self.assertEqual([n["t114ident0"] for n in srp.integradas], ["0", "0"])
        self.assertNotIn("t199ident0", srp.integradas[0])

    def test_janela_negocio_invalido(self):
        texto = snac0236.normalizar("Atenção snac9017(3):ERRO ACNC9003 : EMP-30 CCU-4940 NEGOCIO INVALIDO P/FILIAL/CCU OK")
        self.assertEqual(snac0236.janelas_no_texto(texto), ["negocio"])

    def test_negocio_invalido_marca_erro_pinta_e_segue(self):
        srp = SRP0236()
        srp.com_negocio = 1
        pintar = []
        with ambiente(srp) as pasta:
            avisos, estados = [], []
            retomar = threading.Event()

            def estado(linha, nome):
                estados.append((linha, nome))
                if nome == "pausado":  # a 2a nota nao tem a janela de sucesso: o usuario confere e continua
                    threading.Timer(0.05, retomar.set).start()
            with mock.patch.object(snac0236.time, "sleep", lambda s: None if s >= 0.1 else threading.Event().wait(s)):
                snac0236.executar([nota(CHAVE_A, [item("900135")]), nota(CHAVE_B, [item("900266")])], "Desktop Viewer", 0, 0.3, 0,
                                  threading.Event(), avisos.append, estado, retomar,
                                  negocio=pintar.append)
            log = core.sem_acentos(next(pasta.glob("*snac0236.log")).read_text(encoding="utf-8"))
        self.assertEqual((srp.negocio_ok, pintar), (1, [[2]]), log)
        self.assertIn((2, "erro"), estados)
        self.assertNotIn("OK Nota ...000" + CHAVE_A[-3:] + " (linha 2)", log)
        self.assertEqual([i["item0"] for i in srp.integradas], ["900135", "900266"], log)

    def test_planilha_com_a_cor_do_erro_e_pulada(self):
        from openpyxl.styles import PatternFill
        caminho = Planilha.gravar(self, [[CHAVE_A, "30 46", "01/11/2026", 10, "CIF", 900135,
                                          5101, 1, 1, 0, 0, 0]])
        from openpyxl import load_workbook
        wb = load_workbook(caminho)
        for celula in wb.active[2]:
            celula.fill = PatternFill("solid", fgColor=core.COR_NEGOCIO)
        wb.save(caminho)
        registros, _notas, erros = snac0236.carregar(caminho)
        self.assertEqual((erros, registros[0]["negocio"], registros[0]["verde"]), ([], True, False))

    def test_nf_referencia_entre_o_frete_e_o_item(self):
        srp = SRP0236()
        srp.ref_no_caminho = 4  # abre no 4o Enter depois do Frete
        with ambiente(srp) as pasta:
            codigo, avisos, _ = rodar(srp, [nota(CHAVE_A, [item("900135")])])
            log = core.sem_acentos(next(pasta.glob("*snac0236.log")).read_text(encoding="utf-8"))
        self.assertEqual(codigo, 0, avisos)
        self.assertEqual((srp.ok_referencia, srp.enters_referencia), (1, 0))  # OK clicado, nenhum Enter na grade dela
        self.assertIn("NF de referencia: cliquei em OK", log)
        self.assertEqual(srp.integradas[0]["item0"], "900135")

    def test_tela_muda_sem_janela_depois_do_integrar_continua_esperando(self):
        """24/11/2026 15:14: a tela mudou 1,3 s depois do clique sem janela; o robo voltou aos 7 Enter e nao viu o
        sucesso. A tela mudar so faz ler a tela inteira; a espera continua ate a janela."""
        srp = SRP0236()
        srp.avisos_no_1o, srp.atraso_janela, srp.muda_sem_janela = True, 40, True
        with ambiente(srp) as pasta, mock.patch.object(snac0236, "ESPERA_JANELA_INTEGRAR", 5):
            codigo, avisos, _ = rodar(srp, [nota(CHAVE_A, [item("900135")])])
            log = core.sem_acentos(next(pasta.glob("*snac0236.log")).read_text(encoding="utf-8"))
        self.assertEqual(codigo, 0, avisos)
        self.assertIn("a tela mudou", log)
        self.assertEqual((srp.enters_escondida, srp.reintegrou, srp.sucessos), (0, 0, 1))

    def test_ok_da_nf_referencia_na_posicao_guardada(self):
        srp = SRP0236()
        srp.ref_no_caminho = 4
        notas = [nota(CHAVE_A, [item("900135")]), nota(CHAVE_B, [item("900266")])]
        notas[1]["itens"][0]["linha"] = 3
        with ambiente(srp) as pasta:
            codigo, avisos, _ = rodar(srp, notas)
            log = core.sem_acentos(next(pasta.glob("*snac0236.log")).read_text(encoding="utf-8"))
            salvo = json.loads((pasta / "posicoes_0236.json").read_text())
        self.assertEqual((codigo, len(srp.integradas)), (0, 2), avisos)
        self.assertEqual((srp.ok_referencia, srp.enters_referencia), (2, 0))
        self.assertEqual(log.count("NF de referencia: cliquei em OK (posicao guardada)"), 1)  # a 2a nota, sem o OCR
        self.assertEqual(len(salvo["ok_referencia"]), 1)

    def test_ok_da_nf_referencia_guardado_errado_le_o_botao(self):
        """Posicao guardada que nao fecha a janela (o SRP mudou o botao de lugar): le o botao pelo OCR e corrige."""
        srp = SRP0236()
        srp.ref_no_caminho = 4
        with ambiente(srp) as pasta:
            codigo, avisos, _ = rodar(srp, [nota(CHAVE_A, [item("900135")])])
            salvo = json.loads((pasta / "posicoes_0236.json").read_text())
        self.assertEqual(codigo, 0, avisos)
        certo = salvo["ok_referencia"][0][4:8]
        salvo["ok_referencia"][0][4:8] = [0, 0, 2, 2]  # fora do OK
        srp2 = SRP0236()
        srp2.ref_no_caminho = 4
        with ambiente(srp2) as pasta2:
            (pasta2 / "posicoes_0236.json").write_text(json.dumps(salvo))
            codigo, avisos, _ = rodar(srp2, [nota(CHAVE_B, [item("900266")])])
            log = core.sem_acentos(next(pasta2.glob("*snac0236.log")).read_text(encoding="utf-8"))
            corrigido = json.loads((pasta2 / "posicoes_0236.json").read_text())
        self.assertEqual((codigo, len(srp2.integradas), srp2.ok_referencia), (0, 1, 1), avisos)
        self.assertIn("o clique na posicao guardada nao fechou a janela; leio o botao", log)
        self.assertEqual(corrigido["ok_referencia"][0][4:8], certo)

    def test_nf_referencia_no_caminho_sem_o_ok_lido(self):
        srp = SRP0236()
        srp.ref_no_caminho, srp.sem_ok_ref = 4, True
        with ambiente(srp):
            codigo, avisos, _ = rodar(srp, [nota(CHAVE_A, [item("900135")])])
        self.assertEqual(codigo, 0, avisos)
        self.assertEqual((srp.ok_referencia, srp.enters_referencia), (0, 7))
        self.assertEqual(srp.integradas[0]["item0"], "900135")

    def test_sem_janela_depois_do_1o_integrar_nao_le_a_tela_inteira_a_cada_enter(self):
        srp = SRP0236()
        srp.com_aviso_frete = True  # janelas so depois do 2o Integrar: 7 Enter sem janela antes
        with ambiente(srp) as pasta:
            codigo, avisos, _ = rodar(srp, [nota(CHAVE_A, [item("900135")])])
            log = core.sem_acentos(next(pasta.glob("*snac0236.log")).read_text(encoding="utf-8"))
        self.assertEqual(codigo, 0, avisos)
        self.assertEqual(srp.reintegrou, 1)
        # logo depois do 1o clique nao le a tela inteira: espera a janela (que le a tela inteira so no fim do prazo)
        self.assertEqual(log.count("tela inteira, janelas=[]"), 0)
        self.assertIn("nenhuma janela em", log)
        self.assertGreaterEqual(log.count("nao li (nenhuma barra de janela)"), 7)

    def test_cliques_que_nao_andam_seguem_com_enter(self):
        sem, com = SRP0236(), SRP0236()
        com.ignora_cliques = True
        for srp in (sem, com):
            with ambiente(srp):
                codigo, avisos, _ = rodar(srp, [nota(CHAVE_A, [item("900135")])])
            self.assertEqual(codigo, 0, avisos)
        self.assertEqual((com.cliques_item, com.cliques_ident), (0, 1))
        self.assertEqual(com.integradas[0]["t114ident0"], "0")
        self.assertGreater(com.enters, sem.enters)  # Enter pelas linhas de tributo que o clique pularia

    def test_janelas_pos_integrar_lidas_no_recorte(self):
        srp = SRP0236()
        srp.com_aviso_frete = True
        with ambiente(srp) as pasta:
            codigo, avisos, _ = rodar(srp, [nota(CHAVE_A, [item("900135")])])
            log = core.sem_acentos(next(pasta.glob("*snac0236.log")).read_text(encoding="utf-8"))
        self.assertEqual(codigo, 0, avisos)
        self.assertEqual((srp.fechou_aviso, srp.confirmou, srp.sucessos), (1, 1, 1))
        # frete, resumo, ltcc (texto + botao binarizado) e sucesso no recorte, nao na tela inteira
        self.assertGreaterEqual(srp.recortes, 5)
        self.assertIn(f"recorte {AREA}, janelas=['ltcc']", log)

    def test_janelas_pos_integrar_sem_barra_azul(self):
        # barra de titulo nao achada (outra cor): le a tela inteira antes de dar Enter e na ultima espera
        srp = SRP0236()
        srp.com_aviso_frete, srp.sem_barra = True, True
        with ambiente(srp) as pasta:
            codigo, avisos, _ = rodar(srp, [nota(CHAVE_A, [item("900135")])])
            log = core.sem_acentos(next(pasta.glob("*snac0236.log")).read_text(encoding="utf-8"))
        self.assertEqual(codigo, 0, avisos)
        self.assertEqual((srp.fechou_aviso, srp.confirmou, srp.sucessos, srp.enter_no_ltcc), (1, 1, 1, 0))
        self.assertEqual(srp.recortes, 0)
        self.assertIn("sem barra de titulo azul: daqui em diante leio sempre a tela inteira", log)

    def test_janelas_pos_integrar_recorte_sem_texto(self):
        # barra achada, mas o recorte nao reconhece a janela: le a tela inteira (nunca Enter as cegas com janela aberta)
        srp = SRP0236()
        srp.com_aviso_frete, srp.recorte_vazio = True, True
        with ambiente(srp):
            codigo, avisos, _ = rodar(srp, [nota(CHAVE_A, [item("900135")])])
        self.assertEqual(codigo, 0, avisos)
        self.assertEqual((srp.fechou_aviso, srp.confirmou, srp.sucessos, srp.enter_no_ltcc), (1, 1, 1, 0))

    def test_despesa_acessoria_ate_5_centavos_clica_em_ajustar(self):
        srp = SRP0236()
        srp.com_acessoria = ("1234.50", "1234.51", ".01")
        with ambiente(srp) as pasta:
            codigo, avisos, _ = rodar(srp, [nota(CHAVE_A, [item("900135")])])
            log = core.sem_acentos(next(pasta.glob("*snac0236.log")).read_text(encoding="utf-8"))
        self.assertEqual(codigo, 0, avisos)
        self.assertEqual((srp.ajustou, srp.cancelou, srp.reintegrou), (1, 0, 0))
        self.assertEqual((srp.fechou_aviso, srp.confirmou, srp.sucessos), (1, 1, 1))  # segue o resto da integracao
        self.assertIn("despesa acessoria de 0.01 (ate 0,05): cliquei em Ajustar", log)
        self.assertFalse([a for a in avisos if "PAUSADO" in a], avisos)

    def test_despesa_acessoria_acima_de_5_centavos_pausa(self):
        for valores in (("1234.50", "1234.57", ".07"), ("1234.50", "1234.51", "01")):  # acima; ponto perdido no OCR
            srp = SRP0236()
            srp.com_acessoria = valores
            fechar = lambda s: setattr(s, "acessoria", None)  # noqa: E731  (o usuario resolve no SRP)
            with ambiente(srp):
                codigo, avisos, _ = rodar(srp, [nota(CHAVE_A, [item("900135")]), nota(CHAVE_B, [item("900266")])],
                                          ao_pausar=fechar)
            self.assertEqual(codigo, 0, avisos)
            self.assertEqual((srp.ajustou, srp.cancelou, srp.sucessos), (0, 0, 0), valores)  # nem clique nem Enter
            self.assertTrue(any("Valor Calculado para Documento" in a and "Ajustar ou Cancelar" in a for a in avisos), avisos)
            self.assertTrue(any("PAUSADO" in a for a in avisos), avisos)  # na 1a nota espera o usuario
            self.assertEqual(len(srp.integradas), 2)

    def test_documento_ja_existe_apaga_chave_e_poe_ponto_na_serie(self):
        srp = SRP0236()
        srp.existe = {CHAVE_A}
        marcadas = []
        notas = [nota(CHAVE_A, [item("900135")]), nota(CHAVE_B, [item("900266")])]
        notas[1]["itens"][0]["linha"] = 3
        with ambiente(srp) as pasta:
            codigo, avisos, _estados = rodar(srp, notas, serie_ponto=marcadas.append)
            logs = snac0236.notas_nos_logs(pasta)
        self.assertEqual(codigo, 0, avisos)
        self.assertEqual(marcadas, [[2]])  # so a nota da janela
        self.assertTrue(logs[CHAVE_A[-6:]]["serie_ponto"])
        self.assertFalse(logs[CHAVE_B[-6:]]["serie_ponto"])
        self.assertEqual(srp.ok_existe, 1)
        self.assertFalse(any("Termine esta nota a mao" in x for x in avisos), avisos)
        a, b = srp.integradas
        self.assertEqual((a["chave"], a["serie"], a["item0"]), ("", "1.", "900135"))  # Chave apagada, Serie "1."
        self.assertEqual((b["chave"], "serie" in b), (CHAVE_B, False))  # so na nota da janela
        self.assertTrue(any("ja existe" in x and "'.' no fim da Serie" in x for x in avisos), avisos)

    def test_ja_existe_em_nota_interrompida_pausa_sem_por_ponto(self):
        """Parar depois do clique em Integrar: ao retomar, "ja existe" pode ser a propria nota (o '.' duplicaria)."""
        srp = SRP0236()
        srp.existe = {CHAVE_A}

        def usuario(srp):  # ve que ja esta integrada e limpa a tela
            srp.ja_existe, srp.atual, srp.indice = False, {}, 0
        notas = [nota(CHAVE_A, [item("900135")]), nota(CHAVE_B, [item("900266")])]
        notas[1]["itens"][0]["linha"] = 3
        with ambiente(srp) as pasta:
            (pasta / "20261109-100000-snac0236.log").write_text(
                f"10:00:00 +  0.1s   nota ...{CHAVE_A[-6:]}: clique 1 em Integrar em (500, 300)\n", encoding="utf-8")
            with mock.patch.object(core, "limpar_logs", lambda: None):
                codigo, avisos, estados = rodar(srp, notas, ao_pausar=usuario)
        self.assertEqual(codigo, 0, avisos)
        self.assertEqual(srp.ok_existe, 0)  # nem Enter no aviso
        self.assertIn((2, "pausado"), estados)
        self.assertTrue(any("nao pus '.' na Serie" in a and "PAUSADO" in a for a in avisos), avisos)
        self.assertEqual([n["chave"] for n in srp.integradas], [CHAVE_B])

    def test_sem_sucesso_so_fica_ok_depois_do_continuar(self):
        srp = SRP0236()  # nenhuma janela de sucesso
        with ambiente(srp):
            codigo, avisos, estados = rodar(srp, [nota(CHAVE_A, [item("900135")])])
        self.assertEqual(codigo, 0, avisos)
        self.assertEqual(estados, [(2, "executando"), (2, "executando"), (2, "pausado"), (2, "ok")])
        srp = SRP0236()
        with ambiente(srp):
            codigo, avisos, estados = rodar(srp, [nota(CHAVE_A, [item("900135")])], com_continuar=False)
        self.assertEqual((codigo, estados[-1]), (1, (2, "erro")), avisos)

    def test_outra_janela_na_frente_pausa_sem_digitar(self):
        srp, frente = SRP0236(), {"handle": 1}

        def teclas(texto, pause=0):
            self.assertEqual(frente["handle"], 1, "digitou fora do SRP")
            srp.teclas(texto, pause)
            if texto == "900135":
                frente["handle"] = 2

        def usuario(srp):
            srp.atual, srp.indice, frente["handle"] = {}, 0, 1
        notas = [nota(CHAVE_A, [item("900135")]), nota(CHAVE_B, [item("900266")])]
        with ambiente(srp), mock.patch.object(core, "send_keys", teclas), \
                mock.patch.object(core, "handle_ativo", lambda: frente["handle"]), \
                mock.patch.object(core, "mesma_janela", lambda alvo, atual: alvo == atual):
            codigo, avisos, _ = rodar(srp, notas, ao_pausar=usuario)
        self.assertEqual(codigo, 0, avisos)
        self.assertTrue(any("o foco saiu do SRP" in a and "PAUSADO" in a for a in avisos), avisos)
        self.assertEqual([n["chave"] for n in srp.integradas], [CHAVE_B])

    def test_janela_sem_titulo_nao_passa(self):
        srp = SRP0236()
        with ambiente(srp), mock.patch.object(core, "titulo_janela_ativa", lambda: ""):
            codigo, avisos, _ = rodar(srp, [nota(CHAVE_A, [item("900135")])])
        self.assertEqual((codigo, srp.atual), (1, {}), avisos)
        self.assertIn("Nada foi digitado", avisos[-1])

    def test_valor_lido_diferente_pausa_antes_do_integrar(self):
        for lidas, integradas in (([20.0] * 3, 0), ([20.0, None, 20.0], 1), ([None] * 3, 1)):  # certeza; duvida; sem leitura
            srp = SRP0236()

            def ler(recorte, t, esperada, lidas=lidas):
                return (False, lidas) if esperada == 12.0 else (True, [esperada])
            with ambiente(srp) as pasta, mock.patch.object(core, "conferir_recorte", ler):
                codigo, avisos, _ = rodar(srp, [nota(CHAVE_A, [item("900135", qtd="12", icms_t="1500.5", aliq="12")])])
                log = core.sem_acentos(next(pasta.glob("*snac0236.log")).read_text(encoding="utf-8"))
            self.assertEqual((codigo, len(srp.integradas)), (0, integradas), avisos)
            self.assertEqual(any("li 20 na tela em Qtd Fiscal e a planilha tem 12" in a for a in avisos), not integradas, avisos)
            self.assertIn("Valor Total Documento lido=[47407.28]", log)
            if integradas:
                self.assertIn("Base Calculo (ICMS TERCEIROS) lido=[1500.5]", log)

    def test_leitura_diferente_so_com_certeza(self):
        ler = snac0236.leitura_diferente
        self.assertEqual(ler([250.0] * 3, 0.0), 250.0)  # o SRP ficou com o valor antigo
        self.assertEqual(ler([47407.38] * 3, 47407.28), 47407.38)
        for lidas, esperada, em_foco in (
                ([None] * 3, 5.0, False), ([5.5, 5.0, 5.5], 7.0, False),  # nao leu; leituras diferentes
                ([15005.0] * 3, 1500.5, False), ([1801.0] * 3, 180.0, False), ([1180.0] * 3, 180.0, False),  # ponto; borda
                ([7.0] * 3, 2.0, False), ([-20.0] * 3, 12.0, False), ([18.0] * 3, 185.5, True)):  # 1 digito; sinal; pela metade
            self.assertIsNone(ler(lidas, esperada, em_foco), (lidas, esperada))

    def test_icms_e_lido_em_foco(self):
        """O ICMS so e recortado depois que o campo muda na tela, com o fundo ciano virando branco."""
        srp, recortes = SRP0236(), []

        def captura(_janela=None):
            digitou = "icms0" in srp.atual
            return Image.new("RGB", (1600, 900), (0, 255, 255) if digitou else (srp.indice % 200,) * 3)

        def ler(recorte, t, esperada):
            recortes.append((esperada, recorte.getpixel((5, 5))))
            return True, [esperada]
        with ambiente(srp), mock.patch.object(core, "capturar", captura), mock.patch.object(core, "conferir_recorte", ler):
            rodar(srp, [nota(CHAVE_A, [item("900135", icms="180.55")])])
        self.assertIn((180.55, (255, 255, 255)), recortes)

    def test_documento_ja_existe_mesmo_com_ponto_pausa(self):
        srp = SRP0236()
        srp.existe, srp.existe_com_ponto = {CHAVE_A}, True

        def usuario(srp):  # resolve no SRP e volta o cursor para a Chave
            srp.ja_existe, srp.atual, srp.indice = False, {}, 0

        with ambiente(srp):
            codigo, avisos, estados = rodar(srp, [nota(CHAVE_A, [item("900135")]), nota(CHAVE_B, [item("900266")])],
                                            ao_pausar=usuario)
        self.assertEqual(codigo, 0, avisos)
        self.assertTrue(any("ja existe mesmo com '.' na Serie" in x and "PAUSADO" in x for x in avisos), avisos)
        self.assertIn((2, "pausado"), estados)
        self.assertEqual([n["chave"] for n in srp.integradas], [CHAVE_B])

    def test_texto_documento_ja_existe(self):
        ler = lambda t: snac0236.documento_ja_existe(snac0236.normalizar(t))  # noqa: E731
        self.assertTrue(ler("Atenção Documento Recebimento 184598 já existe, foi integrado no sistema em 15/10/2010 OK"))
        self.assertTrue(ler("Documento Recebimento 184598 ja existe,"))
        self.assertFalse(ler("Documento Integrado com Sucesso."))

    def test_valores_da_despesa_acessoria(self):
        ler = lambda t: snac0236.valores_acessoria(snac0236.normalizar(t))  # noqa: E731
        self.assertEqual(ler("---- Valor Calculado para Documento ---- Total Geral.......: 236367.42 "
                             "Total Documento: 236367.43 Total Acessoria..: .01 Botão <Ajustar> para integrar"),
                         (236367.42, 236367.43, 0.01))
        self.assertEqual(ler("Total Geral: 100,00 Total Documento: 99,96 Total Acessoria: -,04"), (100.0, 99.96, -0.04))
        # pontilhado lido como "2" (OCR 2x do print real, 06/11/2026; numeros trocados por ficticios)
        self.assertEqual(ler("valor calculado para documento --- total geral 2 1234.50 total documento: 1234.51 "
                             "total acessoria..: .01 bot&o <ajustar> para integrar"), (1234.5, 1234.51, 0.01))
        self.assertIsNone(ler("Total Geral: 236367.42 Total Documento: 236367.43 Total Acessoria: 01"))  # nao confere
        self.assertIsNone(ler("Total Geral: 236367.42 Total Acessoria: .01"))  # faltou o Documento
        self.assertTrue(snac0236.ajuste_acessoria(snac0236.normalizar("---- Valor Calculado para Documento ----")))
        lista = snac0236.frases(acessoria("1", "2", "1"))
        self.assertEqual(snac0236.botao_ajustar(lista), BOTAO_AJUSTAR)

    def test_aviso_frete_cif_depois_do_integrar(self):
        srp = SRP0236()
        srp.com_aviso_frete = True
        with ambiente(srp):
            codigo, avisos, _ = rodar(srp, [nota(CHAVE_A, [item("900135")]), nota(CHAVE_B, [item("900266")])])
        self.assertEqual(codigo, 0, avisos)
        self.assertEqual((srp.reintegrou, srp.fechou_aviso, srp.aviso_frete), (2, 2, False))
        self.assertEqual((srp.confirmou, srp.resumo), (2, False))
        self.assertEqual((srp.sucessos, srp.ltcc, srp.sucesso), (2, False, False))  # clicou Frete LTCC e deu OK
        self.assertTrue(any("Integrado com Sucesso" in a for a in avisos))
        # integrada com sucesso: clica na Chave e segue sem pausar; so a ultima nota termina com Concluido
        self.assertEqual(srp.cliques_chave, 2)  # depois de cada nota integrada, tambem a ultima
        self.assertFalse([a for a in avisos if "PAUSADO" in a], avisos)
        self.assertEqual([n["chave"] for n in srp.integradas], [CHAVE_A, CHAVE_B])

    def test_janelas_logo_depois_do_1o_integrar(self):
        srp = SRP0236()
        srp.avisos_no_1o = True  # aviso, Resumo, Frete LTCC e Sucesso aparecem durante os 7 Enter
        with ambiente(srp):
            codigo, avisos, _ = rodar(srp, [nota(CHAVE_A, [item("900135")]), nota(CHAVE_B, [item("900266")])])
        self.assertEqual(codigo, 0, avisos)
        self.assertEqual((srp.fechou_aviso, srp.confirmou, srp.sucessos, srp.reintegrou, srp.enter_no_ltcc), (2, 2, 2, 0, 0))
        self.assertEqual(srp.cliques_chave, 2)  # depois de cada nota integrada, tambem a ultima
        self.assertFalse([a for a in avisos if "PAUSADO" in a], avisos)

    def test_janela_que_demora_depois_do_1o_integrar(self):
        """Usuario, 24/11/2026: a janela do Integrar nao dava tempo de aparecer e o robo ja dava Enter (notas da 542)."""
        srp = SRP0236()
        srp.avisos_no_1o, srp.atraso_janela = True, 40  # janelas so na 40a consulta da barra depois do clique
        with ambiente(srp), mock.patch.object(snac0236, "ESPERA_JANELA_INTEGRAR", 5):
            codigo, avisos, _ = rodar(srp, [nota(CHAVE_A, [item("900135")])])
        self.assertEqual(codigo, 0, avisos)
        self.assertEqual((srp.enters_escondida, srp.reintegrou, srp.sucessos), (0, 0, 1))  # nenhum Enter antes da janela

    def test_sem_janela_depois_do_1o_integrar_espera_e_segue_com_os_enter(self):
        srp = SRP0236()  # nenhuma janela depois do 1o Integrar: espera o prazo, 7 Enter e Integrar de novo
        lidos = mock.patch.object(snac0236.Execucao0236, "localizar_integrar", autospec=True,
                                  side_effect=snac0236.Execucao0236.localizar_integrar)
        with ambiente(srp) as pasta, lidos as localizar:
            codigo, avisos, _ = rodar(srp, [nota(CHAVE_A, [item("900135")])])
            log = core.sem_acentos(next(pasta.glob("*snac0236.log")).read_text(encoding="utf-8"))
        self.assertEqual((codigo, srp.reintegrou), (0, 1), avisos)
        self.assertEqual(localizar.call_count, 1)  # so o 2o Integrar le o botao; o 1o usa o lido no inicio
        self.assertIn("nenhuma janela em", log)

    def test_rateio_sem_imposto(self):
        srp = SRP0236(extras_rateio=3)  # mais Enter ate o Rateio que os 7 contados
        with ambiente(srp):
            codigo, avisos, _ = rodar(srp, [nota(CHAVE_A, [item("900135")])])
        self.assertEqual(codigo, 0, avisos)
        nota_srp = srp.integradas[0]
        self.assertEqual({n: v for n, v in nota_srp.items() if n.startswith("t")},
                         {"t114ident0": "0", "t114base0": "0", "t114aliquota0": "0"})
        self.assertFalse([n for n in nota_srp if n.startswith(("t199", "t198"))])  # COFINS e PIS: nao mexe

    def test_rateio_com_imposto(self):
        srp = SRP0236()
        with ambiente(srp):
            codigo, avisos, _ = rodar(srp, [nota(CHAVE_A, [item("900135", icms_t="1500.5", aliq="12")])])
        self.assertEqual(codigo, 0, avisos)
        self.assertEqual({n: v for n, v in srp.integradas[0].items() if n.startswith("t")},
                         {"t114ident0": "1", "t114base0": "1500.5", "t114aliquota0": "12"})

    def test_rateio_reaproveita_posicoes(self):
        srp = SRP0236()
        notas = [nota(CHAVE_A, [item("900135")]), nota(CHAVE_B, [item("900266")])]
        notas[1]["itens"][0]["linha"] = 3
        with ambiente(srp) as pasta:
            codigo, avisos, _ = rodar(srp, notas)
            log = core.sem_acentos(next(pasta.glob("*snac0236.log")).read_text(encoding="utf-8"))
        self.assertEqual(codigo, 0, avisos)
        self.assertEqual(log.count("Rateio lido no Enter"), 1)  # tela inteira so na 1a nota
        self.assertIn("Rateio: posicoes da nota anterior", log)
        self.assertEqual([n["t114ident0"] for n in srp.integradas], ["0", "0"])

    def test_rateio_posicoes_da_execucao_anterior(self):
        srp = SRP0236()
        with ambiente(srp) as pasta:
            rodar(srp, [nota(CHAVE_A, [item("900135")])])
            for log in pasta.glob("*snac0236.log"):
                log.unlink()
            codigo, avisos, _ = rodar(srp, [nota(CHAVE_B, [item("900266")])])  # outra execucao (outro planilha)
            log = core.sem_acentos(next(pasta.glob("*snac0236.log")).read_text(encoding="utf-8"))
        self.assertEqual(codigo, 0, avisos)
        self.assertNotIn("Rateio lido no Enter", log)  # a 1a nota ja usou as posicoes salvas
        self.assertIn("posicoes do Rateio da execucao anterior", log)

    def test_rateio_dois_itens(self):
        srp = SRP0236()
        with ambiente(srp):
            codigo, avisos, _ = rodar(srp, [nota(CHAVE_A, [item("900135"), item("900266", icms_t="30", aliq="18")])])
        self.assertEqual(codigo, 0, avisos)
        nota_srp = srp.integradas[0]
        self.assertEqual((nota_srp["t114ident0"], nota_srp["t114ident1"], nota_srp["t114base1"], nota_srp["t114aliquota1"]),
                         ("0", "1", "30", "18"))
        # Tributos OK deixa o foco no Item da mesma linha: seta para baixo uma vez, e o 2o item na linha de baixo
        self.assertEqual(srp.setas, 1)
        self.assertEqual((nota_srp["item0"], nota_srp["item1"]), ("900135", "900266"))

    def test_tributos_ok_ja_desce(self):
        srp = SRP0236()
        srp.ok_desce = True  # sem seta: o foco ja esta no Item da linha de baixo
        with ambiente(srp):
            codigo, avisos, _ = rodar(srp, [nota(CHAVE_A, [item("900135"), item("900266")])])
        self.assertEqual(codigo, 0, avisos)
        self.assertEqual(srp.setas, 0)
        self.assertEqual((srp.integradas[0]["item0"], srp.integradas[0]["item1"]), ("900135", "900266"))

    def test_seta_que_nao_desce_pausa(self):
        srp = SRP0236()
        srp.ignora_seta = True  # nunca digita o 2o item por cima do 1o
        with ambiente(srp):
            codigo, avisos, _ = rodar(srp, [nota(CHAVE_A, [item("900135"), item("900266")])], com_continuar=False)
        self.assertEqual(codigo, 1)
        self.assertTrue(any("seta para baixo" in a for a in avisos), avisos)
        self.assertEqual(srp.atual.get("item0"), "900135")
        self.assertNotIn("item1", srp.atual)

    def test_nf_referencia_clica_ok(self):
        srp = SRP0236()
        srp.com_referencia, srp.com_aviso_frete = True, True
        with ambiente(srp):
            codigo, avisos, _ = rodar(srp, [nota(CHAVE_A, [item("900135")])])
        self.assertEqual(codigo, 0, avisos)
        self.assertEqual((srp.ok_referencia, srp.enters_referencia), (1, 0))  # OK clicado, nenhum Enter na grade dela
        self.assertEqual((srp.reintegrou, srp.fechou_aviso, srp.confirmou, srp.sucessos), (1, 1, 1, 1))

    def test_nf_referencia_sem_o_ok_lido_fecha_com_enter(self):
        srp = SRP0236()
        srp.com_referencia, srp.sem_ok_ref, srp.com_aviso_frete = True, True, True
        with ambiente(srp):
            codigo, avisos, _ = rodar(srp, [nota(CHAVE_A, [item("900135")])])
        self.assertEqual(codigo, 0, avisos)
        self.assertEqual((srp.ok_referencia, srp.enters_referencia), (0, 7))  # no simulador fecha no 7o Enter
        self.assertEqual((srp.reintegrou, srp.sucessos), (1, 1))

    def test_rateio_sem_o_campo_pausa(self):
        srp = SRP0236(colunas_tributo=("ident", "base"))  # Aliquota nao para: pausa, sem Tributos OK
        with ambiente(srp):
            codigo, avisos, _ = rodar(srp, [nota(CHAVE_A, [item("900135")])], com_continuar=False)
        self.assertEqual(codigo, 1)
        self.assertTrue(any("Aliquota" in a for a in avisos), avisos)

    def test_valor_unit_amarelo(self):
        srp = SRP0236()  # o Valor Unit nao fica ciano: o robo confere a entrada pela rolagem da grade
        with ambiente(srp):
            codigo, avisos, _ = rodar(srp, [nota(CHAVE_A, [item("900135", unit="8.5858")])])
        self.assertEqual(codigo, 0, avisos)
        self.assertEqual(srp.integradas[0]["unit0"], "8.5858")
        self.assertNotIn("qtdfisica0", srp.integradas[0])

    def test_enter_nao_entra_no_valor_unit(self):
        srp = SRP0236(parado={"qtdfisica"})  # Enter no Qtd.Fisica nao anda e a grade nao rola: nao digita o Valor Unit
        with ambiente(srp):
            codigo, avisos, _ = rodar(srp, [nota(CHAVE_A, [item("900135", unit="8.5858")])], com_continuar=False)
        self.assertEqual(codigo, 1)
        self.assertTrue(any("nao saiu do Qtd.Fisica" in a for a in avisos), avisos)
        self.assertNotIn("qtdfisica0", srp.atual)

    def test_cursor_fora_da_chave_nao_digita(self):
        srp = SRP0236()
        srp.indice = 8  # Data Emissao
        with ambiente(srp):
            codigo, avisos, _ = rodar(srp, [nota(CHAVE_A, [item("900135")])])
        self.assertEqual(codigo, 1)
        self.assertIn("Nada foi digitado", avisos[-1])
        self.assertEqual(srp.atual, {})

    def test_aviso_pausa_e_usuario_termina(self):
        srp = SRP0236(recusar={"data"})

        def usuario(srp):  # termina a nota a mao e volta o cursor para a Chave
            srp.atual, srp.indice, srp.alerta = {}, 0, False
            srp.recusar.clear()

        notas = [nota(CHAVE_A, [item("900135")]), nota(CHAVE_B, [item("900266")])]
        notas[1]["itens"][0]["linha"] = 3
        with ambiente(srp):
            codigo, avisos, estados = rodar(srp, notas, ao_pausar=usuario)
        self.assertEqual(codigo, 0, avisos)
        self.assertTrue(any("apareceu um aviso do SRP" in a and "Data Emissao" in a for a in avisos))
        self.assertIn((2, "pausado"), estados)
        self.assertEqual([n["chave"] for n in srp.integradas], [CHAVE_B])

    def test_sem_continuar_interrompe(self):
        srp = SRP0236(recusar={"qtd"})
        with ambiente(srp):
            codigo, avisos, estados = rodar(srp, [nota(CHAVE_A, [item("900135")])], com_continuar=False)
        self.assertEqual(codigo, 1)
        self.assertIn("Interrompido", avisos[-1])
        self.assertIn((2, "erro"), estados)

    def test_sem_rotulos_so_conta_enters(self):
        srp = SRP0236()
        rateio = PALAVRAS[PALAVRAS.index(("Ident", 800, 560, 40, 12)):]  # o Rateio e lido quando abre
        with ambiente(srp, palavras=[("Integrar", 500, 300, 50, 12)] + rateio):
            codigo, avisos, _ = rodar(srp, [nota(CHAVE_A, [item("900135")])])
        self.assertEqual(codigo, 0, avisos)
        self.assertTrue(any("nao li na tela os rotulos" in a for a in avisos))
        self.assertEqual(srp.integradas[0]["t114ident0"], "0")


if __name__ == "__main__":
    unittest.main()
