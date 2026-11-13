"""
QUICK START - Unidade de Calibração (CalU) D25 Serial Interface
================================================================

Este guia fornece instruções rápidas para começar a usar o controle
da unidade de calibração CalU via interface serial D25.
"""

# 1. VERIFICAR CONEXÃO
# ====================

# No terminal:
$ ls -la /dev/ttyUSB0          # Verificar se porta existe
$ python -m callisto.calibration_cli /dev/ttyUSB0


# 2. TESTE RÁPIDO COM CLI
# =======================

# Abrir interface interativa:
$ python -m callisto.calibration_cli /dev/ttyUSB0

# Dentro da CLI:
> version                    # Consultar versão do firmware
> ns-on                      # Ativar fonte de ruído
> status                     # Ver estado
> ns-off                     # Desativar fonte de ruído
> calibrate-hot              # Executar calibração completa
> quit                       # Sair

# Esperado:
# ✓ Connected to /dev/ttyUSB0 at 9600 baud
# ✓ Disconnected


# 3. USAR EM CÓDIGO PYTHON
# =========================

from callisto.calibration_controller import (
    CalibrationController,
    CalibrationSequence,
)
import serial

# Abrir porta serial
port = serial.Serial("/dev/ttyUSB0", baudrate=9600, timeout=0.1)

def my_logger(level, msg, extra):
    prefixes = {0: "✗", 1: "ℹ", 2: "→"}
    print(f"{prefixes[level]} {msg}" if extra is None else f"{prefixes[level]} {msg % extra}")

# Criar controlador
controller = CalibrationController(
    write_callback=lambda data: port.write(data.encode()),
    read_callback=lambda timeout: chr(b[0]) if (b := port.read(1)) else None,
    logger=my_logger,
)

# Usar
controller.select_antenna()
controller.inject_hot_load()
controller.enable_noise_source()
controller.disable_noise_source()

# Executar sequência de calibração
sequence = CalibrationSequence(controller, my_logger)
sequence.calibrate_with_hot_load(duration_sec=10.0)

# Limpar
port.close()


# 4. COMANDOS DISPONÍVEIS
# =======================

Seleção de Fonte:
  - select_antenna()         # Antena (referência fria)
  - inject_calibration()     # Sinal de calibração
  - inject_hot_load()        # Carga quente (Texcess completo)
  - inject_warm_load()       # Carga morna (Texcess-6dB)

Controle de Ruído:
  - enable_noise_source()    # Ativar fonte
  - disable_noise_source()   # Desativar fonte
  - is_noise_enabled()       # Verificar estado

Consulta:
  - get_version()            # Versão do firmware
  - get_help()              # Ajuda

Sequências:
  - CalibrationSequence.calibrate_with_hot_load()
  - CalibrationSequence.calibrate_with_warm_load()


# 5. INTEGRAÇÃO COM DAEMON CALLISTO
# ====================================

from callisto.infrastructure.serial_backend import AsyncSerialBackend

# Setup do backend serial
calu_backend = AsyncSerialBackend(logger=my_logger)
if calu_backend.start(port="/dev/ttyUSB0", baudrate=9600):
    controller = CalibrationController(
        write_callback=calu_backend.write,
        read_callback=calu_backend.read_char,
        logger=my_logger,
    )
    
    # Usar normalmente
    sequence = CalibrationSequence(controller, my_logger)
    sequence.calibrate_with_hot_load()


# 6. TROUBLESHOOTING
# ===================

# Problema: "Port not found"
# Solução (Linux):
$ sudo usermod -a -G dialout $USER
# (Logout e login novamente)

# Problema: Nenhuma resposta do Arduino
# Solução:
$ screen /dev/ttyUSB0 9600
# (Digite: -v, Enter)
# Esperado: "CtrlRelais_V1.ino, 2022-09-09/cm"

# Problema: Relés não ativam
# Checklist:
# ✓ Alimentação +15V conectada
# ✓ Cabo D25 bem conectado
# ✓ Arduino Micro com LED aceso
# ✓ Firmware CtrlRelais_V1.ino carregado

# Verificar com CLI:
$ python -m callisto.calibration_cli /dev/ttyUSB0
> ns-on       # Ativa K5
> ant         # Ativa K1
> hot         # Ativa K3


# 7. TESTES AUTOMATIZADOS
# ========================

$ cd /home/lbarosi/code/callisto
$ source venv/bin/activate
$ python -m pytest tests/test_calibration_controller.py -v

# Resultado esperado: 22 passed


# 8. EXEMPLOS COMPLETOS
# ======================

$ python examples/calibration_unit_example.py /dev/ttyUSB0


# 9. REFERÊNCIAS
# ==============

- Documentação técnica: docs/calibration_controller_guide.md
- Visão geral: rescue/README_CalU.md
- Hardware: rescue/CalUandControl-V04.pdf
- Firmware: rescue/CtrlRelais_V1.ino
- Código-fonte: src/callisto/calibration_controller.py
- Testes: tests/test_calibration_controller.py


# 10. PROTOCOLO SERIAL (Referência Rápida)
# ==========================================

Conexão: RS-232 D25, 9600 baud, 8N1

Comandos:
  ant\n     -> Pulso K1 (Antenna)
  cal\n     -> Pulso K2 (Calibration)
  hot\n     -> Pulso K3 (Hot Load)
  warm\n    -> Pulso K4 (Warm Load)
  ns-on\n   -> K5 ON (Noise Source)
  ns-off\n  -> K5 OFF
  -v\n      -> Retorna versão
  -h\n      -> Retorna ajuda

Timing:
  Pulso relé: 50ms
  Estabilização ruído: 50µs
  Resposta: < 100ms


# PRÓXIMOS PASSOS
# ================

1. ✓ Verificar conexão física (porta, cabo D25)
2. ✓ Testar com CLI: python -m callisto.calibration_cli /dev/ttyUSB0
3. ✓ Integrar no seu código Python
4. ✓ Executar testes: pytest tests/test_calibration_controller.py
5. ✓ Consultar documentação para funcionalidades avançadas

Qualquer dúvida? Consulte:
- Guia técnico: docs/calibration_controller_guide.md
- Exemplos: examples/calibration_unit_example.py
- Testes: tests/test_calibration_controller.py
