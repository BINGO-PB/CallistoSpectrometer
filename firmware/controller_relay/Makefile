# firmware/controller_relay/Makefile
# Build do firmware de reposição do controlador da unidade de calibração (CuC).
# Copyright (c) 2026 BINGO Collaboration
# Last modified: 2026-10-27

MCU      = atmega328p
F_CPU    = 16000000UL
TARGET   = relay_controller
PROBE    = pin_probe

CC       = avr-gcc
OBJCOPY  = avr-objcopy
SIZE     = avr-size
AVRDUDE  = avrdude

CFLAGS   = -mmcu=$(MCU) -DF_CPU=$(F_CPU) -Os -std=c11 \
           -Wall -Wextra -Werror -ffunction-sections -fdata-sections
LDFLAGS  = -mmcu=$(MCU) -Wl,--gc-sections

# Porta e programador devem ser explícitos; nunca há valor padrão.
PORT     ?=
PROGRAMMER ?= arduino
BAUD     ?= 115200

.PHONY: all size clean flash backup probe probe-flash

all: $(TARGET).hex

$(TARGET).elf: relay_controller.c relay_pins.h
	$(CC) $(CFLAGS) $(LDFLAGS) -o $@ relay_controller.c

$(TARGET).hex: $(TARGET).elf
	$(OBJCOPY) -O ihex -R .eeprom $< $@
	@$(MAKE) --no-print-directory size

size: $(TARGET).elf
	$(SIZE) --mcu=$(MCU) --format=avr $<

flash: $(TARGET).hex
	@test -n "$(PORT)" || (echo "Defina PORT=/dev/serial/by-id/... antes de gravar" && exit 1)
	$(AVRDUDE) -c $(PROGRAMMER) -p $(MCU) -P $(PORT) -b $(BAUD) \
	  -U flash:w:$(TARGET).hex:i

backup:
	@test -n "$(PORT)" || (echo "Defina PORT=/dev/serial/by-id/... antes de ler" && exit 1)
	$(AVRDUDE) -c $(PROGRAMMER) -p $(MCU) -P $(PORT) -b $(BAUD) -v \
	  -U flash:r:backup_$$(date -u +%Y%m%dT%H%M%SZ).hex:i

clean:
	rm -f $(TARGET).elf $(TARGET).hex $(PROBE).elf $(PROBE).hex

# Sondagem de pinagem: aciona um pino por vez para identificar o mapeamento.
# Uso somente em bancada, com as cargas desconectadas dos contatos dos relés.
probe: $(PROBE).hex

$(PROBE).elf: pin_probe.c
	$(CC) $(CFLAGS) $(LDFLAGS) -o $@ pin_probe.c

$(PROBE).hex: $(PROBE).elf
	$(OBJCOPY) -O ihex -R .eeprom $< $@
	$(SIZE) --mcu=$(MCU) --format=avr $<

probe-flash: $(PROBE).hex
	@test -n "$(PORT)" || (echo "Defina PORT=/dev/serial/by-id/... antes de gravar" && exit 1)
	$(AVRDUDE) -c $(PROGRAMMER) -p $(MCU) -P $(PORT) -b $(BAUD) \
	  -U flash:w:$(PROBE).hex:i
