# Checklist de gates

Preencher um bloco por gate. Um gate só é `GO` quando **todos** os critérios
têm evidência referenciada e há aprovação nominal. Sem aprovação: `NO-GO`.

Convenções: `N/A` exige motivo; referência = arquivo/linha dentro de
`rescue/evidence/<data>/`; aprovador deve ser uma pessoa nomeada.

---

## Gate 0 — Preparação e autorização

| Critério | Evidência | OK? |
|----------|-----------|-----|
| Operador e revisor designados | | |
| Janela de manutenção definida | | |
| Estado seguro das cargas definido | | |
| Plano de retorno/rollback acordado | | |
| Diretório de evidência criado, permissões restritas | | |

Decisão: `GO / NO-GO`  Aprovador: `___________`  Data: `___________`
Riscos/observações:

---

## Gate 1 — Identificação de tty e placa

| Critério | Evidência | OK? |
|----------|-----------|-----|
| Todos os tty enumerados com VID:PID, serial e caminho físico | | |
| Função de cada porta confirmada (Callisto × calibração) | | |
| Nome persistente definido (`by-id`/`by-path`) | | |
| Estabilidade verificada após reconexão/reboot | | |
| Placa/MCU/bootloader identificados por evidência física | | |
| Sondagem passiva (se feita) registrada com baud e respostas | | |

Decisão: `GO / NO-GO`  Aprovador: `___________`  Data: `___________`
Observações:

---

## Gate 2 — Backup e condição de retorno

| Critério | Evidência | OK? |
|----------|-----------|-----|
| Dump de flash lido e verificado (tamanho, formato, SHA-256) | | |
| Dump de EEPROM lido separadamente e verificado | | |
| Leitura repetida consistente | | |
| Fuses/lock bits/bootloader registrados sem alteração | | |
| Cópias em armazenamento aprovado, acesso restrito | | |
| Originais de engenharia reversa preservados com hash | | |

Decisão: `GO / NO-GO`  Aprovador: `___________`  Data: `___________`
Observações (ou exceção formal documentada):

---

## Gate 3 — Revisão do firmware candidato

| Critério | Evidência | OK? |
|----------|-----------|-----|
| Disassembly/strings e HEX original × corrigido comparados | | |
| MCU/alvo de compilação definidos e confirmados | | |
| Fonte de verdade única escolhida e versionada (SHA-256) | | |
| Matriz de requisitos (comandos, baud, handshake) conferida | | |
| Pinagem, níveis e estados seguros revisados por 2 pessoas | | |
| Inconsistências do plano resolvidas | | |

Decisão: `GO / NO-GO`  Aprovador: `___________`  Data: `___________`
Observações:

---

## Gate 4 — Ensaio isolado em bancada

| Critério | Evidência | OK? |
|----------|-----------|-----|
| Ensaio sem carga de RF/Peltier/fonte de ruído | | |
| Boot estável em ≥ 3 ciclos | | |
| Saídas seguras em reset/boot/comando inválido/perda de link | | |
| Comandos não energizantes validados | | |
| Saídas individuais validadas com carga simulada | | |
| Rollback demonstrado em bancada | | |

Decisão: `GO / NO-GO`  Aprovador: `___________`  Data: `___________`
Observações:
