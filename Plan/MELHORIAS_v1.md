# Plano de Melhorias v1 — Painel e Controle do Tablet Samsung

> **Convenção**:
> - Os planos de melhorias são versionados em `Plan/MELHORIAS_vN.md`.
> - Para cada alteração implementada, registrar o **PR** (ou referência do commit), o **responsável pela mudança** e o status de **aprovação do usuário** (solicitada antes de encerrar/promover).
> - Quando todas as melhorias de uma versão estiverem implementadas e aprovadas, mover o arquivo para `Plan/Resolved/`.

Melhorias planejadas para o projeto `TabletSamsung`, por prioridade. Revisado em 17/12/2026, conferindo o código e o próprio tablet.

---

## Registro de Alterações / PRs

| Item | Descrição | PR / Ref | Responsável | Aprovação do usuário |
| :--- | :--- | :--- | :--- | :--- |
| Prioridade 1 | Carga unificada no PC, alerta ≥ 45 °C e tendência da tensão | Commit `912b91d` | Antigravity | Aprovado |
| Organização | Versionamento para `MELHORIAS_v1.md` e criação de `Plan/Resolved/` | [PR #1](https://github.com/CGuia/TabletSamsungP1000/pull/1) (`chore/plan-melhorias-v1`) | Antigravity | Aprovado |
| Funcionalidade | Menu no painel (Painel Inicial / Controles / GitHub) e consumo de CPU/RAM das IAs no PC | [PR #2](https://github.com/CGuia/TabletSamsungP1000/pull/2) (`claude/menu-painel-consumo-ias`) | Claude | Aprovado |
| Funcionalidade | Botões de atalho do PC na tela Controles (6 fixos + personalizáveis), engrenagem para criar botões por nome/teclas/aplicativo, e menu hambúrguer no programa do PC com as mesmas telas | [PR #3](https://github.com/CGuia/TabletSamsungP1000/pull/3) (`claude/botoes-pc-menu-engrenagem`) | Antigravity e Claude | Aguardando aprovação |

---

## Já feito

- **Bateria no painel do tablet e no programa do PC**: nível, se está na tomada ou no USB, aviso de bateria baixa, tensão e temperatura (`X-Tensao`, app versão 10).
- **Velocidade da carga**: a classe `Carga` (`painel/painel.py`) mede o tempo que cada 1% leva e mostra "1% a cada X min, cheia em Y". Faixas escolhidas para este tablet: lenta acima de 4,5 min por 1%, normal de 3 a 4,5 e rápida abaixo de 3.
- **Página que se atualiza sozinha**: o JSON leva `versao`, e a página do tablet se recarrega quando o painel muda.
- **Leitura do circuito de carga**: `diagnostico("energia")` no `Ajudante` lê `/sys/class/power_supply/`.
- **Velocidade de carga unificada no PC**: `controle/controle.py` agora usa `Carga` (`painel/painel.py`) tanto via cabo quanto via Wi-Fi, substituindo a regra antiga de 20 minutos do `Medidor`.
- **Aviso de temperatura alta**: alerta quando a bateria atinge 45,0 °C ou mais (`quente`), com destaque em vermelho no painel e no `Bateria` (`controle/visual.py`) e registro em Atividade (`controle/controle.py`).
- **Tendência da tensão**: histórico curto (`volts_hist`, até 24 pontos a cada 30 s) e indicador (`↑`/`↓`/`→` + minigráfico em `<canvas>` no painel e no `visual.py`).
- **Novos botões na tela Controles**: adicionados 6 atalhos do Windows (`area-trabalho`, `trocar-janela`, `gerenciador`, `github-pc`, `apagar-tela`, `travar-pc`) em `ACOES` (`painel/painel.py`) com ícones em `<canvas>` compatíveis com Android 2.x.

---

## 1. Bateria e carregamento (Prioridade 1) — concluído

- **O que o tablet informa**: o GT-P1000L (Android 2.3) não informa `current_now`/`batt_current` em `/sys/class/power_supply/`, apenas nível, tensão (`voltage_now`/`batt_vol`), temperatura (`batt_temp`), `charging_source`, `ac/online`, `usb/online` e `status`.
- Implementados os 3 itens planejados: cálculo de velocidade via `Carga` no `controle.py`, aviso de temperatura ≥ 45 °C e minigráfico de tendência da tensão no painel e no programa do PC.

---

## 2. Configurações fixas (*hardcoded*) — prioridade baixa

- Estão no código: `SERIAL`, `PORTA_ADB`, `PORTA_PAINEL` e `FUSO` (`controle/controle.py`) e `REDE_LOCAL` (`painel/painel.py`).
- O caminho do Python só é fixo em `painel/iniciar-com-windows.ps1`. `ControleTablet.bat` e `ControleTablet.ps1` procuram o `pythonw.exe` no PATH primeiro.
- Como é um tablet e um PC só, um `config.json` traz pouco ganho por enquanto. Passa a valer a pena se houver outro aparelho.

---

## 3. Robustez no servidor HTTP (`painel/painel.py`)

- Tratar `Content-Length` inválido em `POST /ajudante/captura`: hoje um valor que não é número gera exceção e derruba só aquela conexão. O risco é pequeno, porque a rota exige a chave.
- Descartar `canais["ajudante"].captura` depois de lida, ou marcar cada captura com um número, para não ler uma captura antiga por engano. Ocupa no máximo 8 MB.
- ~~Trava no dicionário `estado`~~: não é necessária. Cada valor é trocado inteiro de uma vez, e quem lê sempre recebe um valor completo.

---

## 4. Pasta `controle/capturas/` — prioridade baixa

- Hoje são 35 arquivos, somando 8,9 MB, a maioria de testes. Uma regra simples, como manter as últimas 50, resolve.

---

## 5. Testes automatizados

- Criar testes com `unittest` (sem dependências externas) para:
  - `cores_da_tela`, `girar` e `reduzir` (`controle/controle.py`);
  - `Carga`, `ler_tensao`, `tensao_texto`, `CanalTablet`, `uso_cpu` e as notificações de `avisos()` (`painel/painel.py`).

---

## 6. Limitações conhecidas

- **O ajudante desliga quando o tablet reinicia.** Para voltar, é preciso ligar o cabo e clicar em **Configurar tudo**. Sem root, não há como iniciá-lo sozinho.
- **As notificações do Windows no painel** ainda dependem de reiniciar o PC, para a mudança no registro valer.
- **A chave de assinatura (`app/chave.keystore`)** fica fora do repositório. Sem uma cópia dela, o tablet não aceita atualizações do app.
- **Carga lenta**: com a fonte de 5 V e 2 A, o tablet sobe 1% a cada 5 minutos e meio com a tela apagada. Trocar a fonte não mudou nada, e o cabo novo ainda não foi medido com a bateria baixa.
