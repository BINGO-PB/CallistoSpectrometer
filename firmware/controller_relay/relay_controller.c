/*
 * firmware/controller_relay/relay_controller.c
 *
 * Firmware de reposição do controlador da unidade de calibração Callisto (CuC).
 * Implementa o protocolo do software oficial MOS-ctrl.pyw: 9600 8N1, sem
 * handshake, comandos "rN=0" / "rN=1" terminados em CR.
 *
 * Copyright (c) 2026 BINGO Collaboration
 * Last modified: 2026-10-27
 */

#include <stdbool.h>
#include <stdint.h>

#include <avr/io.h>
#include <avr/wdt.h>

#include "relay_pins.h"

#define VERSION_STRING "CuC relay controller 1.3 (avr-libc, ATmega328P, 12 ch D3-D14)"

#define BAUD_RATE  9600UL
#define UBRR_VALUE ((F_CPU / (16UL * BAUD_RATE)) - 1UL)

#define LINE_MAX 12U

/** Descrição de uma saída de relé: registrador de direção, de saída e bit. */
typedef struct {
    volatile uint8_t *ddr;
    volatile uint8_t *port;
    uint8_t bit;
} relay_pin_t;

static const relay_pin_t k_relays[RELAY_COUNT] = {
    {&RELAY1_DDR, &RELAY1_PORT, RELAY1_BIT},
    {&RELAY2_DDR, &RELAY2_PORT, RELAY2_BIT},
    {&RELAY3_DDR, &RELAY3_PORT, RELAY3_BIT},
    {&RELAY4_DDR, &RELAY4_PORT, RELAY4_BIT},
    {&RELAY5_DDR, &RELAY5_PORT, RELAY5_BIT},
    {&RELAY6_DDR, &RELAY6_PORT, RELAY6_BIT},
    {&RELAY7_DDR, &RELAY7_PORT, RELAY7_BIT},
    {&RELAY8_DDR, &RELAY8_PORT, RELAY8_BIT},
    {&RELAY9_DDR, &RELAY9_PORT, RELAY9_BIT},
    {&RELAY10_DDR, &RELAY10_PORT, RELAY10_BIT},
    {&RELAY11_DDR, &RELAY11_PORT, RELAY11_BIT},
    {&RELAY12_DDR, &RELAY12_PORT, RELAY12_BIT},
};

static char s_line[LINE_MAX];
static uint8_t s_line_len;
static bool s_line_too_long;

/** Configura o pino como saída e aplica o nível pedido (true = acionado). */
static void relay_write(uint8_t index, bool on)
{
    const relay_pin_t *relay = &k_relays[index];

    *relay->ddr |= (uint8_t)(1U << relay->bit);
    if (on) {
        *relay->port |= (uint8_t)(1U << relay->bit);
    } else {
        *relay->port &= (uint8_t)~(1U << relay->bit);
    }
}

/** Estado seguro de partida: todos os relés desenergizados. */
static void relays_all_off(void)
{
    for (uint8_t i = 0U; i < RELAY_COUNT; i++) {
        relay_write(i, false);
    }
}

/** Inicializa a USART0 em 9600 8N1, somente RX e TX, sem interrupções. */
static void uart_init(void)
{
    UBRR0H = (uint8_t)(UBRR_VALUE >> 8);
    UBRR0L = (uint8_t)(UBRR_VALUE & 0xFFU);
    UCSR0C = (uint8_t)((1U << UCSZ01) | (1U << UCSZ00));
    UCSR0B = (uint8_t)((1U << RXEN0) | (1U << TXEN0));
}

/** Envia um caractere, bloqueando até o registrador de dados esvaziar. */
static void uart_putc(char c)
{
    while ((UCSR0A & (1U << UDRE0)) == 0U) {
        /* espera */
    }
    UDR0 = (uint8_t)c;
}

/** Envia uma cadeia de caracteres terminada em NUL. */
static void uart_puts(const char *text)
{
    while (*text != '\0') {
        uart_putc(*text);
        text++;
    }
}

