"""Aparência escura do programa de controle: cores, botões arredondados, cartões e diálogos.

Só usa o tkinter. Os cantos arredondados são imagens geradas aqui, porque o tkinter não suaviza
o desenho de formas no Windows.
"""
import ctypes
import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk

FUNDO = "#0e1116"
CARTAO = "#171b22"
BOTAO = "#232a35"
BOTAO_SOBRE = "#2e3746"
BOTAO_APERTADO = "#1c222b"
BOTAO_INATIVO = "#1b2028"
CAMPO = "#0b0e12"
TEXTO = "#e8ebf0"
APAGADO = "#9aa4b5"
INATIVO = "#5d6675"
VERDE = "#34c77b"
VERDE_SOBRE = "#4ad98e"
VERDE_APERTADO = "#2aa866"
SOBRE_VERDE = "#06210f"
AMARELO = "#e0a63a"
VERMELHO = "#ff7b6b"
FOCO = "#8fb7ff"
LETRA = "Segoe UI"
BATERIA_BAIXA = 15  # por cento

# tipo de botão -> (cor normal, com o mouse em cima, apertado, texto)
TIPOS = {
    "normal": (BOTAO, BOTAO_SOBRE, BOTAO_APERTADO, TEXTO),
    "principal": (VERDE, VERDE_SOBRE, VERDE_APERTADO, SOBRE_VERDE),
    "perigo": (BOTAO, "#4a2a2c", BOTAO_APERTADO, VERMELHO),
}

_imagens = {}


def misturar(cor, fundo, parte):
    a, b = (tuple(int(c[i:i + 2], 16) for i in (1, 3, 5)) for c in (cor, fundo))
    return "#%02x%02x%02x" % tuple(round(x * parte + y * (1 - parte)) for x, y in zip(a, b))


def retangulo(janela, largura, altura, raio, cor, fundo, borda=None):
    """Imagem de um retângulo de cantos suaves, com uma borda opcional de um ponto."""
    chave = (largura, altura, raio, cor, fundo, borda)
    if chave in _imagens:
        return _imagens[chave]

    def cobertura(x, y, r, recuo):
        # quanto do ponto fica dentro da forma, medido em 4x4 posições
        dentro = 0
        for i in range(4):
            for j in range(4):
                dx = r + recuo - (x + (i + 0.5) / 4)
                dy = r + recuo - (y + (j + 0.5) / 4)
                fora = x + (i + 0.5) / 4 < recuo or y + (j + 0.5) / 4 < recuo
                if not fora and (dx <= 0 or dy <= 0 or dx * dx + dy * dy <= r * r):
                    dentro += 1
        return dentro / 16

    def ponto(x, y):
        c = misturar(borda or cor, fundo, cobertura(x, y, raio, 0))
        return misturar(cor, c, cobertura(x, y, raio - 1, 1)) if borda else c

    lado = raio + 1
    img = tk.PhotoImage(master=janela, width=largura, height=altura)
    img.put(cor, to=(0, 0, largura, altura))
    if borda:
        for area in ((0, 0, largura, 1), (0, altura - 1, largura, altura),
                     (0, 0, 1, altura), (largura - 1, 0, largura, altura)):
            img.put(borda, to=area)
    canto = [[ponto(x, y) for x in range(lado)] for y in range(lado)]
    for y, linha in enumerate(canto):
        esquerda, direita = "{%s}" % " ".join(linha), "{%s}" % " ".join(reversed(linha))
        for yy in (y, altura - 1 - y):
            img.put(esquerda, to=(0, yy))
            img.put(direita, to=(largura - lado, yy))
    _imagens[chave] = img
    return img


