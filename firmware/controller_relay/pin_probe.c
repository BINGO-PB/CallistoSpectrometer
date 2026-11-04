/*
 * firmware/controller_relay/pin_probe.c
 *
 * Firmware de sondagem de pinagem do controlador da unidade de calibração.
 * Aciona um pino digital por vez para identificar, por observação do LED/estalo
 * do relé, qual pino do ATmega328P chega a cada entrada do módulo de relés.
 *
 * NÃO é firmware de operação. Uso exclusivo em bancada, com as cargas
 * desconectadas dos contatos dos relés.
 *
 * Copyright (c) 2026 BINGO Collaboration
 * Last modified: 2026-10-27
 */

#include <stdbool.h>
#include <stdint.h>

#include <avr/io.h>
#include <avr/wdt.h>

#define BAUD_RATE  9600UL
#define UBRR_VALUE ((F_CPU / (16UL * BAUD_RATE)) - 1UL)

#define LINE_MAX   12U
#define DWELL_MS   1500U

/** Pino físico endereçável pela sonda. */
typedef struct {
    volatile uint8_t *ddr;
    volatile uint8_t *port;
    uint8_t bit;
    uint8_t number;
} probe_pin_t;

/* D2..D13 e A0..A5, na numeração do Arduino. D0/D1 ficam de fora porque são a
   USART ligada ao ATmega16U2 — usá-los como saída derruba o USB. */
static const probe_pin_t k_pins[] = {
    {&DDRD, &PORTD, PD2, 2},  {&DDRD, &PORTD, PD3, 3},  {&DDRD, &PORTD, PD4, 4},
    {&DDRD, &PORTD, PD5, 5},  {&DDRD, &PORTD, PD6, 6},  {&DDRD, &PORTD, PD7, 7},
    {&DDRB, &PORTB, PB0, 8},  {&DDRB, &PORTB, PB1, 9},  {&DDRB, &PORTB, PB2, 10},
    {&DDRB, &PORTB, PB3, 11}, {&DDRB, &PORTB, PB4, 12}, {&DDRB, &PORTB, PB5, 13},
    {&DDRC, &PORTC, PC0, 14}, {&DDRC, &PORTC, PC1, 15}, {&DDRC, &PORTC, PC2, 16},
    {&DDRC, &PORTC, PC3, 17}, {&DDRC, &PORTC, PC4, 18}, {&DDRC, &PORTC, PC5, 19},
};

#define PIN_COUNT (sizeof(k_pins) / sizeof(k_pins[0]))

static char s_line[LINE_MAX];
static uint8_t s_line_len;
static bool s_line_too_long;

/** Aplica nível em um pino da tabela (índice), configurando-o como saída. */
static void pin_write(uint8_t index, bool high)
{
    const probe_pin_t *pin = &k_pins[index];

    *pin->ddr |= (uint8_t)(1U << pin->bit);
    if (high) {
        *pin->port |= (uint8_t)(1U << pin->bit);
    } else {
        *pin->port &= (uint8_t)~(1U << pin->bit);
    }
}

/** Todos os pinos da sonda em nível baixo. */
static void pins_all_low(void)
{
    for (uint8_t i = 0U; i < PIN_COUNT; i++) {
        pin_write(i, false);
    }
}

/** Índice na tabela para um número de pino do Arduino, ou -1 se não sondável. */
static int16_t pin_index(uint8_t number)
{
    for (uint8_t i = 0U; i < PIN_COUNT; i++) {
        if (k_pins[i].number == number) {
            return (int16_t)i;
        }
    }
    return -1;
}

static void uart_init(void)
{
    UBRR0H = (uint8_t)(UBRR_VALUE >> 8);
    UBRR0L = (uint8_t)(UBRR_VALUE & 0xFFU);
    UCSR0C = (uint8_t)((1U << UCSZ01) | (1U << UCSZ00));
    UCSR0B = (uint8_t)((1U << RXEN0) | (1U << TXEN0));
}

static void uart_putc(char c)
{
    while ((UCSR0A & (1U << UDRE0)) == 0U) {
        /* espera */
    }
    UDR0 = (uint8_t)c;
}

static void uart_puts(const char *text)
{
    while (*text != '\0') {
        uart_putc(*text);
        text++;
    }
}

static void uart_put_uint(uint8_t value)
{
    if (value >= 10U) {
        uart_putc((char)('0' + (value / 10U)));
    }
    uart_putc((char)('0' + (value % 10U)));
}

static int16_t uart_getc(void)
{
    if ((UCSR0A & (1U << RXC0)) == 0U) {
        return -1;
    }
    return (int16_t)UDR0;
}

/** Espera aproximada sem usar timer: suficiente para a sonda visual. */
static void dwell(uint16_t milliseconds)
{
    for (uint16_t ms = 0U; ms < milliseconds; ms++) {
        wdt_reset();
        for (volatile uint16_t i = 0U; i < 1600U; i++) {
            /* ~1 ms a 16 MHz */
        }
    }
}

/** Aciona cada pino sondável em sequência, anunciando qual está ativo. */
static void sweep(void)
{
    for (uint8_t i = 0U; i < PIN_COUNT; i++) {
        uart_puts("DRIVE D");
        uart_put_uint(k_pins[i].number);
        uart_puts("\r\n");
        pin_write(i, true);
        dwell(DWELL_MS);
        pin_write(i, false);
        dwell(300U);
    }
    uart_puts("SWEEP DONE\r\n");
}

/** Reconhece "pN=0" e "pN=1", com N na numeração do Arduino (2..19). */
static bool parse_pin_command(const char *cmd, uint8_t *number, bool *high)
{
    uint8_t value = 0U;
    uint8_t pos = 1U;

    if ((cmd[0] != 'p') && (cmd[0] != 'P')) {
        return false;
    }
    if ((cmd[pos] < '0') || (cmd[pos] > '9')) {
        return false;
    }
    value = (uint8_t)(cmd[pos] - '0');
    pos++;

    if ((cmd[pos] >= '0') && (cmd[pos] <= '9')) {
        value = (uint8_t)((value * 10U) + (uint8_t)(cmd[pos] - '0'));
        pos++;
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

    *number = value;
    *high = (cmd[pos] == '1');
    return true;
}

static void handle_command(const char *cmd)
{
    uint8_t number;
    bool high;
    int16_t index;

    if (cmd[0] == '\0') {
        pins_all_low();
        uart_puts("OK init\r\n");
        return;
    }

    if (((cmd[0] == 's') || (cmd[0] == 'S')) && (cmd[1] == '\0')) {
        sweep();
        return;
    }

    if (((cmd[0] == 'o') || (cmd[0] == 'O')) && (cmd[1] == '\0')) {
        pins_all_low();
        uart_puts("OK all low\r\n");
        return;
    }

    if (!parse_pin_command(cmd, &number, &high)) {
        uart_puts("ERR\r\n");
        return;
    }

    index = pin_index(number);
    if (index < 0) {
        uart_puts("ERR pin\r\n");
        return;
    }

    pin_write((uint8_t)index, high);
    uart_puts("OK D");
    uart_put_uint(number);
    uart_putc('=');
    uart_putc(high ? '1' : '0');
    uart_puts("\r\n");
}

int main(void)
{
    MCUSR = 0U;
    wdt_disable();

    pins_all_low();
    uart_init();

    wdt_enable(WDTO_2S);

    uart_puts("PIN PROBE ready. 's' varre D2..A5, 'pN=1|0' aciona um pino.\r\n");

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
