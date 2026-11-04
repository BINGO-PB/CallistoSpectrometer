# Procedimento de mapeamento de pinagem — unidade de calibração

Gate 3 · Executar com a placa **desenergizada** · Nenhuma gravação nesta etapa

Este roteiro produz a evidência que falta para reconstruir o firmware: a relação entre
pinos do ATmega328P, drivers de relé, Peltier e sensores. Sem ele, qualquer firmware novo é
especulação.

## Limites de segurança

- **Nunca** medir continuidade com o circuito energizado, com USB conectado ou com o cabo
  D-sub de 25 pinos plugado no receptor.
- Não dessoldar, não cortar trilha, não alterar jumper. Medir apenas em pontos acessíveis
  (header, pinos do CI, pads).
- Se o conector de 25 pinos puder estar em níveis RS-232 (±12 V), tratar como energizado:
  medir tensão antes de tocar qualquer pino.
- Registrar tudo; sem registro não é evidência.

## Material

- Multímetro com continuidade/bip e escala de diodo
- Pontas finas; garra jacaré para GND
- Câmera (fotos frente/verso do PCB, com serigrafia legível)
- Este documento impresso ou em tela, para preencher a Tabela A

## 1. Preparação

1. Desligar a alimentação da unidade e desconectar USB e o cabo de 25 pinos.
2. Aguardar descarga dos capacitores (≥ 30 s).
3. Fotografar o PCB dos dois lados. Anotar referência/silkscreen da placa.
4. Ligar a garra de GND do multímetro ao GND da placa.
5. Confirmar 0 V entre VCC e GND antes de qualquer medição de continuidade.

## 2. Identificar o estágio de acionamento

| Item | O que procurar | Registro |
|------|----------------|----------|
| Driver de relé | ULN2803, ULN2003, transistores discretos, optoacoplador, shift register (74HC595) | referência + posição |
| Alimentação dos relés | 5 V / 12 V / 28 V; relé mecânico ou estado sólido | tensão nominal, medida da bobina |
| Tipo de relé | bobina com nível contínuo **ou** latching (pulso, 2 bobinas / 1 bobina com polaridade) | decisivo para o firmware |
| Proteção | diodo de roda-livre, RC, varistor | presença |
| Peltier | ponte H, relé duplo, MOSFET; pino de enable/PWM | referência |

> Um relé *latching* exige pulso (dezenas de ms) e o firmware precisa manter o estado em
> EEPROM/RAM; um relé de bobina simples exige nível mantido. Confundir os dois queima bobina
> ou deixa o contato indefinido. **Este é o item mais crítico da tabela.**

## 3. Mapear pino do MCU → driver

Com o multímetro em continuidade, a partir de cada entrada do driver (ou base do transistor):

1. Identificar o pino do ATmega328P correspondente (D2…D13, A0…A5).
2. Identificar qual relé (RY1…RY4) aquela entrada aciona: seguir a trilha até a bobina ou até
   o contato, ou identificar pela serigrafia `K1…K4`/`RY1…RY4`.
3. Repetir para Peltier (aquecer, resfriar, enable) e demais saídas.
4. Anotar também o **pino físico** do 328P (PD2, PB1…) quando legível.

## 4. Mapear sensores analógicos

| Sinal | Comando | O que medir |
|-------|---------|-------------|
| `U28` — tensão da fonte de ruído + relés | `U28` | divisor resistivo ligado a qual `A?`; relação do divisor (R1/R2) |
| `UR` — tensão de contato dos RF-relés | `UR` | qual `A?`; divisor; presença de filtro RC |
| `tcu` — temperatura da placa fria | `tcu` | qual `A?`; tipo de sensor (NTC/PT100/LM35) e curva |

Sem a curva do sensor de temperatura, `tcu`, `Tnom` e o controle `con0/con1` não podem ser
implementados com fidelidade.

## 5. Barramento de comunicação

