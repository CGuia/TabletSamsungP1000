# Tablet Samsung P1000

Reaproveita um Samsung Galaxy Tab GT-P1000L (Android 2.3) como painel do PC com Windows, e controla o tablet a partir do PC.

![Programa de controle](controle/previa-programa.png)

## O que tem aqui

| Pasta | O que é |
|---|---|
| `painel/` | Servidor do painel (`painel.py`), feito só com a biblioteca padrão do Python. Mostra CPU, RAM, GPU, discos, notificações do Windows e a bateria do tablet, com botões de volume e mídia. `painel.apk` é o aplicativo do tablet já compilado. |
| `app/` | Código do aplicativo Android: mostra o painel em tela cheia, recebe comandos do PC pelo Wi-Fi, acha o PC sozinho quando o IP muda e roda o ajudante (teclas, captura de tela, instalação). |
| `controle/` | Programa do PC (`controle.py`, tkinter, tema escuro) para controlar o tablet pelo cabo ou pelo Wi-Fi. |
| `ControleTablet.bat` / `.ps1` | Abrem o programa de controle sem janela de terminal. |
| `Plan/MELHORIAS.md` | Melhorias planejadas. |

## Como usar

1. **Python 3.12** no Windows.
2. **ADB:** copie `adb.exe`, `AdbWinApi.dll` e `AdbWinUsbApi.dll` do [Android SDK Platform-Tools](https://developer.android.com/tools/releases/platform-tools) para `controle/adb/`. O programa usa a porta 5038 do adb.
3. **Driver USB da Samsung** instalado no PC, para o tablet aparecer pelo cabo.
4. Abra o painel: `python painel\painel.py --rede` (porta 8765). Para abrir junto com o Windows, rode `painel\iniciar-com-windows.ps1`. Na primeira vez, o painel cria `painel\chave.txt`, a chave que libera os botões e comandos. Ela não vai para o repositório.
5. No tablet, ative a **Depuração USB**, ligue o cabo e abra `ControleTablet.bat`. Clique em **Configurar tudo**: o programa instala o app, entrega a chave e liga o ajudante. Depois disso, os comandos funcionam pelo Wi-Fi.

Se o tablet reiniciar, o ajudante desliga: ligue o cabo e clique em **Configurar tudo** de novo.

## Compilar o aplicativo

`app\gerar.ps1` gera `painel\painel.apk` com o Android SDK (build-tools 35, plataforma android-35) e o JDK instalados no PC. A chave de assinatura `app\chave.keystore` fica fora do repositório. Guarde uma cópia: sem ela, o tablet não aceita atualizações do app, e seria preciso removê-lo e instalá-lo de novo.

## Observações

- Alguns valores estão fixos no código: o número de série do tablet (`SERIAL` em `controle.py`), o fuso `America/Fortaleza` e a rede `192.168.0.x`.
- No Android 2.3 deste tablet não há leitura de corrente de carga. A velocidade da carga é calculada pelo tempo que cada 1% leva.
