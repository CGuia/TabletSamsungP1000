"""Abre o painel sem janela. Usa python.exe porque o Firewall bloqueia o pythonw.exe."""
import pathlib
import subprocess
import sys

pasta = pathlib.Path(__file__).resolve().parent
with open(pasta / "painel.log", "w", encoding="utf-8") as registro:
    subprocess.Popen(
        [str(pathlib.Path(sys.executable).with_name("python.exe")), "-X", "utf8", str(pasta / "painel.py"), "--rede"],
        cwd=pasta, stdin=subprocess.DEVNULL, stdout=registro, stderr=registro,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