/** Retorna o caractere recebido ou -1 quando a fila está vazia (não bloqueia). */
static int16_t uart_getc(void)
{
    if ((UCSR0A & (1U << RXC0)) == 0U) {
        return -1;
    }
    return (int16_t)UDR0;
}

/** Ecoa "OK rN=v" para o comando aceito. */
static void uart_put_uint(uint8_t value)
{
    if (value >= 10U) {
        uart_putc((char)('0' + (value / 10U)));
    }
    uart_putc((char)('0' + (value % 10U)));
}

/** Ecoa "OK rN=v" para o comando aceito. */
static void uart_echo_ok(uint8_t index, bool on)
{
    uart_puts("OK r");
    uart_put_uint((uint8_t)(index + 1U));
    uart_putc('=');
    uart_putc(on ? '1' : '0');
    uart_puts("\r\n");
}

/**
 * Reconhece "rN=0" ou "rN=1", com N de 1 a RELAY_COUNT (um ou dois digitos).
 * Qualquer variação é rejeitada para não acionar relé por engano.
 */
static bool parse_relay_command(const char *cmd, uint8_t *index, bool *on)
{
    uint8_t pos = 1U;
    uint16_t number = 0U;

    if ((cmd[0] != 'r') && (cmd[0] != 'R')) {
        return false;
    }
    if ((cmd[pos] < '0') || (cmd[pos] > '9')) {
        return false;
    }
    number = (uint16_t)(cmd[pos] - '0');
    pos++;

    if ((cmd[pos] >= '0') && (cmd[pos] <= '9')) {
        number = (uint16_t)((number * 10U) + (uint16_t)(cmd[pos] - '0'));
        pos++;
    }

    if ((number < 1U) || (number > RELAY_COUNT)) {
        return false;
    }
    if (cmd[pos] != '=') {
        return false;
    }
    pos++;
    if ((cmd[pos] != '0') && (cmd[pos] != '1')) {
        return false;
    }
    if (cmd[pos + 1U] != '\0') {
        return false;
    }

    *index = (uint8_t)(number - 1U);
    *on = (cmd[pos] == '1');
    return true;
}

/** Trata um comando completo, sem o terminador CR/LF. */
static void handle_command(const char *cmd)
{
    uint8_t index;
    bool on;

    /* CR isolado equivale ao "Init" enviado por MOS-ctrl.pyw no start. */
    if (cmd[0] == '\0') {
        relays_all_off();
        uart_puts("OK init\r\n");
        return;
    }

    if (((cmd[0] == 'v') || (cmd[0] == 'V')) && (cmd[1] == '\0')) {
        uart_puts(VERSION_STRING "\r\n");
        return;
    }

    if (((cmd[0] == 'h') || (cmd[0] == 'H')) && (cmd[1] == '\0')) {
        uart_puts("r1..r12=0|1 individual relay (active high)\r\n"
                  "s=all off, v=version, h=help\r\n");
        return;
    }

    if (((cmd[0] == 's') || (cmd[0] == 'S')) && (cmd[1] == '\0')) {
        relays_all_off();
        uart_puts("OK all off\r\n");
        return;
    }

    if (parse_relay_command(cmd, &index, &on)) {
        relay_write(index, on);
        uart_echo_ok(index, on);
        return;
    }

    uart_puts("ERR\r\n");
}

int main(void)
{
    /* Limpa o flag de reset por watchdog e desarma o WDT antes de reconfigurar. */
    MCUSR = 0U;
    wdt_disable();

    relays_all_off();
    uart_init();

    wdt_enable(WDTO_2S);

    for (;;) {
        wdt_reset();

        int16_t c = uart_getc();
        while (c >= 0) {
            if ((c == '\r') || (c == '\n')) {
                if (!s_line_too_long) {
                    s_line[s_line_len] = '\0';
                    handle_command(s_line);
                } else {
                    uart_puts("ERR\r\n");
                }
                s_line_len = 0U;
                s_line_too_long = false;
            } else if (s_line_len + 1U < LINE_MAX) {
                s_line[s_line_len] = (char)c;
                s_line_len++;
            } else {
                s_line_too_long = true;
            }

            c = uart_getc();
        }
    }
}