def preparar(janela):
    """Barra de título escura, estilos e menus escuros do Windows."""
    janela.configure(bg=FUNDO)
    try:
        # pedido não documentado do Windows 10/11; deixa escura a janela de escolher arquivo
        uxtheme = ctypes.WinDLL("uxtheme")
        uxtheme[135](2)
        uxtheme[136]()
    except (OSError, AttributeError):
        pass
    barra_escura(janela)
    e = ttk.Style(janela)
    e.theme_use("clam")
    e.element_create("Cartao.fundo", "image", retangulo(janela, 40, 40, 12, CARTAO, FUNDO, "#232933"),
                     border=14, sticky="nsew")
    e.layout("Cartao.TFrame", [("Cartao.fundo", {"sticky": "nsew"})])
    e.configure("Cartao.TFrame", background=FUNDO)
    e.layout("Escura.Vertical.TScrollbar", [("Vertical.Scrollbar.trough", {"sticky": "ns", "children": [
        ("Vertical.Scrollbar.thumb", {"expand": "1", "sticky": "nswe"})]})])
    e.configure("Escura.Vertical.TScrollbar", troughcolor=CAMPO, background=BOTAO_SOBRE, bordercolor=CAMPO,
                lightcolor=BOTAO_SOBRE, darkcolor=BOTAO_SOBRE, relief="flat", width=10, gripcount=0)
    e.map("Escura.Vertical.TScrollbar", background=[("disabled", CAMPO), ("active", INATIVO)],
          lightcolor=[("disabled", CAMPO)], darkcolor=[("disabled", CAMPO)])
    e.configure("Fina.Horizontal.TProgressbar", troughcolor=FUNDO, background=VERDE, bordercolor=FUNDO,
                lightcolor=VERDE, darkcolor=VERDE, thickness=3)


def barra_escura(janela):
    try:
        janela.update_idletasks()
        alca = ctypes.windll.user32.GetParent(janela.winfo_id())
        for atributo, valor in ((20, 1), (35, int(FUNDO[5:7] + FUNDO[3:5] + FUNDO[1:3], 16))):
            v = ctypes.c_int(valor)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(alca, atributo, ctypes.byref(v), ctypes.sizeof(v))
    except (OSError, AttributeError):
        pass


def fonte_icones():
    nomes = tkfont.families()
    return next((n for n in ("Segoe Fluent Icons", "Segoe MDL2 Assets") if n in nomes), None)


class Botao(tk.Canvas):
    """Botão plano com ícone. Funciona com mouse, Tab, Espaço e Enter."""

    def __init__(self, pai, texto, comando, icone="", tipo="normal", largura=140, altura=38, fundo=CARTAO):
        super().__init__(pai, width=largura, height=altura, bg=fundo, highlightthickness=0, bd=0,
                         takefocus=1, cursor="hand2")
        self.texto, self.comando, self.icone, self.tipo, self.fundo = texto, comando, icone, tipo, fundo
        self.ativo = True
        self.sobre = self.apertado = self.foco = False
        self.letras = fonte_icones()
        self.bind("<Configure>", lambda e: self.desenhar())
        self.bind("<Enter>", lambda e: self.mudar(sobre=True))
        self.bind("<Leave>", lambda e: self.mudar(sobre=False, apertado=False))
        self.bind("<ButtonPress-1>", lambda e: self.mudar(apertado=True))
        self.bind("<ButtonRelease-1>", self.soltar)
        self.bind("<FocusIn>", lambda e: self.mudar(foco=True))
        self.bind("<FocusOut>", lambda e: self.mudar(foco=False))
        self.bind("<space>", lambda e: self.invoke())
        self.bind("<Return>", lambda e: self.invoke())

    def mudar(self, **novo):
        self.__dict__.update(novo)
        self.desenhar()

    def soltar(self, _):
        acionar = self.apertado and self.sobre
        self.mudar(apertado=False)
        if acionar:
            self.invoke()

    def invoke(self):
        if self.ativo:
            self.comando()

    def habilitar(self, sim):
        if sim != self.ativo:
            self.ativo = sim
            self.configure(cursor="hand2" if sim else "arrow", takefocus=1 if sim else 0)
            self.desenhar()

    def desenhar(self):
        l, a = self.winfo_width(), self.winfo_height()
        if l < 20 or a < 20:
            return
        normal, sobre, apertado, letra = TIPOS[self.tipo]
        cor = apertado if self.apertado else sobre if self.sobre else normal
        if not self.ativo:
            cor, letra = BOTAO_INATIVO, INATIVO
        self.delete("all")
        self.create_image(0, 0, anchor="nw", image=retangulo(
            self.winfo_toplevel(), l, a, 8, cor, self.fundo, FOCO if self.foco and self.ativo else None))
        x = 12
        if self.icone and self.letras:
            self.create_text(x, a / 2, anchor="w", text=self.icone, fill=letra, font=(self.letras, 12))
            x += 25
            self.create_text(x, a / 2, anchor="w", text=self.texto, fill=letra, font=(LETRA, 10))
        else:
            self.create_text(l / 2, a / 2, text=self.texto, fill=letra, font=(LETRA, 10))