- Confirmar se o link com o host é USB CDC do 16U2 (Uno) ou UART em pinos D0/D1.
- Confirmar se o conector de 25 pinos carrega **TTL 5 V** ou **RS-232**: medir tensão nos pinos
  com a unidade ligada e o cabo desconectado, sem tocar com as mãos.
- Registrar baud/paridade observados na documentação (`9600 8N1`, sem handshake).

## 6. Tabela A — preencher

| Função | Pino Arduino | Pino do 328P | Driver / componente | Tipo (nível/pulso) | Observação |
|--------|--------------|--------------|---------------------|--------------------|------------|
| RY1 (A1/A2 — antena/referência) | | | | | |
| RY2 (fonte de ruído) | | | | | |
| RY3 (+5 dB ENR / warm) | | | | | |
| RY4 (+15 dB ENR / hot) | | | | | |
| Peltier — aquecer | | | | | |
| Peltier — resfriar | | | | | |
| Peltier — enable/PWM | | | | | |
| ADC `U28` | | | | — | relação do divisor |
| ADC `UR` | | | | — | relação do divisor |
| ADC `tcu` | | | | — | tipo de sensor |
| UART host TX/RX | | | | — | 9600 8N1 |

Fotos: anexar `pcb_frente.jpg`, `pcb_verso.jpg` neste diretório, com SHA-256.

## 7. Critérios de aceite (Gate 3)

- [ ] Todos os campos da Tabela A preenchidos ou marcados `N/A` com motivo.
- [ ] Tipo de acionamento dos relés comprovado (nível × pulso) e documentado.
- [ ] Relação dos divisores de `U28` e `UR` calculada a partir dos valores medidos.
- [ ] Curva do sensor de `tcu` identificada, ou `tcu` explicitamente fora de escopo.
- [ ] Interface do conector de 25 pinos classificada (TTL × RS-232).
- [ ] Fotos e hashes anexados; revisor nomeado.

## 8. O que este procedimento não faz

- Não energiza a unidade, não aciona relé, não grava firmware.
- Não decide o firmware: apenas fornece a verdade de hardware que o Gate 3 exige.

---

## Anexo — folha de registro: contato do relé → pino do D25

Objetivo: identificar qual pino do conector de 25 pinos chega a cada contato. Já se sabe que
`r1…r12` ↔ `D2…D13` e que os relés são ativos em alto (`pin_mapping_confirmed.md`).

Regra: a cor do fio é **hipótese**, não prova — o chicote tem fios repetidos. A prova é
continuidade entre o parafuso do borne laranja e o pino do D25, com o D25 desconectado e a
unidade desenergizada.

Método: uma ponta fixa no parafuso, a outra percorrendo os pinos do D25 até bipar. Anotar o
pino e a cor.

| Relé | Pino MCU | `COM` (cor / pino D25) | `NO` (cor / pino D25) | `NC` (cor / pino D25) | Função observada |
|------|----------|------------------------|-----------------------|------------------------|------------------|
| RLY1 | D2  | 9 10 13 16 19 | 12  | 9 10 13 16 19  |  |
| RLY2 | D3  | 11 | 14 | 11  |  |
| RLY3 | D4  | 22 | 11 | - |  |
| RLY4 | D5  | 22 | 22 | 22 |  |
| RLY5 | D6  | 18 | 1 | 18 |  |
| RLY6 | D7  | 18 | 2 | - |  |
| RLY7 | D8  | 18 | 3 | - |  |
| RLY8 | D9  | 18 | 4 | - |  |
| RLY9 | D10 | 18 | 5 | - |  |
| RLY10 | D11 | 18  | 6 | - |  |
| RLY11 | D12 | 18 |  7| - |  |
| RLY12 | D13 | 18 |  8| - |  |

Funções esperadas (a distribuir entre os canais, conforme a CalU): seleção antena/calibração,
potência da fonte de ruído, atenuação (+5 dB / +15 dB), alimentação de CALLISTO, alimentação
de LNA2000.

Ao terminar, coluna "Função observada" preenchida por teste com carga supervisionado — não
por dedução da cor do fio.

