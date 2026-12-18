"""Painel de monitoramento do PC para um tablet antigo (Galaxy Tab GT-P1000L).

Só usa a biblioteca padrão do Python. Mostra o estado do PC e as notificações de
alguns aplicativos, e tem botões de volume e mídia que só o tablet pode usar.

    python painel.py              -> só este PC acessa (http://127.0.0.1:8765)
    python painel.py --rede       -> aceita conexões da rede local (para o tablet)
    python painel.py --porta 9000 -> muda a porta
"""
import argparse
import ctypes
import csv
import hashlib
import hmac
import ipaddress
import json
import math
import os
import pathlib
import re
import secrets
import shutil
import sqlite3
import string
import struct
import subprocess
import threading
import time
import urllib.parse
import winreg
import xml.etree.ElementTree as ET
import zlib
from contextlib import closing
from ctypes import wintypes
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

INTERVALO = 2  # segundos entre leituras
REDE_LOCAL = "192.168.0.0/24"  # únicos aparelhos aceitos com --rede, além deste PC
# Só este PC e quem tem a chave usam os botões e veem as notificações. O IP não serve para
# isso: o tablet fica atrás de outro roteador e divide o mesmo endereço com outros aparelhos.
ARQUIVO_CHAVE = pathlib.Path(__file__).with_name("chave.txt")
ENVIOS = pathlib.Path(__file__).with_name("envios")  # APKs que o programa de controle manda ao tablet
ESPERA = 20  # segundos que o pedido do tablet aguarda por um comando
# começo do identificador do aplicativo no Windows -> nome mostrado no painel
APPS_AVISOS = [
    ("Claude_", "Claude"),
    ("Anysphere.Cursor", "Grok Build"),
    ("Google.Antigravity", "Antigravity"),
    ("com.google.antigravity", "Antigravity"),
]
# nome do processo no Windows (sem .exe, minúsculo; prefixo basta) -> nome mostrado no painel.
# "Grok Build" segue o apelido que o Cursor já tem nas notificações (APPS_AVISOS).
APPS_CONSUMO = [
    ("Claude", ("claude",)),
    ("Grok Build", ("cursor",)),
    ("Antigravity", ("antigravity",)),
    ("ChatGPT", ("chatgpt",)),
    ("Copilot", ("copilotapp",)),
]
USUARIO_GITHUB = "CGuia"
INTERVALO_GITHUB = 300  # segundos entre consultas ao GitHub
MAX_AVISOS = 8
BANCO_AVISOS = pathlib.Path(os.environ["LOCALAPPDATA"], "Microsoft/Windows/Notifications/wpndatabase.db")
# ação -> (código da tecla de mídia do Windows, quantas vezes apertar)
TECLAS = {
    "volume-menos": (0xAE, 2),
    "volume-mais": (0xAF, 2),
    "mudo": (0xAD, 1),
    "anterior": (0xB1, 1),
    "tocar": (0xB3, 1),
    "proxima": (0xB0, 1),
}
APK = pathlib.Path(__file__).with_name("painel.apk")  # aplicativo do tablet, gerado por app\\gerar.ps1
DRIVE_FIXED = 3
DIAS = ["segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo"]

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
kernel32.GetTickCount64.restype = ctypes.c_ulonglong
user32 = ctypes.WinDLL("user32")
user32.keybd_event.argtypes = [wintypes.BYTE, wintypes.BYTE, wintypes.DWORD, ctypes.c_size_t]
user32.LockWorkStation.restype = wintypes.BOOL
user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.SendMessageW.restype = ctypes.c_ssize_t
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel32.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
SEM_JANELA = 0x08000000  # CREATE_NO_WINDOW
NUCLEOS = os.cpu_count() or 1


