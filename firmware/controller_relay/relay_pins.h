/*
 * firmware/controller_relay/relay_pins.h
 *
 * Mapeamento pino GPIO <-> relé do controlador da unidade de calibração (CuC).
 * Ponto único de configuração: alterar apenas aqui quando a pinagem física for
 * confirmada no Gate 3.
 *
 * Copyright (c) 2026 BINGO Collaboration
 * Last modified: 2026-10-27
 */

#ifndef RELAY_PINS_H
#define RELAY_PINS_H

#include <avr/io.h>

/*
 * Mapeamento confirmado por sondagem em bancada (2026-10-28).
 *
 * Relação medida (raw/led_map.json, raw/led_map_v2.json): a posição física P do
 * conjunto de relés é acionada por D(P+2) — D3 -> posição 1, D4 -> 2, ...
 * D14/A0 -> posição 12. Os 12 relés ocupam D3…D14; **D2 não é relé**.
 *
 * Por isso a tabela abaixo começa em D3: assim r1 do MOS-ctrl.pyw volta a ser a
 * posição 1 (CALLISTO), como na numeração K1..K4 do manual CalUandControl-V04.
 *
 * Os módulos são OMRON G2RL-14-E-CF 12 VDC com driver ULN2803L, três módulos de
 * quatro canais. Polaridade: ATIVA EM ALTO. Nível baixo = bobina desenergizada
 * = estado seguro.
 */
#define RELAY_COUNT 12

#define RELAY1_DDR  DDRD
#define RELAY1_PORT PORTD
#define RELAY1_BIT  PD3

#define RELAY2_DDR  DDRD
#define RELAY2_PORT PORTD
#define RELAY2_BIT  PD4

#define RELAY3_DDR  DDRD
#define RELAY3_PORT PORTD
#define RELAY3_BIT  PD5

#define RELAY4_DDR  DDRD
#define RELAY4_PORT PORTD
#define RELAY4_BIT  PD6

#define RELAY5_DDR  DDRD
#define RELAY5_PORT PORTD
#define RELAY5_BIT  PD7

#define RELAY6_DDR  DDRB
#define RELAY6_PORT PORTB
#define RELAY6_BIT  PB0

#define RELAY7_DDR  DDRB
#define RELAY7_PORT PORTB
#define RELAY7_BIT  PB1

#define RELAY8_DDR  DDRB
#define RELAY8_PORT PORTB
#define RELAY8_BIT  PB2

#define RELAY9_DDR  DDRB
#define RELAY9_PORT PORTB
#define RELAY9_BIT  PB3

#define RELAY10_DDR  DDRB
#define RELAY10_PORT PORTB
#define RELAY10_BIT  PB4

#define RELAY11_DDR  DDRB
#define RELAY11_PORT PORTB
#define RELAY11_BIT  PB5

#define RELAY12_DDR  DDRC
#define RELAY12_PORT PORTC
#define RELAY12_BIT  PC0

#endif /* RELAY_PINS_H */
