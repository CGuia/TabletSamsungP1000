"""Controle do tablet (Galaxy Tab GT-P1000L) pelo PC, usando o adb.

    python controle.py

Pelo cabo, via adb, faz tudo. Pelo Wi-Fi, os comandos passam pelo painel (painel.py) e são
cumpridos no tablet pelo app e pelo ajudante. O ajudante é ligado pelo cabo e vale até o tablet
ser reiniciado; sem ele, sobram os comandos que um app comum pode fazer.

Precisa do driver USB da Samsung no PC e, no tablet, da Depuração USB ligada com o modo
Samsung Kies em Configurações USB (o modo Armazenamento em massa esconde a depuração).
Usa o adb 34 da pasta adb\\, porque o adb 37 não aceita o driver deste tablet. Ele roda em
uma porta própria para não atrapalhar o adb do Android SDK. O programa só envia comandos para o
aparelho de número SERIAL, mesmo que haja outros Android conectados ao PC.
"""
import ctypes
import gzip
import json
import os
import pathlib
import queue
import re
import secrets
import shutil
import socket
import struct
import subprocess
import sys
import threading
import time
import tkinter as tk
import urllib.request
import zlib
from tkinter import filedialog, ttk

PASTA = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(PASTA.parent / "painel"))
from painel import Carga  # noqa: E402
import painel as pnl  # noqa: E402
import visual as v

SERIAL = "393185D6A8E600EC"
ADB = PASTA / "adb" / "adb.exe"
PORTA_ADB = "5038"
APK_PAINEL = PASTA.parent / "painel" / "painel.apk"
PACOTE_PAINEL = "br.painel.pc"
INTERVALO_MS = 4000
PORTA_PAINEL = 8765
# Mesma hora de Brasília. O Android 2.3 ainda aplicaria o horário de verão, extinto, em America/Sao_Paulo.
FUSO = "America/Fortaleza"
PAINEL = "http://127.0.0.1:%d" % PORTA_PAINEL
ARQUIVO_CHAVE = PASTA.parent / "painel" / "chave.txt"
ENVIOS = PASTA.parent / "painel" / "envios"
ICONE = PASTA.parent / "app" / "res" / "drawable-hdpi" / "icone.png"

AJUDA_CONEXAO = (
    "Tablet não encontrado. Pelo Wi-Fi: abra o app Painel do PC no tablet. Pelo cabo: escolha Samsung "
    "Kies em Configurações > Conexões sem fio e rede > Configurações USB e ative a Depuração USB."
)
ESTADOS = {
    "offline": "O tablet está conectado, mas não responde. Reconecte o cabo.",
    "unauthorized": "Autorize este PC na tela do tablet.",
}
# os ícones são letras da fonte Segoe Fluent Icons, do Windows
TELAS = [
    ("Configurações", "android.settings.SETTINGS", "\ue713"),
    ("Wi-Fi", "android.settings.WIFI_SETTINGS", "\ue701"),
    ("Tela", "android.settings.DISPLAY_SETTINGS", "\ue706"),
    ("Som", "android.settings.SOUND_SETTINGS", "\ue767"),
    ("Data e hora", "android.settings.DATE_SETTINGS", "\ue787"),
    ("Aplicativos", "android.settings.APPLICATION_SETTINGS", "\ue71d"),
]
TECLAS = [("Voltar", 4, "\ue72b"), ("Início", 3, "\ue80f"), ("Menu", 82, "\ue700"),
          ("Volume −", 25, "\ue993"), ("Volume +", 24, "\ue995"), ("Ligar/apagar", 26, "\ue7e8")]
# teclas que também funcionam pelo Wi-Fi -> comando do app
TECLAS_WIFI = {3: ("inicio", ""), 25: ("volume", "menos"), 24: ("volume", "mais")}
# botoes da tela Controles -> acao no painel.py (midia com icone; atalhos do PC so com texto)
MIDIA = [("Vol \u2212", "volume-menos", "\ue993"), ("Mudo", "mudo", "\ue74f"),
         ("Vol +", "volume-mais", "\ue995"), ("Anterior", "anterior", "\ue892"),
         ("Tocar/Pausar", "tocar", "\ue768"), ("Pr\u00f3xima", "proxima", "\ue893")]
ATALHOS_PC = [("Desktop", "area-trabalho", ""), ("Janelas", "trocar-janela", ""),
              ("Tarefas", "gerenciador", ""), ("GitHub", "github-pc", ""),
              ("Apagar tela", "apagar-tela", ""), ("Travar PC", "travar-pc", "")]


class Falha(Exception):
    """Erro com mensagem pronta para mostrar na janela."""