class MemoryStatus(ctypes.Structure):
    _fields_ = [
        ("dwLength", wintypes.DWORD),
        ("dwMemoryLoad", wintypes.DWORD),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


def tempos_cpu():
    ocioso, nucleo, usuario = wintypes.FILETIME(), wintypes.FILETIME(), wintypes.FILETIME()
    if not kernel32.GetSystemTimes(ctypes.byref(ocioso), ctypes.byref(nucleo), ctypes.byref(usuario)):
        raise ctypes.WinError(ctypes.get_last_error())
    o, n, u = ((t.dwHighDateTime << 32) | t.dwLowDateTime for t in (ocioso, nucleo, usuario))
    return o, n + u  # o tempo de núcleo já inclui o ocioso


def uso_cpu(antes, depois):
    total = depois[1] - antes[1]
    if total <= 0:
        return 0
    return round(100 * (1 - (depois[0] - antes[0]) / total))


def memoria():
    m = MemoryStatus()
    m.dwLength = ctypes.sizeof(m)
    if not kernel32.GlobalMemoryStatusEx(ctypes.byref(m)):
        raise ctypes.WinError(ctypes.get_last_error())
    return {
        "uso": m.dwMemoryLoad,
        "usado_gb": round((m.ullTotalPhys - m.ullAvailPhys) / 2**30, 1),
        "total_gb": round(m.ullTotalPhys / 2**30, 1),
    }


def gpu():
    try:
        saida = subprocess.run(
            ["nvidia-smi",
             "--query-gpu=utilization.gpu,temperature.gpu,memory.used,memory.total",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=5, check=True,
            creationflags=subprocess.CREATE_NO_WINDOW,
        ).stdout
        uso, temp, usado, total = (int(v) for v in saida.splitlines()[0].split(","))
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return None
    return {"uso": uso, "temp": temp,
            "usado_gb": round(usado / 1024, 1), "total_gb": round(total / 1024, 1)}


def discos():
    lista = []
    for letra in string.ascii_uppercase:
        raiz = letra + ":\\"
        if kernel32.GetDriveTypeW(raiz) != DRIVE_FIXED:
            continue
        try:
            d = shutil.disk_usage(raiz)
        except OSError:
            continue
        lista.append({"nome": letra + ":", "uso": round(100 * d.used / d.total),
                      "livre_gb": round(d.free / 2**30)})
    return lista


def ler_chave():
    if not ARQUIVO_CHAVE.is_file():
        ARQUIVO_CHAVE.write_text(secrets.token_hex(16), encoding="ascii")
    return ARQUIVO_CHAVE.read_text(encoding="ascii").strip()


def duracao(minutos):
    minutos = int(round(minutos))
    return "%d min" % minutos if minutos < 60 else "%dh%02d" % divmod(minutos, 60)


TEMP_ALTA = 45.0  # °C


def ler_tensao(tensao):
    """"3730 375" (milivolts e décimos de grau) -> (volts, graus_c), ou None."""
    m = re.fullmatch(r"(\d{3,5}) (-?\d{1,4})", tensao or "")
    if not m or m.group(1) == "0":
        return None
    return int(m.group(1)) / 1000, int(m.group(2)) / 10


def tensao_texto(tensao):
    """"3730 375" (milivolts e décimos de grau, como o Android informa) -> "3,73 V · 37,5 °C"."""
    dados = ler_tensao(tensao)
    if not dados:
        return ""
    return ("%.2f V · %.1f °C" % dados).replace(".", ",")


HISTORICO_BATERIA = pathlib.Path(__file__).resolve().parent / "bateria.csv"


class Carga:
    """Bateria do tablet e a velocidade com que ela sobe ou desce.

    O Android 2.3 deste tablet não informa a corrente, e na tomada ele diz "descarregando" mesmo
    quando carrega. Por isso a velocidade sai do tempo que cada 1% leva para mudar.
    """

    MARCAS = 6
    MAX_TENSOES = 24
    PASSO_TENSAO = 30  # segundos entre pontos do gráfico curto de tensão

    def __init__(self):
        self.nivel = self.fonte = None
        self.situacao = self.direcao = 0
        self.marcas = []
        self.tensao = ""
        self.volts = self.temp = None
        self.tensoes = []

    def anotar(self, nivel, energia, tensao=None):
        dados = ler_tensao(tensao)
        if dados:
            self.volts, self.temp = dados
            self.tensao = ("%.2f V · %.1f °C" % dados).replace(".", ",")
            agora = time.monotonic()
            if not self.tensoes or agora - self.tensoes[-1][0] >= self.PASSO_TENSAO:
                self.tensoes = (self.tensoes + [(agora, self.volts)])[-self.MAX_TENSOES:]
        else:
            self.volts = self.temp = None
            self.tensao = ""
        if not re.fullmatch(r"\d{1,3}", nivel or ""):
            return
        nivel = int(nivel)
        m = re.fullmatch(r"(\d) (\d)", energia or "")
        fonte, situacao = (int(m.group(1)), int(m.group(2))) if m else (None, 0)
        if (nivel, fonte, situacao) != (self.nivel, self.fonte, self.situacao):
            self.registrar(nivel, fonte, situacao)
        if fonte != self.fonte:
            self.fonte, self.direcao, self.marcas, self.tensoes = fonte, 0, [], (
                [(time.monotonic(), self.volts)] if self.volts is not None else [])
        elif self.nivel is not None and nivel != self.nivel:
            direcao = 1 if nivel > self.nivel else -1
            if direcao != self.direcao:
                self.direcao, self.marcas = direcao, []
            self.marcas = (self.marcas + [(time.monotonic(), nivel)])[-self.MARCAS:]
        self.nivel, self.situacao = nivel, situacao

    def registrar(self, nivel, fonte, situacao):
        """Guarda cada mudança em bateria.csv, para comparar cargas e descargas depois."""
        try:
            novo = not HISTORICO_BATERIA.exists()
            with open(HISTORICO_BATERIA, "a", encoding="utf-8") as f:
                if novo:
                    f.write("data;nivel;fonte;situacao;volts;temp\n")
                f.write("%s;%d;%s;%d;%s;%s\n" % (
                    time.strftime("%Y-%m-%d %H:%M:%S"), nivel,
                    {0: "bateria", 1: "tomada", 2: "usb"}.get(fonte, "?"), situacao,
                    "" if self.volts is None else "%.3f" % self.volts,
                    "" if self.temp is None else "%.1f" % self.temp))
        except OSError as erro:
            print("Falha ao gravar o histórico da bateria:", erro, flush=True)

    def tendencia_volts(self):
        """1 (subindo), -1 (caindo) ou 0 (estável), comparando os pontos extremos recentes."""
        if len(self.tensoes) < 3:
            return 0
        diff = self.tensoes[-1][1] - self.tensoes[0][1]
        return 1 if diff >= 0.02 else -1 if diff <= -0.02 else 0

    def ritmo(self):
        """Minutos por 1%, medidos entre as últimas mudanças de nível, ou None."""
        if len(self.marcas) < 2:
            return None
        (t0, n0), (t1, n1) = self.marcas[0], self.marcas[-1]
        return (t1 - t0) / 60 / abs(n1 - n0)

    def resumo(self):
        if self.nivel is None:
            return None
        nivel, ritmo, detalhe = self.nivel, self.ritmo(), ""
        ligado = bool(self.fonte)
        if self.fonte is None:
            texto = "Bateria"
        elif not self.fonte:
            texto = "Na bateria"
            if ritmo and self.direcao < 0:
                detalhe = "Consumo: 1%% a cada %s, dura cerca de %s" % (duracao(ritmo), duracao(nivel * ritmo))
            else:
                detalhe = "medindo o consumo"
        elif self.situacao == 5 or nivel >= 100:
            texto = "Carga completa"
        elif self.direcao < 0:
            texto, detalhe = "Na tomada", "perdendo carga mesmo assim"
        elif self.direcao > 0 or self.situacao == 2:
            texto = "Carregando"
            if ritmo:
                velocidade = "lenta" if ritmo > 4.5 else "normal" if ritmo > 3 else "rápida"
                detalhe = "%s: 1%% a cada %s, cheia em %s" % (
                    velocidade.capitalize(), duracao(ritmo), duracao((100 - nivel) * ritmo))
            else:
                detalhe = "medindo a velocidade"
        else:
            texto, detalhe = "Na tomada", "medindo a velocidade"
        quente = self.temp is not None and self.temp >= TEMP_ALTA
        return {
            "nivel": nivel, "texto": texto, "detalhe": detalhe, "ligado": ligado,
            "tensao": self.tensao, "temp": self.temp, "quente": quente,
            "volts_hist": [round(v, 3) for _, v in self.tensoes],
            "tendencia_v": self.tendencia_volts(),
            "baixa": nivel <= 15 and not ligado,
        }


class CanalTablet:
    """Fila de comandos do programa de controle para o app do tablet, e as respostas dele."""

    def __init__(self):
        self.aviso = threading.Condition()
        self.fila = []
        self.resultados = {}
        self.ultimo_id = 0
        self.pedido = 0
        self.visto = 0.0
        self.bateria = None
        self.energia = None
        self.tensao = None
        self.instancia = 0
        self.captura = None
        self.carga = Carga()

    def online(self):
        return time.monotonic() - self.visto < ESPERA + 15 and self.visto > 0

    def enviar(self, acao, valor):
        with self.aviso:
            if not self.online():
                return None
            self.ultimo_id += 1
            self.fila.append({"id": self.ultimo_id, "acao": acao, "valor": valor})
            self.aviso.notify_all()
            return self.ultimo_id

    def esperar(self, bateria, resultado, instancia=0, energia=None, tensao=None):
        """Próximo comando, {} se não houver, ou None se quem pergunta já foi substituído."""
        with self.aviso:
            if instancia < self.instancia:
                return None
            self.instancia = instancia
            self.pedido += 1
            meu = self.pedido
            self.visto = time.monotonic()
            self.bateria = bateria
            self.energia = energia
            self.tensao = tensao
            self.carga.anotar(bateria, energia, tensao)
            numero, _, texto = resultado.partition(" ")
            if numero.isdigit():
                self.resultados[int(numero)] = texto
                self.resultados = dict(list(self.resultados.items())[-20:])
            self.aviso.notify_all()
            # um pedido mais novo significa que esta conexão foi abandonada pelo tablet
            self.aviso.wait_for(lambda: self.fila or self.pedido != meu, timeout=ESPERA)
            if self.pedido != meu:
                return {}
            self.visto = time.monotonic()
            return self.fila.pop(0) if self.fila else {}

    def estado(self, numero):
        with self.aviso:
            return {"online": self.online(), "bateria": self.bateria, "energia": self.energia,
                    "tensao": self.tensao,
                    "carga": self.carga.resumo(),
                    "resultado": self.resultados.get(numero)}


# "tablet" é o app; "ajudante" é o programa ligado pelo cabo, com as permissões do adb
canais = {"tablet": CanalTablet(), "ajudante": CanalTablet()}
MAX_CAPTURA = 8 * 2**20


def apertar(acao):
    tecla, vezes = TECLAS[acao]
    for _ in range(vezes):
        user32.keybd_event(tecla, 0, 1, 0)  # 1 = tecla estendida
        user32.keybd_event(tecla, 0, 3, 0)  # 3 = estendida + soltar


def atalho(*codigos):
    for c in codigos:
        user32.keybd_event(c, 0, 0, 0)
    for c in reversed(codigos):
        user32.keybd_event(c, 0, 2, 0)


ACOES = {
    "travar-pc": user32.LockWorkStation,
    "apagar-tela": lambda: user32.SendMessageW(0xFFFF, 0x0112, 0xF170, 2),
    "area-trabalho": lambda: atalho(0x5B, 0x44),  # Win + D
    "trocar-janela": lambda: atalho(0x12, 0x09),  # Alt + Tab
    "gerenciador": lambda: subprocess.Popen(["taskmgr.exe"], creationflags=SEM_JANELA),
    "github-pc": lambda: os.startfile("https://github.com/" + USUARIO_GITHUB),
}

# Botoes personalizados: o programa do PC grava aqui; o painel so le e executa.
ARQUIVO_BOTOES = pathlib.Path(__file__).with_name("botoes.json")
# nome digitado -> codigo virtual da tecla no Windows
TECLAS_VK = {
    "ctrl": 0x11, "control": 0x11, "controle": 0x11, "shift": 0x10, "alt": 0x12,
    "win": 0x5B, "windows": 0x5B, "super": 0x5B, "enter": 0x0D, "tab": 0x09,
    "esc": 0x1B, "escape": 0x1B, "space": 0x20, "espaco": 0x20, "barra-de-espaco": 0x20,
    "backspace": 0x08, "delete": 0x2E, "del": 0x2E, "insert": 0x2D, "home": 0x24, "end": 0x23,
    "pageup": 0x21, "pagedown": 0x22, "up": 0x26, "cima": 0x26, "down": 0x28, "baixo": 0x28,
    "left": 0x25, "esquerda": 0x25, "right": 0x27, "direita": 0x27,
    "print": 0x2C, "printscreen": 0x2C, "+": 0xBB, "-": 0xBD,
}


def _codigo_tecla(nome):
    nome = nome.strip().lower()
    if not nome:
        return None
    if nome in TECLAS_VK:
        return TECLAS_VK[nome]
    if len(nome) == 1 and nome.isalnum():
        return ord(nome.upper())
    m = re.fullmatch(r"f([1-9]|1[0-2])", nome)
    return 0x6F + int(m.group(1)) if m else None


def codigos_combo(texto):
    """'ctrl+shift+s' -> [0x11, 0x10, 0x53]; None se alguma tecla for desconhecida."""
    codigos = []
    for parte in str(texto).replace(" ", "").split("+"):
        c = _codigo_tecla(parte)
        if c is None:
            return None
        codigos.append(c)
    return codigos or None


def ler_botoes():
    """Botoes personalizados salvos pelo programa do PC. Lista vazia se faltar ou falhar."""
    try:
        dados = json.loads(ARQUIVO_BOTOES.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    limpos = []
    for b in dados if isinstance(dados, list) else []:
        if (isinstance(b, dict) and b.get("id") and b.get("nome")
                and b.get("tipo") in ("teclas", "app")):
            limpos.append({"id": str(b["id"]), "nome": str(b["nome"]),
                           "tipo": b["tipo"], "valor": str(b.get("valor", ""))})
    return limpos


def executar_botao(b):
    if b["tipo"] == "app":
        alvo = b["valor"].strip()
        if not alvo:
            return
        try:
            os.startfile(alvo)
        except OSError:
            subprocess.Popen(alvo, creationflags=SEM_JANELA, shell=True)
    else:
        codigos = codigos_combo(b["valor"])
        if codigos:
            atalho(*codigos)


def avisos_ligados():
    chave = r"Software\Microsoft\Windows\CurrentVersion\PushNotifications"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, chave) as k:
            return winreg.QueryValueEx(k, "ToastEnabled")[0] != 0
    except OSError:
        return True


def avisos(banco=BANCO_AVISOS):
    """Notificações recentes dos aplicativos escolhidos, lidas sem alterar o banco do Windows."""
    filtro = " or ".join("substr(h.PrimaryId, 1, %d) = ?" % len(p) for p, _ in APPS_AVISOS)
    sql = ("select h.PrimaryId, n.Payload, n.ArrivalTime from Notification n "
           "join NotificationHandler h on h.RecordId = n.HandlerId "
           "where n.Type = 'toast' and (" + filtro + ") order by n.ArrivalTime desc limit ?")
    try:
        with closing(sqlite3.connect(pathlib.Path(banco).as_uri() + "?mode=ro", uri=True, timeout=1)) as c:
            linhas = c.execute(sql, [p for p, _ in APPS_AVISOS] + [MAX_AVISOS]).fetchall()
    except sqlite3.Error as erro:
        print("Falha ao ler as notificações:", erro, flush=True)
        return []
    lista = []
    for app, xml, chegada in linhas:
        try:
            textos = [e.text.strip() for e in ET.fromstring(xml).iter()
                      if e.tag.split("}")[-1] == "text" and e.text and e.text.strip()]
        except ET.ParseError:
            textos = []
        nome = next(n for p, n in APPS_AVISOS if app.startswith(p))
        unix = chegada / 10**7 - 11644473600  # FILETIME -> segundos desde 1970
        lista.append({"app": nome, "hora": time.strftime("%d/%m %H:%M", time.localtime(unix)),
                      "texto": " - ".join(textos)[:140]})
    return lista


def coletar(antes, depois):
    agora = time.localtime()
    ligado = int(kernel32.GetTickCount64() // 60000)
    return {
        "hora": time.strftime("%H:%M", agora),
        "data": DIAS[agora.tm_wday] + time.strftime(", %d/%m/%Y", agora),
        "ligado": "%dh %02dmin" % divmod(ligado, 60),
        "cpu": uso_cpu(antes, depois),
        "ram": memoria(),
        "gpu": gpu(),
        "discos": discos(),
        "versao": VERSAO,
    }


# --- consumo de CPU e memória dos aplicativos de IA no PC ---
_proc_antes = {"t": 0.0, "pids": {}}


def _ticks_processo(pid):
    """Tempo de CPU (núcleo + usuário, em unidades de 100 ns) de um processo, ou None."""
    h = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return None
    try:
        cria, sai, nucleo, usuario = (wintypes.FILETIME() for _ in range(4))
        if not kernel32.GetProcessTimes(h, ctypes.byref(cria), ctypes.byref(sai),
                                        ctypes.byref(nucleo), ctypes.byref(usuario)):
            return None
        return sum((t.dwHighDateTime << 32) | t.dwLowDateTime for t in (nucleo, usuario))
    finally:
        kernel32.CloseHandle(h)


def _processos():
    """{nome base minúsculo: [(pid, memória em KB), ...]} de todos os processos."""
    saida = subprocess.run(["tasklist", "/fo", "csv", "/nh"], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", creationflags=SEM_JANELA).stdout
    tudo = {}
    for campos in csv.reader(saida.splitlines()):
        if len(campos) < 5:
            continue
        nome = campos[0].rsplit(".", 1)[0].lower()
        try:
            pid = int(campos[1])
        except ValueError:
            continue
        kb = int(re.sub(r"\D", "", campos[4]) or 0)
        tudo.setdefault(nome, []).append((pid, kb))
    return tudo


def consumo_ias():
    """Lista de {nome, cpu (% do total), ram_mb} dos apps de IA que estão rodando."""
    try:
        procs = _processos()
    except OSError:
        return []
    agora = time.monotonic()
    ticks_agora, grupos = {}, []
    for amigo, prefixos in APPS_CONSUMO:
        pids, ram = [], 0
        for nome, lista in procs.items():
            if any(nome.startswith(pre) for pre in prefixos):
                for pid, kb in lista:
                    pids.append(pid)
                    ram += kb
        if pids:
            for pid in pids:
                tk = _ticks_processo(pid)
                if tk is not None:
                    ticks_agora[pid] = tk
            grupos.append((amigo, pids, ram))
    dt = agora - _proc_antes["t"]
    antes = _proc_antes["pids"]
    lista = []
    for amigo, pids, ram in grupos:
        if _proc_antes["t"] and dt > 0:
            delta = sum(ticks_agora[p] - antes[p] for p in pids if p in antes and p in ticks_agora)
            cpu = max(0.0, delta * 1e-7 / dt / NUCLEOS * 100)
        else:
            cpu = 0.0
        lista.append({"nome": amigo, "cpu": round(cpu, 1), "ram_mb": round(ram / 1024)})
    _proc_antes["t"], _proc_antes["pids"] = agora, ticks_agora
    lista.sort(key=lambda x: x["cpu"], reverse=True)
    return lista


# --- consulta aos repositórios do GitHub, atualizada de tempos em tempos ---
github = {"repos": [], "erro": None, "atualizado": None}


def _gh(args, limite=60):
    return subprocess.run(["gh"] + args, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", creationflags=SEM_JANELA, timeout=limite)


def quando_relativo(iso):
    """ISO em UTC -> texto curto em português (agora, há 3 h, ontem, 14/12)."""
    try:
        quando = time.mktime(time.strptime(iso, "%Y-%m-%dT%H:%M:%SZ")) - time.timezone
    except (ValueError, TypeError):
        return ""
    seg = time.time() - quando
    if seg < 90:
        return "agora"
    if seg < 5400:
        return "há %d min" % round(seg / 60)
    if seg < 36 * 3600:
        return "há %d h" % round(seg / 3600)
    dias = round(seg / 86400)
    if dias == 1:
        return "ontem"
    if dias < 7:
        return "há %d dias" % dias
    return time.strftime("%d/%m", time.localtime(quando))


def coletar_github():
    r = _gh(["repo", "list", USUARIO_GITHUB, "--limit", "100", "--json", "name,pushedAt,visibility,url"])
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip().splitlines()[-1] if r.stderr.strip() else "gh falhou")
    repos = sorted(json.loads(r.stdout), key=lambda x: x["pushedAt"], reverse=True)
    contagem = {}
    pr = _gh(["search", "prs", "--owner", USUARIO_GITHUB, "--state", "open", "--json", "repository"])
    if pr.returncode == 0:
        for item in json.loads(pr.stdout):
            nome = item["repository"]["name"]
            contagem[nome] = contagem.get(nome, 0) + 1
    lista = []
    for rp in repos:
        autor = ""
        a = _gh(["api", "repos/%s/%s/commits?per_page=1" % (USUARIO_GITHUB, rp["name"]),
                 "--jq", ".[0].commit.author.name"], limite=20)
        if a.returncode == 0:
            autor = a.stdout.strip()[:24]
        lista.append({"nome": rp["name"], "quando": quando_relativo(rp["pushedAt"]),
                      "autor": autor, "privado": rp["visibility"] != "PUBLIC",
                      "prs": contagem.get(rp["name"], 0)})
    return lista


def laco_github():
    while True:
        try:
            github["repos"], github["erro"] = coletar_github(), None
        except Exception as erro:  # o painel segue sem o GitHub se o gh falhar
            github["erro"] = str(erro)[:120]
            print("Falha ao consultar o GitHub:", erro, flush=True)
        github["atualizado"] = time.strftime("%H:%M")
        time.sleep(INTERVALO_GITHUB)


estado = {"todos": b"{}", "tablet": b"{}"}


def laco_coleta():
    antes = tempos_cpu()
    while True:
        time.sleep(INTERVALO)
        try:
            depois = tempos_cpu()
            dados = coletar(antes, depois)
            estado["todos"] = json.dumps(dados).encode("ascii")
            with canais["tablet"].aviso:
                carga = canais["tablet"].carga.resumo() if canais["tablet"].online() else None
            dados.update(controle=True, avisos=avisos(), avisos_ligados=avisos_ligados(), tablet=carga,
                         ias=consumo_ias(), github=dict(github),
                         botoes=[{"id": b["id"], "nome": b["nome"]} for b in ler_botoes()])
            estado["tablet"] = json.dumps(dados).encode("ascii")
            antes = depois
        except Exception as erro:  # o painel continua no ar se uma leitura falhar
            print("Falha na leitura:", erro, flush=True)


# HTML em tabelas e JavaScript antigo de propósito: o navegador do Android 2.x não tem flexbox,
# grid, SVG, fetch, let/const nem arrow functions. Os medidores e ícones são desenhados em canvas.
# No tablet a página tem 683x400 pontos, e cada um vale 1,5 ponto da tela.
PAGINA = """<!DOCTYPE html>
<html lang="pt-BR"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, user-scalable=no">
<title>Painel do PC</title>
<link rel="apple-touch-icon-precomposed" href="/icone.png">
<link rel="icon" type="image/png" href="/icone.png">
<style>
*{-webkit-tap-highlight-color:rgba(0,0,0,0)}
body{margin:0;padding:6px 8px 0;background:#0e1116;color:#e8ebf0;font-family:sans-serif;overflow:hidden}
table{width:100%;border-collapse:separate;border-spacing:0;table-layout:fixed}
td{padding:0 4px;vertical-align:top}
#menu-btn{width:42px;padding-left:0}
#menu-btn canvas{width:30px;height:30px;margin-top:9px}
#hora{width:132px;font-size:42px;font-weight:bold;line-height:46px}
#bateria{width:248px;padding-top:4px;white-space:nowrap;overflow:hidden}
#pilha{float:left;width:38px;height:20px;margin:5px 9px 0 0;visibility:hidden}
#bnivel{font-size:20px;line-height:23px;font-weight:bold}
#bnivel small{font-size:13px;font-weight:normal;margin-left:6px}
#btexto,#btensao{font-size:11px;line-height:14px;color:#9aa4b5;overflow:hidden}
#btend{width:54px;height:14px;vertical-align:middle;margin-left:6px;display:none}
#lado{text-align:right;color:#9aa4b5;font-size:13px;line-height:19px;padding-top:5px}
#lado b{color:#e8ebf0;font-size:15px;font-weight:normal}
#sinal{display:inline-block;width:8px;height:8px;margin-right:6px;-webkit-border-radius:4px;border-radius:4px;background:#34c77b}
#fundo-menu{position:absolute;top:0;left:0;width:100%;height:100%;z-index:4;display:none}
#menu{position:absolute;top:54px;left:6px;z-index:5;display:none;min-width:200px;background:#1b212b;border:1px solid #2e3746;-webkit-border-radius:10px;border-radius:10px;overflow:hidden}
#menu .item{padding:12px 16px;font-size:15px;line-height:17px;color:#e8ebf0;border-bottom:1px solid #232933}
#menu .item.sel{color:#8fb7ff;background:#20283400}
.tela{display:none;height:330px;overflow:auto}
.tela.ativa{display:block}
.cartao{background:#171b22;border:1px solid #232933;-webkit-border-radius:10px;border-radius:10px}
.medidor{height:138px;text-align:center;position:relative;margin-top:4px}
.medidor canvas{width:96px;height:96px;margin-top:7px}
.medidor .valor{position:absolute;top:38px;left:0;width:100%;font-size:23px;line-height:34px;font-weight:bold}
.medidor .valor small{font-size:13px;color:#9aa4b5;font-weight:normal}
.medidor .nome{position:absolute;top:104px;left:0;width:100%;font-size:13px;line-height:15px;font-weight:bold}
.medidor .extra{position:absolute;top:119px;left:0;width:100%;font-size:11px;line-height:14px;color:#9aa4b5}
.disco{margin-top:7px;padding:5px 7px 7px;font-size:11px;line-height:15px;color:#9aa4b5;white-space:nowrap;overflow:hidden}
.disco b{color:#e8ebf0;font-size:12px;margin-right:2px}
.trilho{height:4px;margin-top:3px;background:#2a3240;-webkit-border-radius:2px;border-radius:2px}
.cheio{height:4px;-webkit-border-radius:2px;border-radius:2px}
#botoes{margin-top:2px}
.botao{height:50px;background:#232a35;border:1px solid #2e3746;-webkit-border-radius:10px;border-radius:10px;text-align:center;font-size:11px;line-height:13px;color:#c6cdd9}
.botao canvas{display:block;width:26px;height:26px;margin:5px auto 1px}
.botao.toque{background:#36425a}
.botao.ok{background:#1f5f40;border-color:#34c77b}
.botao.erro{background:#5c2a2a;border-color:#ff7b6b}
#avisos{margin:8px 2px 0;padding:6px 12px;font-size:14px;line-height:23px}
#avisos div{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
#avisos b{color:#8fb7ff}
#avisos span{color:#9aa4b5}
#ias{margin-top:6px;padding:6px 12px 8px}
#ias .tit{font-size:13px;font-weight:bold;color:#9aa4b5;margin:2px 0 6px}
#ias .linha{margin-bottom:7px}
#ias .nm{font-size:13px;font-weight:bold}
#ias .vl{float:right;font-size:12px;color:#9aa4b5}
#ias .vazio{font-size:13px;color:#9aa4b5;padding:4px 0}
#github{padding:2px 2px 8px}
.repos{table-layout:auto}
.repos td{padding:7px 6px;border-bottom:1px solid #1d232c;vertical-align:top}
.rn{font-size:14px;line-height:17px}
.rsub{font-size:11px;color:#9aa4b5;margin-top:2px}
.rq{font-size:12px;color:#9aa4b5;text-align:right;white-space:nowrap;width:70px}
.pr{color:#e0a63a;font-size:11px;margin-left:5px}
.rod{font-size:11px;color:#9aa4b5;padding:7px 6px 0}
.vazio{font-size:13px;color:#9aa4b5;padding:12px 6px}
</style></head><body>
<table><tr>
<td id="menu-btn"><canvas width="45" height="45"></canvas></td>
<td id="hora">--:--</td>
<td id="bateria"><canvas id="pilha" width="57" height="30"></canvas><div id="bnivel"></div><div id="btexto"></div><div id="btensao"></div></td>
<td id="lado"></td></tr></table>
<div id="fundo-menu"></div>
<div id="menu">
<div class="item sel" id="mi-inicio">Painel Inicial</div>
<div class="item" id="mi-controles">Controles</div>
<div class="item" id="mi-ias">Consumo das IAs</div>
<div class="item" id="mi-github">GitHub</div>
</div>
<div id="tela-inicio" class="tela ativa">
<div id="medidores"></div>
<div id="discos"></div>
<div id="avisos" class="cartao"></div>
</div>
<div id="tela-controles" class="tela">
<table id="botoes"><tr>
<td><div class="botao" id="volume-menos"><canvas width="39" height="39"></canvas>Vol &minus;</div></td>
<td><div class="botao" id="mudo"><canvas width="39" height="39"></canvas>Mudo</div></td>
<td><div class="botao" id="volume-mais"><canvas width="39" height="39"></canvas>Vol +</div></td>
<td><div class="botao" id="anterior"><canvas width="39" height="39"></canvas>Anterior</div></td>
<td><div class="botao" id="tocar"><canvas width="39" height="39"></canvas>Tocar/Pausar</div></td>
<td><div class="botao" id="proxima"><canvas width="39" height="39"></canvas>Pr&oacute;xima</div></td>
</tr></table>
<table id="botoes-pc" style="margin-top:8px"><tr>
<td><div class="botao" id="area-trabalho"><canvas width="39" height="39"></canvas>Desktop</div></td>
<td><div class="botao" id="trocar-janela"><canvas width="39" height="39"></canvas>Janelas</div></td>
<td><div class="botao" id="gerenciador"><canvas width="39" height="39"></canvas>Tarefas</div></td>
<td><div class="botao" id="github-pc"><canvas width="39" height="39"></canvas>GitHub</div></td>
<td><div class="botao" id="apagar-tela"><canvas width="39" height="39"></canvas>Apagar tela</div></td>
<td><div class="botao" id="travar-pc"><canvas width="39" height="39"></canvas>Travar PC</div></td>
</tr></table>
<div id="botoes-extra"></div>
</div>
<div id="tela-ias" class="tela">
<div id="ias" class="cartao"></div>
</div>
<div id="tela-github" class="tela">
<div id="github"></div>
</div>
<script>
var NOMES=['CPU','RAM','GPU','VRAM'],desenhado={},ultimo=null,versao=null,ultimoDados=null,telaAtual='inicio';
function el(id){return document.getElementById(id);}
function n(v){return String(v).replace('.',',');}
function limpo(s){return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');}
function cor(uso){return uso>=90?'#ff6b5b':(uso>=70?'#e0a63a':'#34c77b');}
var CHAVE=(location.hash.match(/chave=(\\w+)/)||[])[1]||'';

function apertar(b){
  var x=new XMLHttpRequest();
  x.onreadystatechange=function(){
    if(x.readyState!==4){return;}
    b.className='botao '+(x.status===200?'ok':'erro');
    setTimeout(function(){b.className='botao';},300);
  };
  x.open('POST','/acao/'+b.id,true);
  x.setRequestHeader('X-Painel','1');
  x.setRequestHeader('X-Chave',CHAVE);
  x.send('');
}

// ícones em uma área de 24x24
function alto(c){c.beginPath();c.moveTo(3,9);c.lineTo(7,9);c.lineTo(12,5);c.lineTo(12,19);c.lineTo(7,15);c.lineTo(3,15);c.closePath();c.fill();}
function onda(c,r){c.beginPath();c.arc(12,12,r,-0.8,0.8,false);c.stroke();}
function seta(c,x,lado){c.beginPath();c.moveTo(x,5);c.lineTo(x+lado*9,12);c.lineTo(x,19);c.closePath();c.fill();}
var ICONES={
  'volume-menos':function(c){alto(c);onda(c,4.5);},
  'volume-mais':function(c){alto(c);onda(c,4.5);onda(c,8.5);},
  'mudo':function(c){alto(c);c.beginPath();c.moveTo(15.5,9);c.lineTo(21,15);c.moveTo(21,9);c.lineTo(15.5,15);c.stroke();},
  'anterior':function(c){c.fillRect(4,5,2.5,14);seta(c,18.5,-1);},
  'proxima':function(c){c.fillRect(17.5,5,2.5,14);seta(c,5.5,1);},
  'tocar':function(c){seta(c,2.5,1);c.fillRect(14.5,5,2.8,14);c.fillRect(19.2,5,2.8,14);},
  'area-trabalho':function(c){c.strokeRect(3,5,18,12);c.beginPath();c.moveTo(8,20);c.lineTo(16,20);c.stroke();},
  'trocar-janela':function(c){c.strokeRect(3,7,12,11);c.strokeRect(9,4,12,11);},
  'gerenciador':function(c){c.beginPath();c.moveTo(3,13);c.lineTo(7,13);c.lineTo(10,6);c.lineTo(14,18);c.lineTo(17,11);c.lineTo(21,11);c.stroke();},
  'github-pc':function(c){c.beginPath();c.arc(7,6,2.2,0,Math.PI*2);c.arc(7,18,2.2,0,Math.PI*2);c.arc(17,10,2.2,0,Math.PI*2);c.fill();c.beginPath();c.moveTo(7,8);c.lineTo(7,16);c.moveTo(7,13);c.lineTo(17,12);c.stroke();},
  'apagar-tela':function(c){c.beginPath();c.arc(13,12,7,0.4,5.2,false);c.stroke();},
  'travar-pc':function(c){c.strokeRect(5,11,14,9);c.beginPath();c.arc(12,11,4,Math.PI,0,false);c.stroke();}
};
function prepararBotao(id){
  var b=el(id),c=b.getElementsByTagName('canvas')[0].getContext('2d');
  c.scale(39/24,39/24);
  c.fillStyle=c.strokeStyle='#e8ebf0';c.lineWidth=1.8;c.lineCap='round';
  ICONES[id](c);
  b.ontouchstart=function(){b.className='botao toque';};
  b.ontouchcancel=function(){b.className='botao';};
  b.onclick=function(){apertar(b);};
}

// menu hambúrguer
function prepararMenu(){
  var c=el('menu-btn').getElementsByTagName('canvas')[0].getContext('2d'),i,y=[8,15,22];
  c.scale(45/30,45/30);c.strokeStyle='#e8ebf0';c.lineWidth=2.4;c.lineCap='round';
  for(i=0;i<3;i++){c.beginPath();c.moveTo(6,y[i]);c.lineTo(24,y[i]);c.stroke();}
  el('menu-btn').onclick=function(){el('menu').style.display==='block'?fecharMenu():abrirMenu();};
  el('fundo-menu').onclick=fecharMenu;
  el('mi-inicio').onclick=function(){mostrarTela('inicio');};
  el('mi-controles').onclick=function(){mostrarTela('controles');};
  el('mi-ias').onclick=function(){mostrarTela('ias');};
  el('mi-github').onclick=function(){mostrarTela('github');};
}
function abrirMenu(){el('menu').style.display='block';el('fundo-menu').style.display='block';}
function fecharMenu(){el('menu').style.display='none';el('fundo-menu').style.display='none';}
function mostrarTela(nome){
  var t=['inicio','controles','ias','github'],i;
  telaAtual=nome;
  for(i=0;i<4;i++){
    el('tela-'+t[i]).className='tela'+(t[i]===nome?' ativa':'');
    el('mi-'+t[i]).className='item'+(t[i]===nome?' sel':'');
  }
  fecharMenu();
  if(nome==='inicio'){ultimo=null;desenhado={};}
  if(ultimoDados){mostrar(ultimoDados);}
}

function medidor(nome,uso){
  var tela=el('m'+nome),c;
  if(desenhado[nome]===uso){return;}
  desenhado[nome]=uso;
  c=tela.getContext('2d');
  c.clearRect(0,0,144,144);
  c.lineWidth=13;c.lineCap='round';
  c.strokeStyle='#2a3240';
  c.beginPath();c.arc(72,72,60,Math.PI*0.75,Math.PI*2.25,false);c.stroke();
  if(uso>0){
    c.strokeStyle=cor(uso);
    c.beginPath();c.arc(72,72,60,Math.PI*0.75,Math.PI*(0.75+1.5*Math.min(uso,100)/100),false);c.stroke();
  }
  el('v'+nome).innerHTML=uso+'<small>%</small>';
  el('v'+nome).style.color=uso>=90?'#ff6b5b':'#e8ebf0';
}
function criarMedidores(quantos){
  var h='<table><tr>',i;
  if(ultimo===quantos){return;}
  ultimo=quantos;desenhado={};
  for(i=0;i<quantos;i++){
    h+='<td><div class="cartao medidor"><canvas id="m'+NOMES[i]+'" width="144" height="144"></canvas><div class="valor" id="v'+NOMES[i]+
      '"></div><div class="nome">'+NOMES[i]+'</div><div class="extra" id="e'+NOMES[i]+'"></div></div></td>';
  }
  el('medidores').innerHTML=h+'</tr></table>';
}
function renderIAs(lista){
  var h='<div class="tit">Consumo das IAs no PC</div>',i,a;
  if(!lista||!lista.length){
    el('ias').innerHTML=h+'<div class="vazio">Nenhum app de IA em execu&ccedil;&atilde;o agora.</div>';return;
  }
  for(i=0;i<lista.length;i++){a=lista[i];
    h+='<div class="linha"><span class="nm">'+limpo(a.nome)+'</span><span class="vl">'+n(a.cpu)+'% CPU &middot; '+a.ram_mb+' MB</span>'+
       '<div class="trilho"><div class="cheio" style="width:'+Math.min(a.cpu,100)+'%;background:'+cor(a.cpu)+'"></div></div></div>';
  }
  el('ias').innerHTML=h;
}
function renderGitHub(g){
  var h,i,r;
  if(!g){el('github').innerHTML='<div class="vazio">Carregando&hellip;</div>';return;}
  if(g.erro||!g.repos){el('github').innerHTML='<div class="vazio">N&atilde;o foi poss&iacute;vel consultar o GitHub.</div>';return;}
  if(!g.repos.length){el('github').innerHTML='<div class="vazio">Nenhum reposit&oacute;rio.</div>';return;}
  h='<table class="repos">';
  for(i=0;i<g.repos.length;i++){r=g.repos[i];
    h+='<tr><td class="rn">'+(r.privado?'&#128274; ':'')+limpo(r.nome)+(r.prs?' <span class="pr">'+r.prs+' PR'+(r.prs>1?'s':'')+'</span>':'')+
       '<div class="rsub">'+(r.autor?limpo(r.autor):'&mdash;')+'</div></td><td class="rq">'+limpo(r.quando)+'</td></tr>';
  }
  h+='</table>';
  if(g.atualizado){h+='<div class="rod">Atualizado &agrave;s '+limpo(g.atualizado)+'</div>';}
  el('github').innerHTML=h;
}
var extraAssinatura=null;
function iconeExtra(cv){
  var c=cv.getContext('2d');
  c.scale(39/24,39/24);
  c.fillStyle=c.strokeStyle='#e8ebf0';c.lineWidth=1.8;c.lineCap='round';c.lineJoin='round';
  c.beginPath();c.moveTo(13,3);c.lineTo(6,13.5);c.lineTo(11,13.5);c.lineTo(10,21);c.lineTo(18,10);c.lineTo(13,10);c.closePath();c.fill();
}
function ligarExtra(b){b.ontouchstart=function(){b.className='botao toque';};b.ontouchcancel=function(){b.className='botao';};b.onclick=function(){apertar(b);};}
function renderBotoesExtra(lista){
  var alvo=el('botoes-extra'),ass,h,i,b;
  if(!lista||!lista.length){if(extraAssinatura!==''){alvo.innerHTML='';extraAssinatura='';}return;}
  ass='';for(i=0;i<lista.length;i++){ass+=lista[i].id+':'+lista[i].nome+'|';}
  if(ass===extraAssinatura){return;}
  extraAssinatura=ass;
  h='<table style="margin-top:8px"><tr>';
  for(i=0;i<lista.length;i++){
    if(i>0&&i%6===0){h+='</tr><tr>';}
    h+='<td><div class="botao" id="'+limpo(lista[i].id)+'"><canvas width="39" height="39"></canvas>'+limpo(lista[i].nome)+'</div></td>';
  }
  alvo.innerHTML=h+'</tr></table>';
  for(i=0;i<lista.length;i++){b=el(lista[i].id);iconeExtra(b.getElementsByTagName('canvas')[0]);ligarExtra(b);}
}
function mostrar(d){
  var h,i,k;
  ultimoDados=d;
  if(d.versao){
    if(versao===null){versao=d.versao;}
    else if(versao!==d.versao){location.reload();return;}
  }
  el('hora').innerHTML=d.hora;
  el('lado').innerHTML='<b>'+d.data+'</b><br><span id="sinal"></span><span id="texto">PC ligado h&aacute; '+d.ligado+'</span>';
  criarMedidores(d.gpu?4:2);
  medidor('CPU',d.cpu);
  medidor('RAM',d.ram.uso);el('eRAM').innerHTML=n(d.ram.usado_gb)+' de '+n(d.ram.total_gb)+' GB';
  if(d.gpu){
    medidor('GPU',d.gpu.uso);el('eGPU').innerHTML=d.gpu.temp+' &deg;C';
    medidor('VRAM',Math.round(100*d.gpu.usado_gb/d.gpu.total_gb));
    el('eVRAM').innerHTML=n(d.gpu.usado_gb)+' de '+n(d.gpu.total_gb)+' GB';
  }
  h='<table><tr>';
  for(i=0;i<d.discos.length;i++){
    k=d.discos[i];
    h+='<td><div class="cartao disco"><b>'+k.nome+' '+k.uso+'%</b>'+k.livre_gb+' GB livres<div class="trilho"><div class="cheio" style="width:'+
      k.uso+'%;background:'+cor(k.uso)+'"></div></div></div></td>';
  }
  el('discos').innerHTML=h+'</tr></table>';
  el('botoes').style.display=d.controle?'table':'none';
  el('botoes-pc').style.display=d.controle?'table':'none';
  h='';
  if(d.controle){
    if(!d.avisos_ligados){h='<div><span>Notifica&ccedil;&otilde;es desligadas no Windows</span></div>';}
    for(i=0;i<d.avisos.length;i++){
      h+='<div><b>'+limpo(d.avisos[i].app)+'</b> <span>'+limpo(d.avisos[i].hora)+'</span> '+limpo(d.avisos[i].texto)+'</div>';
    }
    if(!h){h='<div><span>Nenhuma notifica&ccedil;&atilde;o</span></div>';}
  }
  el('avisos').innerHTML=h;
  el('avisos').style.display=d.controle?'block':'none';
  renderIAs(d.controle?d.ias:null);
  renderGitHub(d.controle?d.github:null);
  renderBotoesExtra(d.controle?d.botoes:null);
  bateria(d.tablet);
}
// bateria do tablet: o PC repassa o que o app informa
function desenharTendencia(hist,tend){
  var g=el('btend'),c,i,mn,mx,sp,x,y;
  if(!g||!hist||hist.length<2){if(g){g.style.display='none';}return;}
  g.style.display='inline';
  c=g.getContext('2d');c.clearRect(0,0,81,21);
  mn=hist[0];mx=hist[0];
  for(i=1;i<hist.length;i++){if(hist[i]<mn){mn=hist[i];}if(hist[i]>mx){mx=hist[i];}}
  sp=mx-mn;if(sp<0.04){mn-=(0.04-sp)/2;sp=0.04;}
  c.strokeStyle=tend>0?'#34c77b':(tend<0?'#ff7b6b':'#9aa4b5');
  c.lineWidth=2;c.beginPath();
  for(i=0;i<hist.length;i++){
    x=2+(77*i/(hist.length-1));
    y=18-(15*(hist[i]-mn)/sp);
    if(i===0){c.moveTo(x,y);}else{c.lineTo(x,y);}
  }
  c.stroke();
}
function bateria(b){
  var t=el('pilha'),c,cor,seta,txt;
  if(!b){t.style.visibility='hidden';el('bnivel').innerHTML='';el('btexto').innerHTML='';el('btensao').innerHTML='';return;}
  cor=b.baixa?'#ff6b5b':(b.ligado?'#34c77b':'#e8ebf0');
  c=t.getContext('2d');c.clearRect(0,0,57,30);
  c.strokeStyle='#9aa4b5';c.lineWidth=2;c.strokeRect(2,3,46,24);
  c.fillStyle='#9aa4b5';c.fillRect(49,10,5,10);
  c.fillStyle=cor;c.fillRect(5,6,Math.max(2,Math.round(40*Math.min(b.nivel,100)/100)),18);
  if(b.ligado){
    c.beginPath();c.moveTo(29,4);c.lineTo(18,17);c.lineTo(25,17);c.lineTo(22,26);c.lineTo(33,13);c.lineTo(26,13);c.closePath();
    c.lineWidth=2.5;c.strokeStyle='#0e1116';c.stroke();c.fillStyle='#ffffff';c.fill();
  }
  t.style.visibility='visible';
  el('bnivel').innerHTML=b.nivel+'%<small>'+limpo(b.texto)+'</small>';
  el('bnivel').style.color=b.baixa?'#ff6b5b':'#e8ebf0';
  el('bnivel').getElementsByTagName('small')[0].style.color=b.baixa?'#ff6b5b':(b.ligado?'#34c77b':'#9aa4b5');
  el('btexto').innerHTML=limpo(b.detalhe);
  seta=b.tendencia_v>0?' &uarr;':(b.tendencia_v<0?' &darr;':(b.volts_hist&&b.volts_hist.length>=3?' &rarr;':''));
  txt=limpo(b.tensao||'')+seta+(b.quente?' &middot; Temp. alta!':'');
  el('btensao').style.color=b.quente?'#ff7b6b':'#9aa4b5';
  el('btensao').innerHTML=txt+'<canvas id="btend" width="81" height="21"></canvas>';
  desenharTendencia(b.volts_hist,b.tendencia_v);
}
function semConexao(){
  if(!el('sinal')){el('lado').innerHTML='<b>&nbsp;</b><br><span id="sinal"></span><span id="texto"></span>';}
  el('sinal').style.background='#ff7b6b';
  el('texto').innerHTML='Sem conex&atilde;o com o PC';
  el('texto').style.color='#ff7b6b';
}
function atualizar(){
  var x=new XMLHttpRequest(),fim=false,limite;
  function acabou(ok){
    if(fim){return;}
    fim=true;clearTimeout(limite);
    if(!ok){semConexao();}
    setTimeout(atualizar,2000);
  }
  x.onreadystatechange=function(){
    var d;
    if(x.readyState!==4){return;}
    try{
      d=JSON.parse(x.responseText);
      if(d.hora){mostrar(d);}
      acabou(x.status===200);
    }catch(e){acabou(false);}
  };
  limite=setTimeout(function(){x.abort();acabou(false);},8000);
  x.open('GET','/dados?t='+new Date().getTime(),true);
  x.setRequestHeader('X-Chave',CHAVE);
  x.send(null);
}
for(var id in ICONES){prepararBotao(id);}
prepararMenu();
atualizar();
</script></body></html>
""".encode("utf-8")
# a página aberta no tablet se recarrega sozinha quando o painel é atualizado
VERSAO = hashlib.sha256(PAGINA).hexdigest()[:12]


def criar_icone(lado=72):
    """PNG do atalho: um medidor como os do painel, em um quadrado escuro de cantos redondos."""
    amostras = 4
    centro, raio_canto, metade = 36, 15, 34

    def cor(x, y):
        # distância até a borda do quadrado arredondado; fora dele o ponto é transparente
        dx, dy = (max(abs(v - centro) - (metade - raio_canto), 0) for v in (x, y))
        if math.hypot(dx, dy) > raio_canto:
            return None
        distancia = math.hypot(x - centro, y - centro)
        volta = (math.degrees(math.atan2(y - centro, x - centro)) - 135) % 360  # 0 a 270 é o arco
        if abs(distancia - 20) <= 4 and volta <= 270:
            return (52, 199, 123) if volta <= 190 else (58, 67, 82)
        for grau, tinta in ((0, (52, 199, 123)), (270, (58, 67, 82))):  # pontas redondas do arco
            a = math.radians(135 + grau)
            if math.hypot(x - centro - 20 * math.cos(a), y - centro - 20 * math.sin(a)) <= 4:
                return tinta
        if distancia <= 6:
            return 232, 235, 240
        return 23, 27, 34

    linhas = bytearray()
    for y in range(lado):
        linhas.append(0)
        for x in range(lado):
            pontos = [cor((x + (i + 0.5) / amostras) * 72 / lado, (y + (j + 0.5) / amostras) * 72 / lado)
                      for i in range(amostras) for j in range(amostras)]
            cheios = [c for c in pontos if c]
            linhas += bytes([sum(c[k] for c in cheios) // len(cheios) for k in range(3)] if cheios else (0, 0, 0))
            linhas.append(255 * len(cheios) // len(pontos))

    def bloco(tipo, dados):
        return (struct.pack(">I", len(dados)) + tipo + dados
                + struct.pack(">I", zlib.crc32(tipo + dados)))

    return (b"\x89PNG\r\n\x1a\n" + bloco(b"IHDR", struct.pack(">IIBBBBB", lado, lado, 8, 6, 0, 0, 0))
            + bloco(b"IDAT", zlib.compress(bytes(linhas))) + bloco(b"IEND", b""))


ICONE = criar_icone()


class Painel(BaseHTTPRequestHandler):
    timeout = 15

    def ip_permitido(self):
        ip = ipaddress.ip_address(self.client_address[0])
        return ip.is_loopback or ip in ipaddress.ip_network(REDE_LOCAL)

    def host_permitido(self):
        # impede que um site aberto no PC alcance o painel por um nome de domínio próprio
        nome = self.headers.get("Host", "").rsplit(":", 1)[0]
        try:
            ipaddress.ip_address(nome)
        except ValueError:
            return nome == "localhost"
        return True

    def pode_controlar(self):
        return self.deste_pc() or self.tem_chave()

    def deste_pc(self):
        return ipaddress.ip_address(self.client_address[0]).is_loopback

    def tem_chave(self):
        return hmac.compare_digest(self.headers.get("X-Chave", "").encode(), ler_chave().encode())

    def do_POST(self):
        acao = self.path[len("/acao/"):] if self.path.startswith("/acao/") else None
        # um site comum não consegue enviar o cabeçalho X-Painel para este servidor
        if not (self.host_permitido() and self.pode_controlar() and self.headers.get("X-Painel") == "1"):
            self.responder(403, "text/plain; charset=utf-8", "Acesso negado".encode("utf-8"))
        elif self.path == "/ajudante/captura" and self.tem_chave():
            try:
                tamanho = int(self.headers.get("Content-Length", 0))
            except ValueError:
                self.responder(400, "text/plain", b"tamanho invalido")
                return
            if not 0 < tamanho <= MAX_CAPTURA:
                self.responder(413, "text/plain", b"tamanho invalido")
                return
            dados_captura = self.rfile.read(tamanho)
            with canais["ajudante"].aviso:
                canais["ajudante"].captura = dados_captura
            self.responder(200, "text/plain", b"ok")
        elif re.fullmatch(r"/(tablet|ajudante)/comando", self.path) and self.deste_pc():
            try:
                pedido = json.loads(self.rfile.read(min(int(self.headers.get("Content-Length", 0)), 4096)))
                numero = canais[self.path.split("/")[1]].enviar(str(pedido["acao"]), str(pedido.get("valor", "")))
            except (ValueError, KeyError, TypeError):
                self.responder(400, "text/plain", b"pedido invalido")
                return
            self.responder_json({"id": numero})
        elif acao in TECLAS:
            apertar(acao)
            self.responder(200, "text/plain", b"ok")
        elif acao in ACOES:
            ACOES[acao]()
            self.responder(200, "text/plain", b"ok")
        else:
            personalizado = next((b for b in ler_botoes() if b["id"] == acao), None)
            if personalizado:
                executar_botao(personalizado)
                self.responder(200, "text/plain", b"ok")
            else:
                self.responder(404, "text/plain; charset=utf-8", "Não encontrado".encode("utf-8"))

    def do_GET(self):
        if not (self.ip_permitido() and self.host_permitido()):
            self.responder(403, "text/plain; charset=utf-8", "Acesso negado".encode("utf-8"))
            return
        caminho = self.path.split("?")[0]
        if caminho == "/":
            print("Página aberta por", self.client_address[0], self.headers.get("User-Agent"), flush=True)
            self.responder(200, "text/html; charset=utf-8", PAGINA)
        elif re.fullmatch(r"/achar\?n=[0-9a-f]{32}", self.path):
            # o tablet procura o PC quando o IP muda; a resposta prova que temos a chave, sem mostrá-la
            texto = "%s %s" % (self.path[-32:], self.connection.getsockname()[0])
            prova = hmac.new(ler_chave().encode(), texto.encode(), hashlib.sha256).hexdigest()
            self.responder(200, "text/plain", prova.encode())
        elif caminho == "/icone.png":
            self.responder(200, "image/png", ICONE)
        elif caminho == "/painel.apk" and APK.is_file():
            print("APK baixado por", self.client_address[0], flush=True)
            self.responder(200, "application/vnd.android.package-archive", APK.read_bytes())
        elif re.fullmatch(r"/(tablet|ajudante)/esperar", caminho) and self.tem_chave():
            instancia = self.headers.get("X-Instancia", "0")
            comando = canais[caminho.split("/")[1]].esperar(
                self.headers.get("X-Bateria"), urllib.parse.unquote_plus(self.headers.get("X-Resultado", "")),
                int(instancia) if instancia.isdigit() else 0, self.headers.get("X-Energia"),
                self.headers.get("X-Tensao"))
            if comando is None:
                self.responder(410, "text/plain", b"substituido")
            else:
                self.responder_json(comando)
        elif caminho == "/ajudante/captura" and self.deste_pc():
            with canais["ajudante"].aviso:
                captura = canais["ajudante"].captura
                canais["ajudante"].captura = None
            if captura:
                self.responder(200, "application/gzip", captura)
            else:
                self.responder(404, "text/plain; charset=utf-8", "Não encontrado".encode("utf-8"))
        elif re.fullmatch(r"/(tablet|ajudante)/estado/\d+", caminho) and self.deste_pc():
            numero = caminho.rsplit("/", 1)[1]
            self.responder_json(canais[caminho.split("/")[1]].estado(int(numero)))
        elif re.fullmatch(r"/envio/[0-9a-f]{16}\.apk", caminho) and self.tem_chave() \
                and (ENVIOS / caminho.rsplit("/", 1)[1]).is_file():
            self.responder(200, "application/vnd.android.package-archive",
                           (ENVIOS / caminho.rsplit("/", 1)[1]).read_bytes())
        elif caminho == "/dados":
            self.responder(200, "application/json", estado["tablet" if self.pode_controlar() else "todos"])
        else:
            self.responder(404, "text/plain; charset=utf-8", "Não encontrado".encode("utf-8"))

    def responder(self, codigo, tipo, corpo):
        self.send_response(codigo)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(corpo)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(corpo)

    def responder_json(self, dados):
        self.responder(200, "application/json", json.dumps(dados).encode("ascii"))

    def log_message(self, *args):
        pass


def main():
    p = argparse.ArgumentParser(description="Painel do PC para o tablet")
    p.add_argument("--rede", action="store_true", help="aceitar conexões da rede local")
    p.add_argument("--porta", type=int, default=8765)
    a = p.parse_args()
    ler_chave()
    threading.Thread(target=laco_coleta, daemon=True).start()
    threading.Thread(target=laco_github, daemon=True).start()
    endereco = "0.0.0.0" if a.rede else "127.0.0.1"
    servidor = ThreadingHTTPServer((endereco, a.porta), Painel)
    print("Painel no ar em http://%s:%d" % (endereco, a.porta), flush=True)
    try:
        servidor.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
