# Controlador da unidade de calibração (CuC) — firmware de reposição

Firmware em C puro (avr-libc) para o controlador de 4 relés da unidade de
calibração Callisto. Fala o protocolo do software oficial **MOS-ctrl.pyw**
(v2025-05-19), não o protocolo antigo `Tcold/Tsky` documentado em
`docs/configurations.md`.

## Por que existe

A placa recuperada (`/dev/ttyACM0`, Arduino Uno R3, ATmega328P) foi encontrada
executando um sketch de telemetria JSON (`INA_CASE`/INA3221/DHT11) a 115200, que
ignora comandos. A imagem original do controlador não existe mais no chip —
sobrou apenas rodata em `0x3D80-0x5957`. Evidência completa em
`../../rescue/evidence/20261027T171339Z/finding_firmware.md`.

## Protocolo (fonte: `MOS-ctrl.pyw`, `RelaisControl()`)

| Parâmetro | Valor |
|-----------|-------|
| Baud | 9600 |
| Formato | 8N1, sem handshake, sem fluxo |
| Terminador | `\r` (LF também é aceito) |
| Terminador de resposta | `\r\n` |

| Comando | Efeito |
|---------|--------|
| `\r` (vazio) | init: todos os relés desligados |
| `r1=1` … `r12=1` / `rN=0` | liga/desliga o relé N (D2…D13) |
| `s` | desliga todos |
| `v` | versão do firmware |
| `h` | ajuda |

Respostas: `OK rN=v`, `OK init`, `OK all off`, `ERR`. O `MOS-ctrl.pyw` usa apenas `r1…r4`,
que continuam com a semântica oficial (CALLISTO, LNA, fonte de ruído, calibração/antena).

Sequência que o software envia a cada 15 minutos: `r4=0` + `r3=0` (Tcold, 10 s),
`r3=1` (Thot, 10 s), depois `r4=1` + `r3=0` (antena) até o próximo ciclo.

## Pinagem — confirmada em bancada

`relay_pins.h` é o único ponto de configuração. Mapeamento medido em 2026-10-28 com
`pin_probe.c` e mapeamento de LED por comando: **12 relés em D3…D14**, relação
`posição P = D(P+2)`, **ativos em alto**. Ou seja `r1` = mod1-pos1 … `r12` = mod3-pos4.

**D2 não é relé** — os 12 canais ocupam D3…D14. D0/D1 são a USART do 16U2 e não são usados.

O que falta: identificar qual posição faz antena/calibração, fonte de ruído, atenuação e
alimentações. Ver `../../rescue/evidence/20261027T171339Z/pin_mapping_confirmed.md`.

## Build

```bash
sudo apt install avr-libc      # dependência ausente na máquina de origem
cd firmware/controller_relay
make            # gera relay_controller.hex e imprime o uso de memória
make clean
```

Fuses e bootloader **não** são alterados pelo build nem pelo comando de gravação.

## Gravação (somente após Gate 3 e Gate 4)

```bash
make backup PORT=/dev/serial/by-id/usb-Arduino_Srl_Arduino_Uno_55338343539351E0F110-if00
make flash  PORT=/dev/serial/by-id/usb-Arduino_Srl_Arduino_Uno_55338343539351E0F110-if00
```

`PORT` não tem valor padrão: sem ele o alvo falha de propósito.

## Teste de bancada (sem cargas)

```bash
python3 - <<'PY'
import serial, time
s = serial.Serial('/dev/ttyACM0', 9600, timeout=0.5)
time.sleep(0.3)
for cmd in (b'\r', b'v\r', b'r4=1\r', b'r4=0\r', b'r1=1\r', b'r1=0\r', b'x\r'):
    s.write(cmd)
    time.sleep(0.2)
    print(cmd, '->', s.read(120))
s.close()
PY
```

## Requisitos ainda em aberto

- [ ] Pinagem real dos 4 relés (Gate 3) medida e revisada.
- [ ] Tipo de acionamento confirmado (MOS-relay de nível contínuo × relé latching).
- [ ] Polaridade de K4 (calibração × antena) conferida no chicote.
- [ ] Ensaio isolado com cargas simuladas (Gate 4).
