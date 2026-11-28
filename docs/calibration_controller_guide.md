# CalU (Calibration Unit) Controller D25 Serial Interface

## Visão Geral

Este módulo restaura as funcionalidades de controle da unidade de calibração (CalU) conectada via cabo serial D25 a um computador. A unidade é controlada por um Arduino Micro executando o firmware `CtrlRelais_V1.ino`, que gerencia relés RF e cargas térmicas para calibração de receptores de astronomia de rádio.

## Hardware Suportado

- **Calibration Unit (CalU)**: Componentes conforme especificado em `CalUandControl-V04.pdf` (material local em `rescue/`, fora do versionamento)
- **Controller (Arduino Micro)**: Firmware `CtrlRelais_V1.ino`
- **Interface**: Cabo serial D25 RS-232 (9600 baud, 8N1)

## Componentes do Sistema

### 1. Módulo Python: `callisto.calibration_controller`

Implementa controle programático da unidade de calibração com três classes principais:

#### `CalibrationCommand` (Enum)
Define os comandos suportados:
- `ANTENNA`: Muda para entrada de antena
- `CALIBRATION`: Injeta sinal de calibração
- `HOT_LOAD`: Injeta carga quente (Texcess completo)
- `WARM_LOAD`: Injeta carga morna (Texcess-6dB)
- `NOISE_ON`: Ativa fonte de ruído
- `NOISE_OFF`: Desativa fonte de ruído
- `VERSION`: Consulta versão do firmware
- `HELP`: Obtém texto de ajuda

#### `CalibrationController`
Classe principal para comunicação com a unidade via serial.

**Construtor:**
```python
from callisto.calibration_controller import CalibrationController

controller = CalibrationController(
    write_callback=serial_port.write,      # Função para enviar dados
    read_callback=serial_port.read_char,   # Função para ler caracteres
    logger=logging_function,               # Função para logging
)
```

**Métodos principais:**
```python
# Comandos de seleção de fonte
controller.select_antenna()        # Seleciona entrada de antena
controller.inject_calibration()    # Injeta sinal de calibração
controller.inject_hot_load()       # Injeta carga quente (Texcess)
controller.inject_warm_load()      # Injeta carga morna (Texcess-6dB)

# Controle da fonte de ruído
controller.enable_noise_source()   # Ativa fonte de ruído
controller.disable_noise_source()  # Desativa fonte de ruído
controller.is_noise_enabled()      # Consulta estado

# Consulta
controller.get_version()           # Consulta versão do firmware
controller.get_help()              # Obtém ajuda
```

#### `CalibrationSequence`
Orquestra sequências completas de calibração.

**Métodos:**
```python
from callisto.calibration_controller import CalibrationSequence

sequence = CalibrationSequence(controller, logger)

# Ciclo da especificação: Tcold na antena + Thot com a fonte de ruído
sequence.run_standard_cycle(cold_sec=10.0, hot_sec=10.0)

# Calibração com carga quente (relé K3)
sequence.calibrate_with_hot_load(duration_sec=10.0)

# Calibração com carga morna (relé K4)
sequence.calibrate_with_warm_load(duration_sec=10.0)
```

#### `callisto.infrastructure.sync_serial`
Transporte serial usado pelas ferramentas da CalU. Duas diferenças em relação ao
`serial.Serial` cru: espera o boot depois de abrir a porta (abrir a porta USB
reseta a placa) e mantém um transcrito de tudo o que foi trocado.

```python
from callisto.infrastructure.sync_serial import SyncSerialTransport

transport = SyncSerialTransport("/dev/serial/by-id/usb-...-if00", settle=2.0)
transport.open()
transport.send_line("ant")
print(transport.read_available(timeout=0.3))
transport.close()
```

### 2. Interface CLI: `callisto.calibration_cli`

Aplicação de linha de comando para teste e controle manual.

**Uso:**
```bash
# Listar portas, com o caminho persistente by-id
python -m callisto.calibration_cli --list

# Abrir a porta (prefira o caminho by-id)
python -m callisto.calibration_cli /dev/serial/by-id/usb-...-if00

# Com baudrate personalizado
python -m callisto.calibration_cli COM3 --baudrate 9600
```

**Comandos CLI:**
```
ant             - Muda para antena (referência fria)
cal             - Injeta sinal de calibração
hot             - Injeta carga quente (Texcess)
warm            - Injeta carga morna (Texcess-6dB)
ns-on           - Ativa fonte de ruído
ns-off          - Desativa fonte de ruído
status          - Mostra o estado rastreado pelo host
version         - Consulta a versão do firmware (-v)
firmware-help   - Lista os comandos do firmware (-h)
cycle           - Executa o ciclo Tcold/Thot padrão
raw <texto>     - Envia texto cru (bancada)
help            - Lista todos os comandos
quit            - Sai (devolve a unidade ao modo observação)
```

**Exemplo de sessão interativa:**
```bash
$ python -m callisto.calibration_cli /dev/serial/by-id/usb-...-if00
✓ /dev/serial/by-id/usb-...-if00 aberto em 9600 baud
  firmware: CtrlRelais_V1.ino, 2022-09-09/cm

> version
  CtrlRelais_V1.ino, 2022-09-09/cm

> cycle
ℹ Ciclo: 10.0 s de antena (Tcold) e 10.0 s de ruido (Thot)
ℹ Iniciando ciclo Tcold/Thot (10.0s/10.0s)
→ Sent calibration command: ant
ℹ Tcold: antena por 10.0 s
→ Sent calibration command: ns-on
ℹ Thot: fonte de ruido por 10.0 s
→ Sent calibration command: ns-off
→ Sent calibration command: ant
ℹ Ciclo concluido; unidade em observacao
✓ Ciclo concluido

> quit
ℹ Unidade devolvida ao modo observacao
✓ porta fechada
```

