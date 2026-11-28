# Quick start — unidade de calibração (CalU)

Guia curto para verificar e operar a CalU (`CtrlRelais_V1.ino`, cabo D25,
9600 8N1) a partir do daemon Python.

> Antes de abrir qualquer porta, pare o daemon Callisto se ele estiver usando o
> mesmo dispositivo. Prefira sempre o caminho estável
> `/dev/serial/by-id/...` em vez de `/dev/ttyUSB0`.

## 1. Listar as portas seriais

```bash
callisto-calibration --list
# ou, sem instalar:
PYTHONPATH=src python -m callisto.calibration_cli --list
```

Cada porta aparece com o caminho estável (`by-id`) quando disponível.

## 2. Abrir a sessão interativa

```bash
callisto-calibration /dev/serial/by-id/usb-...-if00
```

O utilitário espera o reset do DTR (`--settle`, padrão 2 s) antes do primeiro
comando e consulta a versão do firmware (`-v`) ao conectar.

Comandos locais disponíveis (`help` mostra a lista):

| Comando | Efeito |
|---------|--------|
| `ant` | seleciona a antena (referência fria) |
| `cal` | injeta o sinal de calibração |
| `hot` | carga quente (Texcess) |
| `warm` | carga morna (Texcess-6dB) |
| `ns-on` / `ns-off` | liga/desliga a fonte de ruído |
| `status` | estado rastreado pelo software |
| `version` | versão do firmware (`-v`) |
| `firmware-help` | ajuda do firmware (`-h`) |
| `cycle` | ciclo Tcold/Thot padrão |
| `raw <texto>` | envia texto cru para a placa |
| `quit` | sai (devolve a unidade ao modo observação) |

Ao sair, a unidade volta ao modo observação (fonte de ruído off, antena
selecionada) — use `--no-safe-state` para desativar esse comportamento.

## 3. Usar a partir do Python

```python
from callisto.calibration_controller import CalibrationController
from callisto.infrastructure.sync_serial import SyncSerialTransport

transport = SyncSerialTransport("/dev/serial/by-id/usb-...-if00", baudrate=9600)
transport.open()
controller = CalibrationController(
    write_callback=transport.write,
    read_callback=transport.read_char,
    logger=lambda level, msg, extra: None,
)

print(controller.get_version())     # identifica o firmware antes de tudo
controller.select_antenna()         # modo observação
controller.enable_noise_source()    # Thot
controller.disable_noise_source()   # volta ao céu
transport.close()
```

Um exemplo completo (identificação, comandos básicos e ciclo Tcold/Thot) está
em `examples/calibration_unit_example.py`.

## 4. Se não houver resposta

1. Confirme a porta correta e que o daemon não está com ela aberta.
2. Confirme 9600 8N1 e que o firmware é o `CtrlRelais_V1.ino` (responder a
   `-v` com `CtrlRelais_V1.ino, ...`).
3. Rode o diagnóstico somente leitura do kit de recuperação:
   `rescue/calu_restore.py identify` e `rescue/diagnose_readonly.py`
   (material local, não versionado — ver `rescue/README.md`).

## Referências

- `docs/calibration_controller_guide.md` — detalhes do protocolo e troubleshooting.
- `docs/architecture.md` — posição do módulo na arquitetura.
- `tests/test_calibration_controller.py` — testes do controlador.
