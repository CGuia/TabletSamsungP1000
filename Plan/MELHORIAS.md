# Plano de Melhorias — Painel e Controle do Tablet Samsung

Melhorias planejadas para o projeto `TabletSamsung`, por prioridade. Revisado em 17/12/2026, conferindo o código e o próprio tablet.

---

## Já feito

- **Bateria no painel do tablet e no programa do PC**: nível, se está na tomada ou no USB, aviso de bateria baixa, tensão e temperatura (`X-Tensao`, app versão 10).
- **Velocidade da carga**: a classe `Carga` (`painel/painel.py`) mede o tempo que cada 1% leva e mostra "1% a cada X min, cheia em Y". Faixas escolhidas para este tablet: lenta acima de 4,5 min por 1%, normal de 3 a 4,5 e rápida abaixo de 3.
- **Página que se atualiza sozinha**: o JSON leva `versao`, e a página do tablet se recarrega quando o painel muda.
- **Leitura do circuito de carga**: `diagnostico("energia")` no `Ajudante` lê `/sys/class/power_supply/`.

---

## 1. Bateria e carregamento (Prioridade 1)

### O que o tablet informa
O GT-P1000L, com Android 2.3, **não informa a corrente de carga**: não há `current_now` nem `batt_current` em `/sys/class/power_supply/`. Ele informa nível, tensão (`voltage_now`/`batt_vol`), temperatura (`batt_temp`), `charging_source`, se está na tomada ou no USB (`ac/online`, `usb/online`) e `status`. Na tomada, `status` costuma dizer "Discharging" mesmo com o nível subindo, então não serve para saber se a carga entra.

### O que falta
1. **Usar no programa do PC o mesmo cálculo de velocidade do painel**: o `Medidor` (`controle/controle.py`) ainda usa a regra de 20 minutos sem mudar de nível. O ideal é reaproveitar a `Carga`.
2. **Aviso de temperatura**: registrar em Atividade e mostrar no painel quando a bateria passar de uns 45 °C.
3. **Tendência da tensão**: com a tela acesa na tomada, a tensão quase não sobe; com a tela apagada, sobe. Um gráfico curto da tensão ajudaria a ver se o carregador vence o consumo.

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
  - `ler_bateria`, `tensao_texto`, `Medidor`, `cores_da_tela`, `girar` e `reduzir` (`controle/controle.py`);
  - `Carga`, `CanalTablet`, `uso_cpu` e as notificações de `avisos()` (`painel/painel.py`).

---

## 6. Limitações conhecidas

- **O ajudante desliga quando o tablet reinicia.** Para voltar, é preciso ligar o cabo e clicar em **Configurar tudo**. Sem root, não há como iniciá-lo sozinho.
- **As notificações do Windows no painel** ainda dependem de reiniciar o PC, para a mudança no registro valer.
- **A chave de assinatura (`app/chave.keystore`)** fica fora do repositório. Sem uma cópia dela, o tablet não aceita atualizações do app.
- **Carga lenta**: com a fonte de 5 V e 2 A, o tablet sobe 1% a cada 5 minutos e meio com a tela apagada. Trocar a fonte não mudou nada, e o cabo novo ainda não foi medido com a bateria baixa.