def adb(*args, limite=30, serial=True):
    comando = [str(ADB), "-P", PORTA_ADB] + (["-s", SERIAL] if serial else []) + list(args)
    try:
        r = subprocess.run(comando, capture_output=True, timeout=limite,
                           stdin=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
    except FileNotFoundError:
        raise Falha("adb não encontrado em %s" % ADB)
    except subprocess.TimeoutExpired:
        raise Falha("O tablet demorou demais para responder.")
    saida = (r.stdout + r.stderr).decode("utf-8", "replace").replace("\r", "").strip()
    if r.returncode:
        raise Falha(saida or "O adb falhou (código %d)." % r.returncode)
    return saida


def shell_em_segundo_plano(*linhas):
    """Deixa programas rodando no tablet. Só o shell interativo os mantém vivos depois da sessão."""
    p = subprocess.Popen([str(ADB), "-P", PORTA_ADB, "-s", SERIAL, "shell"], stdin=subprocess.PIPE,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        for linha in linhas + ("exit",):
            p.stdin.write(linha.encode() + b"\n")
            p.stdin.flush()
            time.sleep(0.5)
        p.stdin.close()
        p.wait(timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        p.kill()


def shell(comando, **kw):
    # o adb antigo não informa o código de saída, então os erros são vistos pelo texto
    saida = adb("shell", comando, **kw)
    if re.search(r"^(Error|Failure|.*not found$|.*[Pp]ermission denied)", saida, re.M):
        raise Falha(saida)
    return saida


def estado():
    """'device' quando o tablet está pronto, outro estado do adb, ou None se não está conectado."""
    for linha in adb("devices", serial=False).splitlines():
        partes = linha.split()
        if len(partes) >= 2 and partes[0] == SERIAL:
            return partes[1]
    return None


def resumo():
    versao = shell("getprop ro.build.version.release")
    modelo = shell("getprop ro.product.model")
    return "%s, Android %s" % (modelo, versao)


carga_cabo = Carga()


def bateria_cabo():
    texto = shell("dumpsys battery")
    fonte = 1 if "AC powered: true" in texto else 2 if "USB powered: true" in texto else 0
    nivel, situacao, volts, graus = (re.search(nome + r": ?(-?\d+)", texto)
                                     for nome in ("level", "status", "voltage", "temperature"))
    carga_cabo.anotar(
        nivel and nivel.group(1),
        "%d %s" % (fonte, situacao.group(1) if situacao else 0),
        volts and graus and "%s %s" % (volts.group(1), graus.group(1)),
    )
    return carga_cabo.resumo()


def instalar(apk):
    saida = adb("install", "-r", str(apk), limite=300)
    if "Success" not in saida:
        raise Falha(saida or "A instalação não foi confirmada pelo tablet.")
    return "Instalado: %s" % pathlib.Path(apk).name


def apps_instalados():
    """Pacotes instalados pelo usuário (os do sistema ficam em /system)."""
    achados = re.findall(r"^package:/(?:data/app|mnt/asec)/.*=([\w.]+)$", shell("pm list packages -f"), re.M)
    return sorted(achados)


def desinstalar(pacote):
    saida = adb("uninstall", pacote, limite=120)
    if "Success" not in saida:
        raise Falha(saida or "A remoção não foi confirmada pelo tablet.")
    return "Removido: %s" % pacote


def abrir_painel():
    shell("am start -n %s/.PainelActivity" % PACOTE_PAINEL)
    return "Painel aberto no tablet."


def parear():
    """Entrega ao app, pelo cabo, o endereço deste PC e a chave que libera botões e comandos."""
    if not ARQUIVO_CHAVE.is_file():
        raise Falha("O painel precisa estar rodando no PC (chave.txt não encontrado).")
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.connect(("192.168.0.1", 9))  # não envia nada, só descobre o IP deste PC na rede
        ip = s.getsockname()[0]
    chave = ARQUIVO_CHAVE.read_text(encoding="ascii").strip()
    shell("am start -n %s/.PainelActivity --es chave %s --es endereco %s:%d" % (PACOTE_PAINEL, chave, ip, PORTA_PAINEL))
    ligar_ajudante(chave, "%s:%d" % (ip, PORTA_PAINEL))
    acertar_fuso()
    return "App e ajudante ligados a este PC (%s). Já pode tirar o cabo." % ip


def ligar_ajudante(chave, endereco):
    apk = shell("pm path " + PACOTE_PAINEL).partition("package:")[2].strip()
    if not apk:
        raise Falha("O app Painel do PC não está instalado no tablet.")
    shell_em_segundo_plano(
        "export CHAVE=" + chave, "export CLASSPATH=" + apk,
        "app_process /system/bin %s.Ajudante %s </dev/null >/data/local/tmp/ajudante.log 2>&1 &"
        % (PACOTE_PAINEL, endereco))
    limite = time.monotonic() + 20
    while time.monotonic() < limite:
        if painel_http("/ajudante/estado/0")["online"]:
            return
        time.sleep(0.5)
    raise Falha("O ajudante não respondeu. " + adb("shell", "cat /data/local/tmp/ajudante.log"))


def painel_http(caminho, dados=None):
    pedido = urllib.request.Request(PAINEL + caminho, headers={"X-Painel": "1"},
                                    data=None if dados is None else json.dumps(dados).encode())
    try:
        with urllib.request.urlopen(pedido, timeout=5) as r:
            return json.load(r)
    except (OSError, ValueError) as erro:
        raise Falha("O painel não respondeu neste PC: %s" % erro)


def wifi(acao, valor="", espera=30, quem="tablet"):
    numero = painel_http("/%s/comando" % quem, {"acao": acao, "valor": valor})["id"]
    if numero is None:
        raise Falha("O tablet não está conectado pelo Wi-Fi.")
    limite = time.monotonic() + espera
    while time.monotonic() < limite:
        resultado = painel_http("/%s/estado/%d" % (quem, numero))["resultado"]
        if resultado is not None:
            if resultado.startswith("ERRO"):
                raise Falha(resultado)
            return resultado
        time.sleep(0.4)
    raise Falha("O tablet não confirmou o comando a tempo.")


def ajudante(acao, valor="", espera=40):
    return wifi(acao, valor, espera, quem="ajudante")


def acertar_fuso():
    """Espera o app recém-aberto responder; um comando entregue à versão anterior se perde."""
    for tentativa in range(4):
        time.sleep(3)
        try:
            return wifi("fuso", FUSO, espera=8)
        except Falha as erro:
            falha = erro
    raise Falha("O painel foi configurado, mas o fuso horário não: %s" % falha)


def com_ajudante():
    try:
        return painel_http("/ajudante/estado/0")["online"]
    except Falha:
        return False


def abrir_tela(acao, cabo):
    """Abre uma tela de configurações, tirando o bloqueio da frente quando o ajudante está ligado."""
    if com_ajudante():
        ajudante("desbloquear")
    if cabo:
        shell("am start -a " + acao)
    else:
        wifi("tela", acao)
    if com_ajudante():
        time.sleep(1.5)  # o painel aparece por cima do bloqueio; ao sair dele, o bloqueio pode voltar
        ajudante("desbloquear")


def tecla(codigo, cabo):
    # o ajudante também acende a tela e desbloqueia, o que o comando do cabo não faz
    if com_ajudante():
        ajudante("tecla", str(codigo))
    elif cabo:
        shell("input keyevent %d" % codigo)
    else:
        wifi(*TECLAS_WIFI[codigo])


def confirmar(saida):
    if "Success" not in saida:
        raise Falha(saida)
    return "Feito no tablet."


def capturar_wifi():
    largura, altura, bits, rotacao_tela = (int(n) for n in ajudante("capturar").split())
    with urllib.request.urlopen(PAINEL + "/ajudante/captura", timeout=10) as r:
        pontos = gzip.decompress(r.read())
    return salvar_captura((largura, altura, bits, ((16, 8), (8, 8), (0, 8)), pontos), rotacao_tela)


def configurar_wifi():
    if not APK_PAINEL.is_file():
        raise Falha("Instalador do painel não encontrado: %s" % APK_PAINEL)
    instalar_wifi(APK_PAINEL, True)
    ajudante("painel")
    acertar_fuso()
    try:
        ajudante("renovar")
    except Falha:
        return ("Painel atualizado e aberto no tablet. Para atualizar também o ajudante, ligue o cabo "
                "uma vez e clique em Configurar tudo.")
    return "Painel atualizado e aberto no tablet."


def instalar_wifi(apk, completo=False):
    ENVIOS.mkdir(exist_ok=True)
    copia = ENVIOS / (secrets.token_hex(8) + ".apk")
    shutil.copyfile(apk, copia)
    try:
        if completo:
            return confirmar(ajudante("instalar", copia.name, espera=300))
        wifi("instalar", copia.name, espera=300)
        return "Enviado. No tablet, escolha Instalador de pacotes (se ele perguntar) e toque em Instalar."
    finally:
        copia.unlink(missing_ok=True)


def configurar_tudo():
    if not APK_PAINEL.is_file():
        raise Falha("Instalador do painel não encontrado: %s" % APK_PAINEL)
    # o próprio app mantém a tela acesa; "svc power stayon" trava neste tablet
    return instalar(APK_PAINEL) + "\n" + parear()


def ler_tela():
    """Imagem bruta da tela pelo serviço "framebuffer" do adb (este Android não tem screencap).

    Devolve largura, altura, bits por ponto, posição e tamanho de cada cor, e os pontos.
    """
    with socket.create_connection(("127.0.0.1", int(PORTA_ADB)), timeout=20) as s:
        def ler(n):
            partes = []
            while n:
                p = s.recv(min(n, 65536))
                if not p:
                    raise Falha("O tablet interrompeu o envio da tela.")
                partes.append(p)
                n -= len(p)
            return b"".join(partes)

        def pedir(servico):
            s.sendall(b"%04x" % len(servico) + servico.encode())
            if ler(4) != b"OKAY":
                raise Falha("O tablet recusou o pedido: %s" % ler(int(ler(4), 16)).decode("utf-8", "replace"))

        pedir("host:transport:" + SERIAL)
        pedir("framebuffer:")
        versao, = struct.unpack("<I", ler(4))
        if versao == 16:  # formato antigo, sempre RGB565
            tamanho, largura, altura = struct.unpack("<3I", ler(12))
            bits, cores = 16, ((11, 5), (5, 6), (0, 5))
        elif versao == 1:
            bits, tamanho, largura, altura, ro, rl, bo, bl, go, gl, _, _ = struct.unpack("<12I", ler(48))
            cores = ((ro, rl), (go, gl), (bo, bl))
        else:
            raise Falha("Formato de tela desconhecido (%d)." % versao)
        s.sendall(b"\0")
        return largura, altura, bits, cores, ler(tamanho)


def rotacao():
    """Rotação atual da tela, de 0 (tablet em pé) a 3, em passos de 90 graus."""
    achado = re.search(r"mRotation=(\d)", shell("dumpsys window"))
    return int(achado.group(1)) if achado else 1


def girar(valores, largura, altura, vezes):
    """Gira a imagem 90 graus no sentido anti-horário, o número de vezes pedido."""
    for _ in range(vezes % 4):
        valores = [v for x in range(largura - 1, -1, -1) for v in valores[x::largura]]
        largura, altura = altura, largura
    return valores, largura, altura


def cores_da_tela(largura, altura, bits, cores, pontos, giros=0):
    """Converte a imagem bruta em largura, altura e bytes RGB."""
    n = largura * altura
    if bits not in (16, 32) or len(pontos) < n * bits // 8:
        raise Falha("Imagem da tela em formato inesperado (%d bits, %d bytes)." % (bits, len(pontos)))
    valores = struct.unpack("<%d%s" % (n, "H" if bits == 16 else "I"), pontos[:n * bits // 8])
    valores, largura, altura = girar(valores, largura, altura, giros)
    rgb = bytearray(n * 3)
    for canal, (posicao, tamanho) in enumerate(cores):
        maximo = (1 << tamanho) - 1
        escala = [valor * 255 // maximo for valor in range(maximo + 1)]
        rgb[canal::3] = bytes([escala[valor >> posicao & maximo] for valor in valores])
    return largura, altura, rgb


def png(largura, altura, rgb):
    passo = largura * 3
    linhas = b"".join(b"\0" + rgb[y * passo:(y + 1) * passo] for y in range(altura))

    def bloco(tipo, dados):
        return struct.pack(">I", len(dados)) + tipo + dados + struct.pack(">I", zlib.crc32(tipo + dados))

    return (b"\x89PNG\r\n\x1a\n" + bloco(b"IHDR", struct.pack(">IIBBBBB", largura, altura, 8, 2, 0, 0, 0))
            + bloco(b"IDAT", zlib.compress(linhas)) + bloco(b"IEND", b""))


def reduzir(largura, altura, rgb, vezes):
    """Diminui a imagem pela média de cada quadrado de pontos, para a letra continuar legível."""
    nova_l, nova_a = largura // vezes, altura // vezes
    saida = bytearray(nova_l * nova_a * 3)
    divisor = vezes * vezes
    for canal in range(3):
        plano = rgb[canal::3]
        pontos = bytearray()
        for y in range(nova_a):
            partes = [plano[(y * vezes + i) * largura + k:(y * vezes + i) * largura + nova_l * vezes:vezes]
                      for i in range(vezes) for k in range(vezes)]
            pontos += bytes([soma // divisor for soma in map(sum, zip(*partes))])
        saida[canal::3] = pontos
    return nova_l, nova_a, saida


PREVIA = (512, 300)
MAX_CAPTURAS = 50
ultima_captura = {}  # "arquivo" e "previa" (PNG pequeno) da captura mais recente


def limpar_capturas(pasta, limite=MAX_CAPTURAS):
    """Mantém apenas as `limite` capturas mais recentes na pasta."""
    arquivos = sorted(pasta.glob("tela-*.png"), key=lambda p: p.name, reverse=True)
    for antigo in arquivos[limite:]:
        antigo.unlink(missing_ok=True)


def salvar_captura(tela, rotacao_tela):
    destino = PASTA / "capturas" / time.strftime("tela-%Y%m%d-%H%M%S.png")
    destino.parent.mkdir(exist_ok=True)
    imagem = cores_da_tela(*tela, giros=rotacao_tela + 1)  # o painel deste tablet é montado girado 90 graus
    destino.write_bytes(png(*imagem))
    limpar_capturas(destino.parent)
    vezes = max(-(-imagem[0] // PREVIA[0]), -(-imagem[1] // PREVIA[1]))
    ultima_captura.update(arquivo=destino, previa=png(*reduzir(*imagem, vezes)))
    return "Tela salva em %s" % destino


def capturar():
    try:
        rotacao_tela = rotacao()
        tela = ler_tela()
    except OSError as erro:
        raise Falha("Não foi possível ler a tela: %s" % erro)
    return salvar_captura(tela, rotacao_tela)


TODOS = ("cabo", "completo", "wifi")
COMPLETO = ("cabo", "completo")


class Janela(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Controle do tablet")
        self.fila = queue.Queue()
        self.ocupado = False
        self.modo = None  # "cabo", "wifi" (só o app), "completo" (Wi-Fi com o ajudante) ou None
        self.botoes = []  # (botão, modos em que funciona)
        self.foto = None
        if ICONE.is_file():
            self.iconphoto(True, tk.PhotoImage(master=self, file=ICONE))
        v.preparar(self)
        self.montar()
        self.update_idletasks()
        self.minsize(self.winfo_reqwidth(), self.winfo_reqheight())
        self.habilitar()
        self.after(100, self.ler_fila)
        self.vigiar()

    def montar(self):
        topo = tk.Frame(self, bg=v.FUNDO)
        topo.pack(fill="x", padx=20, pady=(16, 0))
        self.botao(topo, "Configurar tudo", lambda: self.rodar(
            "Configurando o tablet", configurar_tudo if self.modo == "cabo" else configurar_wifi),
            COMPLETO, "\ue90f", "principal", largura=160, fundo=v.FUNDO).pack(side="right", padx=(16, 0))
        self.bateria = v.Bateria(topo)
        self.bateria.pack(side="right")
        self.carga = None
        self.avisou_baixa = False
        self.avisou_quente = False
        cab = tk.Frame(topo, bg=v.FUNDO)
        cab.pack(anchor="w", fill="x")
        self.menu_btn = v.Botao(cab, "", self.abrir_menu, icone="\ue700", largura=44, fundo=v.FUNDO)
        self.menu_btn.pack(side="left", padx=(0, 12))
        tk.Label(cab, text="Controle do tablet", bg=v.FUNDO, fg=v.TEXTO,
                 font=(v.LETRA + " Semibold", 17)).pack(side="left")
        linha = tk.Frame(topo, bg=v.FUNDO)
        linha.pack(anchor="w", fill="x")
        self.sinal = tk.Label(linha, text="\u25cf", bg=v.FUNDO, fg=v.INATIVO, font=(v.LETRA, 11))
        self.sinal.pack(side="left", anchor="n")
        self.situacao = tk.StringVar(value="Procurando o tablet...")
        # duas linhas reservadas: um aviso longo não empurra o resto da janela
        tk.Label(linha, textvariable=self.situacao, bg=v.FUNDO, fg=v.APAGADO, font=(v.LETRA, 10), height=2,
                 wraplength=620, justify="left", anchor="nw").pack(side="left", padx=4, pady=(2, 0))
        self.andamento = ttk.Progressbar(self, style="Fina.Horizontal.TProgressbar", mode="determinate")
        self.andamento.pack(fill="x", padx=20)

        self.corpo = tk.Frame(self, bg=v.FUNDO)
        self.corpo.pack(fill="both", expand=True, padx=20, pady=(2, 20))
        self.telas = {}
        self.tela_atual = None
        self.montar_inicio()
        self.montar_controles()
        self.montar_ias()
        self.montar_github()
        self.mostrar_tela("inicio")

    def montar_inicio(self):
        tela = tk.Frame(self.corpo, bg=v.FUNDO)
        self.telas["inicio"] = tela
        tela.columnconfigure(1, weight=1)
        tela.rowconfigure(0, weight=1)
        esquerda = tk.Frame(tela, bg=v.FUNDO)
        esquerda.grid(row=0, column=0, sticky="n")
        direita = tk.Frame(tela, bg=v.FUNDO)
        direita.grid(row=0, column=1, sticky="nsew", padx=(14, 0))

        self.grade(esquerda, "Aplicativos", 2, [
            ("Instalar APK", self.escolher_apk, TODOS, "\ue896"),
            ("Listar instalados", lambda: self.rodar("Lendo os aplicativos", self.listar), TODOS, "\ue8fd"),
            ("Abrir o painel", lambda: self.rodar(
                "Abrindo o painel", self.escolher(abrir_painel, "painel")), TODOS, "\ue9d9"),
            ("Remover aplicativo", self.remover, TODOS, "\ue74d", "perigo"),
        ])
        self.grade(esquerda, "Abrir no tablet", 3, [
            (nome, lambda n=nome, a=acao: self.rodar(
                "Abrindo " + n, lambda cabo=self.modo == "cabo": abrir_tela(a, cabo)), TODOS, icone)
            for nome, acao, icone in TELAS])
        self.grade(esquerda, "Teclas do tablet", 3, [
            (nome, lambda n=nome, c=codigo: self.rodar(n, lambda cabo=self.modo == "cabo": tecla(c, cabo)),
             TODOS if codigo in TECLAS_WIFI else COMPLETO, icone)
            for nome, codigo, icone in TECLAS])
        area = self.grade(esquerda, "Pelo cabo", 1, [])
        self.auto = tk.BooleanVar(value=False)
        v.Chave(area, "Configurar ao conectar o cabo", self.auto).pack(side="left")
        self.botao(area, "Reiniciar o tablet", self.reiniciar, icone="\ue72c", tipo="perigo", largura=170).pack(
            side="right")

        c, area = v.cartao(direita, "Tela do tablet")
        c.pack(fill="x", pady=(0, 14))
        self.previa = tk.Canvas(area, width=PREVIA[0], height=PREVIA[1], bg=v.CAMPO, highlightthickness=0)
        self.previa.pack()
        self.previa.bind("<Button-1>", self.abrir_captura)
        self.previa.create_text(PREVIA[0] / 2, PREVIA[1] / 2, fill=v.APAGADO, font=(v.LETRA, 10),
                                text="Clique em Capturar a tela para ver o tablet aqui")
        linha = tk.Frame(area, bg=v.CARTAO)
        linha.pack(fill="x", pady=(10, 0))
        self.legenda = tk.Label(linha, bg=v.CARTAO, fg=v.APAGADO, font=(v.LETRA, 9))
        self.legenda.pack(side="left")
        self.botao(linha, "Capturar a tela", lambda: self.rodar(
            "Capturando a tela", capturar if self.modo == "cabo" else capturar_wifi), COMPLETO,
            "\ue722", largura=160).pack(side="right")

        c, area = v.cartao(direita, "Atividade")
        c.pack(fill="both", expand=True)
        caixa = tk.Frame(area, bg=v.CAMPO, padx=10, pady=8)
        caixa.pack(fill="both", expand=True)
        self.registro = tk.Text(caixa, height=6, width=20, state="disabled", font=("Consolas", 10), wrap="word",
                                bg=v.CAMPO, fg=v.TEXTO, bd=0, highlightthickness=0, spacing3=3,
                                selectbackground=v.BOTAO_SOBRE, selectforeground=v.TEXTO)
        barra = ttk.Scrollbar(caixa, style="Escura.Vertical.TScrollbar", command=self.registro.yview)
        self.registro.configure(yscrollcommand=barra.set)
        barra.pack(side="right", fill="y")
        self.registro.pack(side="left", fill="both", expand=True)
        self.registro.tag_configure("hora", foreground=v.APAGADO)
        self.registro.tag_configure("erro", foreground=v.VERMELHO)

    def abrir_menu(self):
        m = tk.Menu(self, tearoff=0, bg=v.CARTAO, fg=v.TEXTO, activebackground=v.BOTAO_SOBRE,
                    activeforeground=v.TEXTO, bd=0, relief="flat", font=(v.LETRA, 10))
        for nome, rotulo in (("inicio", "Painel Inicial"), ("controles", "Controles"),
                             ("ias", "Consumo das IAs"), ("github", "GitHub")):
            m.add_command(label=rotulo, command=lambda n=nome: self.mostrar_tela(n))
        m.tk_popup(self.menu_btn.winfo_rootx(),
                   self.menu_btn.winfo_rooty() + self.menu_btn.winfo_height())

    def mostrar_tela(self, nome):
        if self.tela_atual == nome:
            return
        if self.tela_atual:
            self.telas[self.tela_atual].pack_forget()
        self.tela_atual = nome
        self.telas[nome].pack(fill="both", expand=True)
        if nome == "ias":
            self.atualizar_ias()
        elif nome == "github":
            self.atualizar_github()

    def montar_controles(self):
        tela = tk.Frame(self.corpo, bg=v.FUNDO)
        self.telas["controles"] = tela
        c, area = v.cartao(tela, "M\u00eddia e volume")
        c.pack(fill="x", pady=(0, 14))
        self.grade_acoes(area, MIDIA)
        c, area = v.cartao(tela, "Atalhos do PC")
        c.pack(fill="x", pady=(0, 14))
        self.grade_acoes(area, ATALHOS_PC)
        c, area = v.cartao(tela, "Bot\u00f5es personalizados")
        c.pack(fill="x")
        topo = tk.Frame(area, bg=v.CARTAO)
        topo.pack(fill="x")
        tk.Label(topo, text="Atalhos que voc\u00ea cria: um nome e as teclas ou o aplicativo que ele abre.",
                 bg=v.CARTAO, fg=v.APAGADO, font=(v.LETRA, 9)).pack(side="left")
        v.Botao(topo, "Personalizar", self.abrir_editor, icone="\ue713", largura=150,
                fundo=v.CARTAO).pack(side="right")
        self.area_personalizados = tk.Frame(area, bg=v.CARTAO)
        self.area_personalizados.pack(fill="x", pady=(12, 0))
        self.render_personalizados()

    def grade_acoes(self, area, itens, colunas=3, largura=150):
        for i, (texto, acao, icone) in enumerate(itens):
            v.Botao(area, texto, lambda a=acao: self.acionar(a), icone=icone, largura=largura).grid(
                row=i // colunas, column=i % colunas,
                padx=(0 if i % colunas == 0 else 8, 0), pady=(0 if i < colunas else 8, 0))

    @staticmethod
    def acionar(acao):
        def faz():
            try:
                if acao in pnl.TECLAS:
                    pnl.apertar(acao)
                elif acao in pnl.ACOES:
                    pnl.ACOES[acao]()
            except Exception:
                pass
        threading.Thread(target=faz, daemon=True).start()

    @staticmethod
    def acionar_personalizado(b):
        threading.Thread(target=lambda: pnl.executar_botao(b), daemon=True).start()

    def render_personalizados(self):
        for w in self.area_personalizados.winfo_children():
            w.destroy()
        botoes = pnl.ler_botoes()
        if not botoes:
            tk.Label(self.area_personalizados, text="Nenhum bot\u00e3o personalizado ainda.",
                     bg=v.CARTAO, fg=v.APAGADO, font=(v.LETRA, 10)).pack(anchor="w")
            return
        for i, b in enumerate(botoes):
            v.Botao(self.area_personalizados, b["nome"],
                    lambda bb=b: self.acionar_personalizado(bb), largura=150).grid(
                row=i // 3, column=i % 3, padx=(0 if i % 3 == 0 else 8, 0), pady=(0 if i < 3 else 8, 0))

    def abrir_editor(self):
        EditorBotoes(self, self.render_personalizados)

    def montar_ias(self):
        tela = tk.Frame(self.corpo, bg=v.FUNDO)
        self.telas["ias"] = tela
        c, area = v.cartao(tela, "Consumo das IAs no PC")
        c.pack(fill="both", expand=True)
        self.area_ias = tk.Frame(area, bg=v.CARTAO)
        self.area_ias.pack(fill="both", expand=True)
        tk.Label(self.area_ias, text="Lendo\u2026", bg=v.CARTAO, fg=v.APAGADO,
                 font=(v.LETRA, 10)).pack(anchor="w")

    def atualizar_ias(self):
        if self.tela_atual != "ias":
            return

        def ler():
            try:
                dados = pnl.consumo_ias()
            except Exception:
                dados = []
            self.fila.put(("ias", dados, None))
        threading.Thread(target=ler, daemon=True).start()
        self.after(3000, self.atualizar_ias)

    def render_ias(self, lista):
        for w in self.area_ias.winfo_children():
            w.destroy()
        if not lista:
            tk.Label(self.area_ias, text="Nenhum app de IA em execu\u00e7\u00e3o agora.",
                     bg=v.CARTAO, fg=v.APAGADO, font=(v.LETRA, 10)).pack(anchor="w")
            return
        for a in lista:
            linha = tk.Frame(self.area_ias, bg=v.CARTAO)
            linha.pack(fill="x", pady=3)
            tk.Label(linha, text=a["nome"], bg=v.CARTAO, fg=v.TEXTO,
                     font=(v.LETRA + " Semibold", 10)).pack(side="left")
            tk.Label(linha, text="%s%% CPU \u00b7 %d MB" % (str(a["cpu"]).replace(".", ","), a["ram_mb"]),
                     bg=v.CARTAO, fg=v.APAGADO, font=(v.LETRA, 10)).pack(side="right")

    def montar_github(self):
        tela = tk.Frame(self.corpo, bg=v.FUNDO)
        self.telas["github"] = tela
        c, area = v.cartao(tela, "Reposit\u00f3rios no GitHub")
        c.pack(fill="both", expand=True)
        caixa = tk.Frame(area, bg=v.CAMPO, padx=10, pady=8)
        caixa.pack(fill="both", expand=True)
        self.lista_github = tk.Text(caixa, height=12, width=20, state="disabled", wrap="none",
                                    font=(v.LETRA, 10), bg=v.CAMPO, fg=v.TEXTO, bd=0, highlightthickness=0,
                                    spacing3=4, selectbackground=v.BOTAO_SOBRE, selectforeground=v.TEXTO)
        barra = ttk.Scrollbar(caixa, style="Escura.Vertical.TScrollbar", command=self.lista_github.yview)
        self.lista_github.configure(yscrollcommand=barra.set)
        barra.pack(side="right", fill="y")
        self.lista_github.pack(side="left", fill="both", expand=True)
        self.lista_github.tag_configure("sub", foreground=v.APAGADO)
        self.lista_github.tag_configure("pr", foreground=v.AMARELO)

    def atualizar_github(self):
        if self.tela_atual != "github":
            return

        def ler():
            try:
                g = painel_http("/dados").get("github")
            except Exception:
                g = {"erro": True}
            self.fila.put(("github", g, None))
        threading.Thread(target=ler, daemon=True).start()
        self.after(30000, self.atualizar_github)

    def render_github(self, g):
        self.lista_github.configure(state="normal")
        self.lista_github.delete("1.0", "end")
        if not g or g.get("erro") or not g.get("repos"):
            self.lista_github.insert("end", "N\u00e3o foi poss\u00edvel consultar o GitHub.\n"
                                     "O painel do PC precisa estar aberto.", "sub")
        else:
            for r in g["repos"]:
                self.lista_github.insert("end", ("\U0001f512 " if r.get("privado") else "") + r["nome"])
                if r.get("prs"):
                    self.lista_github.insert("end", "  %d PR" % r["prs"], "pr")
                self.lista_github.insert("end", "   " + r.get("quando", ""), "sub")
                self.lista_github.insert("end", "\n   " + (r.get("autor") or "\u2014") + "\n", "sub")
            if g.get("atualizado"):
                self.lista_github.insert("end", "\nAtualizado \u00e0s " + g["atualizado"], "sub")
        self.lista_github.configure(state="disabled")

    def grade(self, pai, titulo, colunas, itens):
        c, area = v.cartao(pai, titulo)
        c.pack(fill="x", pady=(0, 0 if titulo == "Pelo cabo" else 14))
        largura = (448 - 8 * (colunas - 1)) // colunas
        for i, (texto, comando, modos, icone, *tipo) in enumerate(itens):
            self.botao(area, texto, comando, modos, icone, *tipo, largura=largura).grid(
                row=i // colunas, column=i % colunas, padx=(0 if i % colunas == 0 else 8, 0),
                pady=(0 if i < colunas else 8, 0))
        return area

    def botao(self, pai, texto, comando, modos=("cabo",), icone="", tipo="normal", largura=140, fundo=v.CARTAO):
        b = v.Botao(pai, texto, comando, icone, tipo, largura, fundo=fundo)
        self.botoes.append((b, modos))
        return b

    def escolher(self, pelo_cabo, acao, valor=""):
        """Função que cumpre o pedido pelo caminho disponível agora."""
        return pelo_cabo if self.modo == "cabo" else lambda: wifi(acao, valor)

    def habilitar(self):
        for b, modos in self.botoes:
            b.habilitar(self.modo in modos and not self.ocupado)

    def anotar(self, texto):
        self.registro.configure(state="normal")
        self.registro.insert("end", time.strftime("%H:%M:%S  "), "hora")
        self.registro.insert("end", texto + "\n", "erro" if texto.startswith(("ERRO", "ATENÇÃO")) else "")
        self.registro.see("end")
        self.registro.configure(state="disabled")

    # Os comandos rodam em outra linha de execução; só a janela mexe nos componentes.
    def rodar(self, titulo, funcao, depois=None):
        """Roda a função e anota o resultado, ou o entrega a "depois", na janela."""
        if self.ocupado:
            return
        self.ocupado = True
        self.habilitar()
        self.andamento.configure(mode="indeterminate")
        self.andamento.start(12)
        self.anotar(titulo + "...")

        def trabalho():
            try:
                self.fila.put(("fim", funcao() or "Pronto.", depois))
            except Falha as erro:
                self.fila.put(("fim", "ERRO: %s" % erro, None))
            except Exception as erro:
                self.fila.put(("fim", "ERRO inesperado: %r" % erro, None))
        threading.Thread(target=trabalho, daemon=True).start()

    def vigiar(self):
        def trabalho():
            try:
                self.fila.put(("estado", self.verificar(), None))
            except Exception as erro:
                self.fila.put(("estado", (None, "Erro inesperado: %r" % erro, None), None))
        threading.Thread(target=trabalho, daemon=True).start()

    @staticmethod
    def verificar():
        problema = AJUDA_CONEXAO
        try:
            e = estado()
            if e == "device":
                return "cabo", "Conectado pelo cabo: " + resumo(), bateria_cabo()
            problema = ESTADOS.get(e, AJUDA_CONEXAO)
        except Falha as erro:
            problema = str(erro)
        try:
            s = painel_http("/tablet/estado/0")
            carga = s.get("carga")
            if carga is None and s.get("bateria") is not None:
                carga_cabo.anotar(s["bateria"], s.get("energia"), s.get("tensao"))
                carga = carga_cabo.resumo()
            if s["online"] and painel_http("/ajudante/estado/0")["online"]:
                return "completo", "Conectado pelo Wi-Fi, com todos os comandos", carga
            if s["online"]:
                return "wifi", ("Conectado pelo Wi-Fi. Para liberar todos os comandos, ligue o cabo "
                                "e clique em Configurar tudo."), carga
        except Falha:
            pass
        return None, problema, None

    def ler_fila(self):
        while not self.fila.empty():
            tipo, valor, depois = self.fila.get()
            if tipo == "fim":
                self.ocupado = False
                self.andamento.stop()
                self.andamento.configure(mode="determinate", value=0)
                self.mostrar_captura()
                if depois:
                    self.after_idle(depois, valor)
                else:
                    self.anotar(valor)
            elif tipo == "ias":
                self.render_ias(valor)
            elif tipo == "github":
                self.render_github(valor)
            else:
                conectou = valor[0] if valor[0] != self.modo else None
                self.modo = valor[0]
                self.situacao.set(valor[1])
                self.sinal.configure(fg={None: v.VERMELHO, "wifi": v.AMARELO}.get(self.modo, v.VERDE))
                self.mostrar_bateria(valor[2])
                if conectou:
                    self.anotar("Tablet conectado pelo %s." % ("cabo" if conectou == "cabo" else "Wi-Fi"))
                    if conectou == "cabo" and self.auto.get():
                        self.rodar("Configurando o tablet", configurar_tudo)
                self.after(INTERVALO_MS, self.vigiar)
            self.habilitar()
        self.after(100, self.ler_fila)

    def mostrar_bateria(self, carga):
        if not carga:
            self.bateria.mostrar(None, "", False)
            return  # uma queda rápida da conexão não apaga o que já foi avisado
        texto = "%s · %s" % (carga["texto"], carga["detalhe"]) if carga.get("detalhe") else carga["texto"]
        self.bateria.mostrar(
            carga["nivel"], texto, carga["ligado"], carga.get("tensao", ""),
            carga.get("quente", False), carga.get("volts_hist"), carga.get("tendencia_v", 0),
        )
        antes = self.carga
        self.carga = carga
        if antes and antes["texto"] != carga["texto"] and "Bateria" not in (antes["texto"], carga["texto"]):
            self.anotar("Tablet: %s, bateria em %d%%." % (
                carga["texto"][0].lower() + carga["texto"][1:], carga["nivel"]))
        baixa = bool(carga.get("baixa"))
        if baixa and not self.avisou_baixa:
            self.anotar("ATENÇÃO: bateria do tablet em %d%%. Ligue o carregador na tomada." % carga["nivel"])
        self.avisou_baixa = baixa
        quente = bool(carga.get("quente"))
        if quente and not self.avisou_quente and carga.get("temp") is not None:
            self.anotar(("ATENÇÃO: bateria do tablet em %.1f °C." % carga["temp"]).replace(".", ","))
        self.avisou_quente = quente

    def mostrar_captura(self):
        if "previa" not in ultima_captura:
            return
        self.foto = tk.PhotoImage(master=self, data=ultima_captura.pop("previa"))
        self.previa.delete("all")
        self.previa.create_image(PREVIA[0] / 2, PREVIA[1] / 2, image=self.foto)
        self.previa.configure(cursor="hand2")
        self.legenda.configure(text="Capturada às %s. Clique na imagem para ampliar." % time.strftime("%H:%M:%S"))

    def abrir_captura(self, _):
        arquivo = ultima_captura.get("arquivo")
        if arquivo and arquivo.is_file():
            os.startfile(arquivo)

    def listar(self):
        return "Aplicativos instalados:\n" + ("\n".join("  " + a for a in self.apps()) or "  nenhum")

    def apps(self):
        return apps_instalados() if self.modo == "cabo" else sorted(wifi("apps").split())

    def escolher_apk(self):
        apk = filedialog.askopenfilename(title="Escolha o instalador", filetypes=[("Aplicativo Android", "*.apk")])
        if apk:
            self.rodar("Instalando " + pathlib.Path(apk).name, lambda: instalar(apk) if self.modo == "cabo"
                       else instalar_wifi(apk, self.modo == "completo"))

    def remover(self):
        self.rodar("Lendo os aplicativos", lambda: sorted(
            self.apps(), key=lambda a: a == PACOTE_PAINEL) or ["nenhum"], self.escolher_remocao)

    def escolher_remocao(self, apps):
        if apps == ["nenhum"]:
            self.anotar("Não há aplicativos para remover.")
            return
        pacote = v.Dialogo.perguntar(self, "Remover aplicativo", "Qual aplicativo você quer remover do tablet?",
                                     "Continuar", itens=apps)
        if not pacote:
            self.anotar("Nada foi removido.")
            return
        aviso = "Remover %s e os dados dele do tablet?" % pacote
        if pacote == PACOTE_PAINEL:
            aviso += " Sem ele, o painel e o controle pelo Wi-Fi param de funcionar."
        if not v.Dialogo.perguntar(self, "Remover aplicativo", aviso, "Remover", "perigo"):
            self.anotar("Nada foi removido.")
            return
        self.rodar("Removendo " + pacote, (
            lambda: confirmar(ajudante("remover", pacote))) if self.modo == "completo"
            else self.escolher(lambda: desinstalar(pacote), "remover", pacote))

    def reiniciar(self):
        if v.Dialogo.perguntar(self, "Reiniciar o tablet", "Reiniciar o tablet agora? Depois que ele ligar, "
                               "mantenha o cabo e clique em Configurar tudo.", "Reiniciar", "perigo"):
            self.rodar("Reiniciando o tablet", lambda: adb("reboot") and None)


class EditorBotoes(tk.Toplevel):
    """Cria, edita e remove os botoes personalizados, salvos em botoes.json."""

    def __init__(self, pai, ao_salvar):
        super().__init__(pai, bg=v.FUNDO, padx=22, pady=18)
        self.withdraw()
        self.title("Personalizar bot\u00f5es")
        self.resizable(False, False)
        self.transient(pai)
        self.ao_salvar = ao_salvar
        self.botoes = pnl.ler_botoes()
        self.editando = None

        corpo = tk.Frame(self, bg=v.FUNDO)
        corpo.pack(fill="both")
        esq = tk.Frame(corpo, bg=v.FUNDO)
        esq.pack(side="left", fill="y", padx=(0, 18))
        tk.Label(esq, text="Seus bot\u00f5es", bg=v.FUNDO, fg=v.APAGADO,
                 font=(v.LETRA + " Semibold", 10)).pack(anchor="w", pady=(0, 6))
        caixa = tk.Frame(esq, bg=v.CAMPO, padx=4, pady=4)
        caixa.pack(fill="both", expand=True)
        self.lista = tk.Listbox(caixa, height=8, width=20, bg=v.CAMPO, fg=v.TEXTO, font=(v.LETRA, 10),
                                bd=0, highlightthickness=0, activestyle="none", selectbackground=v.BOTAO_SOBRE,
                                selectforeground=v.TEXTO, exportselection=False)
        self.lista.pack(fill="both", expand=True)
        self.lista.bind("<<ListboxSelect>>", self.selecionar)
        v.Botao(esq, "Novo bot\u00e3o", self.novo, largura=150, fundo=v.FUNDO).pack(fill="x", pady=(8, 0))

        form = tk.Frame(corpo, bg=v.FUNDO)
        form.pack(side="left", fill="both")
        self.nome = self._campo(form, "Nome")
        tk.Label(form, text="Tipo", bg=v.FUNDO, fg=v.APAGADO, font=(v.LETRA, 10)).pack(anchor="w", pady=(10, 0))
        self.tipo = tk.StringVar(value="teclas")
        for val, rot in (("teclas", "Teclas de atalho"), ("app", "Abrir um aplicativo")):
            tk.Radiobutton(form, text=rot, value=val, variable=self.tipo, command=self.mudar_tipo,
                           bg=v.FUNDO, fg=v.TEXTO, selectcolor=v.CAMPO, activebackground=v.FUNDO,
                           activeforeground=v.TEXTO, font=(v.LETRA, 10), anchor="w",
                           highlightthickness=0, bd=0).pack(anchor="w")
        self.rotulo_valor = tk.Label(form, bg=v.FUNDO, fg=v.APAGADO, font=(v.LETRA, 10))
        self.rotulo_valor.pack(anchor="w", pady=(10, 2))
        linha_valor = tk.Frame(form, bg=v.FUNDO)
        linha_valor.pack(anchor="w", fill="x")
        self.valor = tk.Entry(linha_valor, width=26, bg=v.CAMPO, fg=v.TEXTO, insertbackground=v.TEXTO, bd=0,
                              highlightthickness=1, highlightbackground=v.BOTAO, highlightcolor=v.FOCO,
                              font=(v.LETRA, 10))
        self.valor.pack(side="left", ipady=5, ipadx=6)
        self.procurar = v.Botao(linha_valor, "Procurar", self.escolher_app, largura=110, fundo=v.FUNDO)
        self.dica = tk.Label(form, bg=v.FUNDO, fg=v.INATIVO, font=(v.LETRA, 9), justify="left", wraplength=300)
        self.dica.pack(anchor="w", pady=(6, 0))

        rodape = tk.Frame(self, bg=v.FUNDO)
        rodape.pack(fill="x", pady=(16, 0))
        v.Botao(rodape, "Fechar", self.destroy, largura=100, fundo=v.FUNDO).pack(side="right")
        v.Botao(rodape, "Salvar", self.salvar, tipo="principal", largura=120, fundo=v.FUNDO).pack(
            side="right", padx=8)
        self.botao_remover = v.Botao(rodape, "Remover", self.remover, tipo="perigo", largura=110, fundo=v.FUNDO)
        self.botao_remover.pack(side="left")

        self.recarregar_lista()
        self.novo()
        self.bind("<Escape>", lambda e: self.destroy())
        self.update_idletasks()
        x = pai.winfo_rootx() + (pai.winfo_width() - self.winfo_reqwidth()) // 2
        y = pai.winfo_rooty() + (pai.winfo_height() - self.winfo_reqheight()) // 3
        self.geometry("+%d+%d" % (max(x, 0), max(y, 0)))
        v.barra_escura(self)
        self.deiconify()
        self.grab_set()
        self.nome.focus_set()

    def _campo(self, pai, rotulo):
        tk.Label(pai, text=rotulo, bg=v.FUNDO, fg=v.APAGADO, font=(v.LETRA, 10)).pack(anchor="w")
        e = tk.Entry(pai, width=32, bg=v.CAMPO, fg=v.TEXTO, insertbackground=v.TEXTO, bd=0,
                     highlightthickness=1, highlightbackground=v.BOTAO, highlightcolor=v.FOCO, font=(v.LETRA, 10))
        e.pack(anchor="w", ipady=5, ipadx=6, pady=(2, 0))
        return e

    def mudar_tipo(self):
        if self.tipo.get() == "app":
            self.rotulo_valor.configure(text="Aplicativo, caminho ou endere\u00e7o")
            self.dica.configure(text="Ex.: notepad, C:\\Pasta\\app.exe ou https://site.com. "
                                     "Use Procurar para escolher um programa.")
            self.procurar.pack(side="left", padx=(8, 0))
        else:
            self.rotulo_valor.configure(text="Teclas, separadas por +")
            self.dica.configure(text="Ex.: ctrl+c, ctrl+shift+s, alt+tab, win+d, f5.")
            self.procurar.pack_forget()

    def escolher_app(self):
        caminho = filedialog.askopenfilename(parent=self, title="Escolha o programa",
                                             filetypes=[("Programas", "*.exe"), ("Todos os arquivos", "*.*")])
        if caminho:
            self.valor.delete(0, "end")
            self.valor.insert(0, caminho)

    def recarregar_lista(self):
        self.lista.delete(0, "end")
        for b in self.botoes:
            self.lista.insert("end", b["nome"])

    def novo(self):
        self.editando = None
        self.lista.selection_clear(0, "end")
        self.nome.delete(0, "end")
        self.valor.delete(0, "end")
        self.tipo.set("teclas")
        self.mudar_tipo()

    def selecionar(self, _=None):
        sel = self.lista.curselection()
        if not sel:
            return
        b = self.botoes[sel[0]]
        self.editando = b["id"]
        self.nome.delete(0, "end")
        self.nome.insert(0, b["nome"])
        self.tipo.set(b["tipo"])
        self.mudar_tipo()
        self.valor.delete(0, "end")
        self.valor.insert(0, b["valor"])

    def salvar(self):
        nome = self.nome.get().strip()
        valor = self.valor.get().strip()
        if not nome or not valor:
            v.Dialogo.perguntar(self, "Personalizar bot\u00f5es",
                                "Preencha o nome e as teclas ou o aplicativo.", "Entendi", tipo="normal")
            return
        if self.tipo.get() == "teclas" and pnl.codigos_combo(valor) is None:
            v.Dialogo.perguntar(self, "Personalizar bot\u00f5es",
                                "N\u00e3o reconheci essas teclas. Use nomes como ctrl, shift, alt, win, f5 "
                                "ou letras, separados por +.", "Entendi", tipo="normal")
            return
        dados = {"nome": nome, "tipo": self.tipo.get(), "valor": valor}
        if self.editando:
            for b in self.botoes:
                if b["id"] == self.editando:
                    b.update(dados)
                    break
        else:
            usados = {b["id"] for b in self.botoes}
            k = 1
            while ("cb-%d" % k) in usados:
                k += 1
            dados["id"] = "cb-%d" % k
            self.botoes.append(dados)
        self._gravar()
        self.recarregar_lista()
        self.novo()

    def remover(self):
        if not self.editando:
            return
        self.botoes = [b for b in self.botoes if b["id"] != self.editando]
        self._gravar()
        self.recarregar_lista()
        self.novo()

    def _gravar(self):
        pnl.ARQUIVO_BOTOES.write_text(json.dumps(self.botoes, ensure_ascii=False, indent=2), encoding="utf-8")
        self.ao_salvar()


if __name__ == "__main__":
    # separa o programa dos outros feitos em Python na barra de tarefas, com o próprio ícone
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("br.painel.controle")
    Janela().mainloop()
