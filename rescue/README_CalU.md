# Calibration Unit (CalU) - D25 Serial Interface

## Resumo

Este diretório contém os arquivos necessários para restaurar e manter as funcionalidades da unidade de calibração (CalU) que se comunica via cabo serial D25 (RS-232) com o sistema Callisto.

## Arquivos Principais

### Hardware
- **CalUandControl-V04.pdf**: Documentação técnica completa da unidade de calibração
  - Especificações dos componentes
  - Schematics e diagramas de circuito
  - Tabela de parâmetros técnicos
  - Instruções de operação

### Firmware
- **CtrlRelais_V1.ino**: Sketch Arduino para o Arduino Micro
  - Controla relés RF via porta serial (9600 baud)
  - Gerencia cinco relés (K1-K5)
  - Implementa protocolo de comandos textual

## Protocolo Serial

### Conexão Física
- **Tipo**: RS-232 D25
- **Baudrate**: 9600 bps
- **Bits**: 8 data, 1 stop, sem paridade
- **Handshake**: Nenhum (DTR/RTS não usado)

### Comandos Disponíveis

| Comando | Relé | Descrição |
|---------|------|-----------|
| `ant\n` | K1 | Seleciona antena (referência fria) |
| `cal\n` | K2 | Injeta sinal de calibração |
| `hot\n` | K3 | Injeta carga quente (Texcess completo) |
| `warm\n` | K4 | Injeta carga morna (Texcess-6dB) |
| `ns-on\n` | K5 | Ativa fonte de ruído (mantém relay fechado) |
| `ns-off\n` | K5 | Desativa fonte de ruído (abre relay) |
| `-v\n` | - | Retorna versão do firmware |
| `-h\n` | - | Retorna ajuda com lista de comandos |

### Timing
- **Pulso de ativação dos relés K1-K4**: 50ms (delayMicroseconds(50000000))
- **Estabilização da fonte de ruído**: 50µs

## Integração com Callisto

O módulo Python `callisto.calibration_controller` fornece uma interface completa para controlar a unidade:

```python
from callisto.calibration_controller import CalibrationController, CalibrationSequence
from callisto.infrastructure.serial_backend import AsyncSerialBackend

# Setup
backend = AsyncSerialBackend(logger=my_logger)
backend.start("/dev/ttyUSB0", baudrate=9600)

controller = CalibrationController(
    write_callback=backend.write,
    read_callback=backend.read_char,
    logger=my_logger,
)

# Executar calibração
sequence = CalibrationSequence(controller, my_logger)
sequence.calibrate_with_hot_load(duration_sec=10.0)
```

## Ferramentas de Teste

### CLI Interativa
```bash
python -m callisto.calibration_cli /dev/ttyUSB0
```

Comandos disponíveis na CLI:
- `ant`, `cal`, `hot`, `warm` - Seleciona fonte
- `ns-on`, `ns-off` - Controla ruído
- `status` - Mostra estado
- `version` - Consulta firmware
- `calibrate-hot` - Executa sequência completa
- `help` - Lista de comandos

### Exemplo Python
```bash
python examples/calibration_unit_example.py /dev/ttyUSB0
```

### Testes Unitários
```bash
python -m pytest tests/test_calibration_controller.py -v
```

## Troubleshooting

### Porta não encontrada
```bash
# Linux: verificar permissões
ls -la /dev/ttyUSB0
sudo usermod -a -G dialout $USER

# Windows: verificar em Gerenciador de Dispositivos
```

### Sem resposta do Arduino
1. Verificar conexão D25
2. Testar com outro programa serial:
   ```bash
   screen /dev/ttyUSB0 9600
   # Type: -v
   # Enter
   ```
3. Verificar LED do Arduino (deve estar aceso)
4. Verificar alimentação da CalU (+15V)

### Relés não ativam
1. Verificar alimentação +15V e GND
2. Testar cada relé com CLI
3. Verificar continuidade com multímetro
4. Verificar conexões das antenas/cargas

## Histórico de Modificações

| Data | Descrição |
|------|-----------|
| 2026-11-13 | Restauração completa de funcionalidades |
|  | - Módulo Python `calibration_controller` |
|  | - CLI para teste manual |
|  | - Suite de 22 testes unitários |
|  | - Documentação técnica |
|  | - Exemplos de uso |

## Referências

- Documentação de hardware: `CalUandControl-V04.pdf`
- Firmware Arduino: `CtrlRelais_V1.ino`
- Guia de integração: `/docs/calibration_controller_guide.md`
- Código-fonte: `/src/callisto/calibration_controller.py`

## Apoio e Manutenção

Para problemas, dúvidas ou sugestões sobre a unidade de calibração:
1. Consultar documentação técnica em `CalUandControl-V04.pdf`
2. Verificar exemplos em `/examples/calibration_unit_example.py`
3. Consultar testes em `/tests/test_calibration_controller.py`
4. Revisar guia de integração em `/docs/calibration_controller_guide.md`

---
Copyright BINGO Collaboration, 2026