## Integração com o Daemon Callisto

O controlador pode ser integrado ao daemon Callisto para calibração automática:

```python
from callisto.calibration_controller import CalibrationController, CalibrationSequence
from callisto.infrastructure.serial_backend import AsyncSerialBackend

# Inicializar backend serial para CalU
calu_backend = AsyncSerialBackend(logger=logging_function)
if calu_backend.start(port="/dev/serial/by-id/usb-...-if00", baudrate=9600):
    # Criar controlador de calibração
    controller = CalibrationController(
        write_callback=calu_backend.write,
        read_callback=calu_backend.read_char,
        logger=logging_function,
    )

    # O backend assíncrono não implementa a espera de boot: confirme o link
    # antes de qualquer comando de relé e trate None como falha.
    if controller.get_version() is None:
        raise RuntimeError("CalU nao respondeu a -v")

    # Executar sequência de calibração
    sequence = CalibrationSequence(controller, logging_function)
    sequence.run_standard_cycle(cold_sec=10.0, hot_sec=10.0)

    # Verificar status
    if controller.is_noise_enabled():
        controller.disable_noise_source()
```

## Restauração de Funcionalidades

### Problema Original
A unidade de calibração estava sem controle programático devido à ausência de implementação do módulo de controle serial.

### Solução Implementada

1. **Módulo Python** (`callisto.application.calibration_controller`):
   - Implementa o protocolo de comandos do firmware Arduino
   - Gerencia estado da unidade (ruído ativado, fonte atual)
   - Oferece orquestração de sequências de calibração
   - Inclui tratamento de erros e logging

2. **Interface CLI** (`callisto.calibration_cli`):
   - Permite teste manual da unidade
   - Não requer daemon ou infraestrutura completa
   - Útil para debugging de hardware
   - Interface interativa amigável

3. **Testes Unitários** (`tests/test_calibration_controller.py`):
   - Validam serialização de comandos
   - Testam rastreamento de estado
   - Verificam tratamento de exceções
   - Cobrem sequências de calibração

## Protocolo Serial

### Especificações
- **Porta**: D25 RS-232
- **Baudrate**: 9600 bps
- **Bits de dados**: 8
- **Bits de parada**: 1
- **Paridade**: Nenhuma

### Comandos Suportados

| Comando | Descrição | Resposta |
|---------|-----------|----------|
| `ant\n` | Seleciona antena | Pulso em K1 |
| `cal\n` | Calibração | Pulso em K2 |
| `hot\n` | Carga quente | Pulso em K3 |
| `warm\n` | Carga morna | Pulso em K4 |
| `ns-on\n` | Ativa ruído | K5 permanece fechado |
| `ns-off\n` | Desativa ruído | K5 permanece aberto |
| `-v\n` | Versão | "CtrlRelais_V1.ino, ..." |
| `-h\n` | Ajuda | Lista de comandos |

### Timing

- **Pulso de ativação**: 50000000 µs = 50 s (mantém relé ativado)
- **Ruído fonte**: 50 µs para estabilização
- **Resposta**: Normalmente < 100 ms após envio do comando

## Verificação e Testes

### Teste básico de conectividade:
```bash
python -m callisto.calibration_cli /dev/ttyUSB0
> version
> quit
```

### Teste de hardware:
```bash
python -m callisto.calibration_cli /dev/ttyUSB0
> ns-on
> status
Noise source: ON
> ns-off
> status
Noise source: OFF
```

### Teste programático:
```bash
cd /home/lbarosi/code/callisto
python -m pytest tests/test_calibration_controller.py -v
```

## Histórico de Modificações

| Data | Descrição |
|------|-----------|
| 2026-11-13 | Restauração inicial de funcionalidades de CalU |
| | - Implementação de `CalibrationController` |
| | - Interface CLI para teste manual |
| | - Suite de testes unitários |
| | - Documentação completa |

## Troubleshooting

### Problema: "Port not found" ou "Permission denied"

**Solução Linux/macOS:**
```bash
# Verificar permissão da porta
ls -la /dev/ttyUSB0

# Dar permissão ao usuário (se necessário)
sudo usermod -a -G dialout $USER
# Logout e login novamente, ou:
newgrp dialout
```

**Solução Windows:**
- Verificar se a porta COM está correta no Gerenciador de Dispositivos
- Certifique-se de que nenhuma outra aplicação está usando a porta

### Problema: Nenhuma resposta dos comandos

1. Verificar conexão do cabo D25
2. Testar com outro terminal serial:
   ```bash
   screen /dev/ttyUSB0 9600
   # Digite: -v
   # Pressione Enter
   # Deve ver: CtrlRelais_V1.ino, ...
   ```
3. Verificar alimentação do Arduino (LED deve estar aceso)
4. Verificar se o firmware correto está carregado

### Problema: Relés não ativam

1. Verificar alimentação +15V da unidade CalU
2. Verificar conexões dos componentes
3. Testar cada relé individualmente com CLI
4. Usar multímetro para verificar continuidade dos contatos

## Referências

- `docs/calibration_quickstart.md` — guia rápido de uso da CLI.
- `docs/architecture.md` — camadas e fluxo de runtime.
- Documentação de hardware e firmware de referência (`CalUandControl-V04.pdf`,
  `CtrlRelais_V1.ino`): material local em `rescue/`, não versionado.
- Exemplos: `examples/calibration_unit_example.py` e
  `tests/test_calibration_controller.py`.

## Licença

Copyright BINGO Collaboration, 2026
Todos os direitos reservados.
