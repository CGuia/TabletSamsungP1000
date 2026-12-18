# Plano de Melhorias — Painel e Controle do Tablet Samsung

Este documento reúne as melhorias planejadas para o projeto `TabletSamsung`, ordenadas por prioridade.

---

## 1. Avaliação efetiva da bateria e do carregamento (Prioridade 1)

### Situação atual
- **App (`ComandoService.java`)**: lê apenas `EXTRA_LEVEL`, `EXTRA_PLUGGED` e `EXTRA_STATUS` via `Intent.ACTION_BATTERY_CHANGED`, enviando nível, fonte (`0/1/2`) e status (`2/5/...`) nos cabeçalhos `X-Bateria` e `X-Energia`.
- **Controle (`controle.py`)**: usa a classe `Medidor`, que tenta inferir se a carga está entrando apenas observando a variação percentual do nível em janelas de até **20 minutos** (`ESPERA = 20 * 60`), pois o tablet pode reportar *"descarregando"* mesmo conectado na tomada.
- **Ajudante (`Ajudante.java`)**: já possui `lerEnergia()` em `diagnostico("energia")`, que lê os arquivos de `/sys/class/power_supply/`, mas esses dados ainda não são usados na avaliação contínua da bateria.

### O que melhorar
1. **Ler métricas elétricas reais via `/sys/class/power_supply/`**:
   - Inspecionar os atributos disponíveis no GT-P1000L (como `voltage_now`/`batt_vol`, `current_now`/`batt_current`, `temp`, `health`, `charging_source`, `status`) usando o `Ajudante` (Wi-Fi) ou `adb shell` (cabo).
   - Expor um resumo leve (tensão em mV/V, corrente em mA, temperatura e estado real do carregador) junto ao ciclo de monitoramento, sem depender apenas da variação lenta do percentual (`%`).
2. **Calcular taxa real de carga/descarga e estimativa de tempo**:
   - Substituir ou complementar a heurística de 20 minutos do `Medidor` com a leitura de corrente/tensão e taxa real de variação (`%/hora`), distinguindo imediatamente entre:
     - Carregamento efetivo (corrente positiva / tensão subindo);
     - Carga insuficiente (ex.: USB de PC mantendo o consumo empatado ou perdendo carga);
     - Bateria estagnada ou superaquecida.
3. **Exibição clara na interface (`controle.py` e `painel.py`)**:
   - Mostrar no componente `Bateria` (`visual.py`) informações objetivas (ex.: tensão, temperatura e status real da carga) e registrar alertas no log de atividade quando o carregador não estiver suprindo o consumo da tela ligada.

---

## 2. Externalização de configurações fixas (*hardcoded*)

- Mover `SERIAL`, `PORTA_ADB`, `PORTA_PAINEL`, `FUSO` (`controle/controle.py`), `REDE_LOCAL` (`painel/painel.py`) e o caminho do Python (`ControleTablet.bat`, `ControleTablet.ps1`, `iniciar-com-windows.ps1`) para um arquivo de configuração único (ex.: `config.json` ou `.ini`), com valores padrão seguros.
- Permitir seleção de aparelho quando houver mais de um dispositivo conectado via ADB, em vez de depender exclusivamente do serial fixo.

---

## 3. Robustez no servidor HTTP (`painel/painel.py`)

- Proteger a conversão `int(self.headers.get("Content-Length", 0))` na rota `/ajudante/captura` com `try/except ValueError` (retornando `400 Bad Request` em cabeçalho inválido).
- Limpar `canais["ajudante"].captura` após a leitura em `GET /ajudante/captura` para não manter o último buffer indefinidamente em memória.
- Proteger leituras e escritas do dicionário compartilhado `estado` com `threading.Lock` explícito.

---

## 4. Gerenciamento automático da pasta `controle/capturas/`

- Adicionar política de retenção configurável (ex.: manter apenas as últimas *N* capturas ou apagar arquivos com mais de *X* dias) para evitar crescimento indefinido da pasta `capturas/`.

---

## 5. Testes automatizados

- Criar suíte de testes unitários com `unittest` (biblioteca padrão, mantendo zero dependências externas) cobrindo:
  - `ler_bateria`, `Medidor`, `cores_da_tela`, `girar` e `reduzir` (`controle/controle.py`);
  - `CanalTablet`, `uso_cpu` e parsing de notificações em `avisos()` (`painel/painel.py`).