class Bateria(tk.Frame):
    """Nível da bateria, com um raio no ícone quando o aparelho está ligado à energia."""

    # ícones de 0 a 100%, de 10 em 10, na fonte do Windows
    NORMAL = "\ue850\ue851\ue852\ue853\ue854\ue855\ue856\ue857\ue858\ue859\ue83f"
    LIGADA = "\ue85a\ue85b\ue85c\ue85d\ue85e\ue85f\ue860\ue861\ue862\ue83e\uea93"

    def __init__(self, pai):
        super().__init__(pai, bg=FUNDO)
        self.icone = tk.Label(self, bg=FUNDO, font=(fonte_icones() or LETRA, 22))
        self.icone.pack(side="left", padx=(0, 8))
        textos = tk.Frame(self, bg=FUNDO)
        textos.pack(side="left")
        linha = tk.Frame(textos, bg=FUNDO)
        linha.pack(anchor="w", fill="x")
        self.nivel = tk.Label(linha, bg=FUNDO, fg=TEXTO, font=(LETRA + " Semibold", 13), anchor="w")
        self.nivel.pack(side="left")
        self.tensao = tk.Label(linha, bg=FUNDO, fg=APAGADO, font=(LETRA, 9), anchor="sw")
        self.tensao.pack(side="left", padx=(8, 0), pady=(4, 0))
        self.grafico = tk.Canvas(linha, width=54, height=14, bg=FUNDO, highlightthickness=0, bd=0)
        self.grafico.pack(side="left", padx=(6, 0), pady=(4, 0))
        self.texto = tk.Label(textos, bg=FUNDO, fg=APAGADO, font=(LETRA, 9), anchor="w", width=38)
        self.texto.pack(anchor="w")

    def mostrar(self, nivel, texto, ligada, tensao="", quente=False, volts_hist=None, tendencia_v=0):
        seta = " ↑" if tendencia_v > 0 else " ↓" if tendencia_v < 0 else " →" if volts_hist and len(volts_hist) >= 3 else ""
        aviso = " · Temp. alta!" if quente else ""
        self.tensao.configure(text=(tensao + seta + aviso) if tensao else "", fg=VERMELHO if quente else APAGADO)
        self._desenhar_tendencia(volts_hist or [], tendencia_v)
        if nivel is None:
            for parte in (self.icone, self.nivel, self.texto):
                parte.configure(text="")
            return
        baixa = nivel <= BATERIA_BAIXA and not ligada
        cor = VERMELHO if baixa else VERDE if ligada else TEXTO
        letras = self.LIGADA if ligada else self.NORMAL
        self.icone.configure(text=letras[min(nivel, 100) // 10] if fonte_icones() else "", fg=cor)
        self.nivel.configure(text="%d%%" % nivel, fg=VERMELHO if baixa else TEXTO)
        self.texto.configure(text=texto, fg=cor if baixa or ligada else APAGADO)

    def _desenhar_tendencia(self, hist, tendencia):
        self.grafico.delete("all")
        if len(hist) < 2:
            return
        mn, mx = min(hist), max(hist)
        sp = mx - mn
        if sp < 0.04:
            mn -= (0.04 - sp) / 2
            sp = 0.04
        cor = VERDE if tendencia > 0 else VERMELHO if tendencia < 0 else APAGADO
        pts = []
        for i, v in enumerate(hist):
            pts.append(2 + 50 * i / (len(hist) - 1))
            pts.append(12 - 10 * (v - mn) / sp)
        self.grafico.create_line(*pts, fill=cor, width=1.5, smooth=False)


class Chave(tk.Canvas):
    """Liga e desliga uma opção; "variavel" é um BooleanVar."""

    def __init__(self, pai, texto, variavel):
        largura = 52 + tkfont.Font(family=LETRA, size=10).measure(texto)
        super().__init__(pai, width=largura, height=26, bg=CARTAO, highlightthickness=0, bd=0,
                         takefocus=1, cursor="hand2")
        self.texto, self.variavel = texto, variavel
        for evento in ("<Button-1>", "<space>", "<Return>"):
            self.bind(evento, lambda e: self.variavel.set(not self.variavel.get()))
        for evento in ("<Configure>", "<FocusIn>", "<FocusOut>"):
            self.bind(evento, lambda e: self.desenhar())
        variavel.trace_add("write", lambda *a: self.desenhar())

    def desenhar(self):
        ligado = self.variavel.get()
        foco = self.focus_get() is self
        trilho = VERDE if ligado else "#3a4352"
        self.delete("all")
        self.create_image(0, 3, anchor="nw", image=retangulo(
            self.winfo_toplevel(), 40, 20, 10, trilho, CARTAO, FOCO if foco else None))
        self.create_image(23 if ligado else 3, 6, anchor="nw", image=retangulo(
            self.winfo_toplevel(), 14, 14, 7, SOBRE_VERDE if ligado else TEXTO, trilho))
        self.create_text(50, 13, anchor="w", text=self.texto, fill=TEXTO, font=(LETRA, 10))


def cartao(pai, titulo):
    """Cartão com título. Devolve (cartão, área para os componentes)."""
    c = ttk.Frame(pai, style="Cartao.TFrame", padding=(16, 12, 16, 14))
    tk.Label(c, text=titulo, bg=CARTAO, fg=APAGADO, font=(LETRA + " Semibold", 10)).pack(anchor="w", pady=(0, 8))
    area = tk.Frame(c, bg=CARTAO)
    area.pack(fill="both", expand=True)
    return c, area


class Dialogo(tk.Toplevel):
    """Pergunta escura e modal. "resultado" fica None quando a pessoa cancela."""

    def __init__(self, pai, titulo, texto, acao, tipo="principal", itens=None):
        super().__init__(pai, bg=FUNDO, padx=22, pady=18)
        self.withdraw()
        self.title(titulo)
        self.resizable(False, False)
        self.transient(pai)
        self.resultado = None
        self.lista = None
        tk.Label(self, text=texto, bg=FUNDO, fg=TEXTO, font=(LETRA, 11), justify="left", wraplength=400).pack(
            anchor="w", pady=(0, 14))
        if itens:
            caixa = tk.Frame(self, bg=CAMPO, padx=6, pady=6)
            caixa.pack(fill="both", expand=True, pady=(0, 14))
            self.lista = tk.Listbox(caixa, height=min(max(len(itens), 4), 12), width=46, bg=CAMPO, fg=TEXTO,
                                    font=(LETRA, 10), bd=0, highlightthickness=0, activestyle="none",
                                    selectbackground=BOTAO_SOBRE, selectforeground=TEXTO, exportselection=False)
            barra = ttk.Scrollbar(caixa, style="Escura.Vertical.TScrollbar", command=self.lista.yview)
            self.lista.configure(yscrollcommand=barra.set)
            self.lista.insert("end", *itens)
            self.lista.selection_set(0)
            if len(itens) > 12:
                barra.pack(side="right", fill="y")
            self.lista.pack(side="left", fill="both", expand=True)
            self.lista.bind("<Double-Button-1>", lambda e: self.aceitar())
        linha = tk.Frame(self, bg=FUNDO)
        linha.pack(fill="x")
        Botao(linha, acao, self.aceitar, tipo=tipo, largura=120, fundo=FUNDO).pack(side="right")
        cancelar = Botao(linha, "Cancelar", self.destroy, largura=110, fundo=FUNDO)
        cancelar.pack(side="right", padx=8)
        self.bind("<Escape>", lambda e: self.destroy())
        if self.lista:
            self.lista.bind("<Return>", lambda e: self.aceitar())
        self.update_idletasks()
        x = pai.winfo_rootx() + (pai.winfo_width() - self.winfo_reqwidth()) // 2
        y = pai.winfo_rooty() + (pai.winfo_height() - self.winfo_reqheight()) // 3
        self.geometry("+%d+%d" % (max(x, 0), max(y, 0)))
        barra_escura(self)
        self.deiconify()
        self.grab_set()
        (self.lista or cancelar).focus_set()

    def aceitar(self):
        self.resultado = self.lista.get(self.lista.curselection()[0]) if self.lista else True
        self.destroy()

    @classmethod
    def perguntar(cls, *args, **kw):
        d = cls(*args, **kw)
        d.wait_window()
        return d.resultado
