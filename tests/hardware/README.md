# Testes de hardware

Rotina de bancada para validar o receptor e-Callisto e a CalU com hardware real.
Estes testes **não** rodam no CI nem por padrão: o `pyproject.toml` exclui o
marcador `hardware` (`-m 'not hardware'`).

## Requisitos

- Receptor acessível por porta serial (prefira `/dev/serial/by-id/...`).
- Usuário no grupo `dialout` (ou permissão equivalente).
- Daemon Callisto **parado** — os testes abrem a porta diretamente.

## Variáveis de ambiente

| Variável | Padrão | Descrição |
|----------|--------|-----------|
| `CALLISTO_HW_PORT` | — (obrigatória) | porta serial do receptor |
| `CALLISTO_HW_BAUD` | `115200` | baudrate |
| `CALLISTO_HW_FRQ` | `examples/frq00005.cfg` | tabela de frequências |
| `CALLISTO_HW_DURATION` | `300` | segundos de aquisição no teste de arquivos |
| `CALLISTO_HW_FILETIME` | `60` | rotação de arquivo (config) |

## Execução

```bash
CALLISTO_HW_PORT=/dev/serial/by-id/usb-... \
CALLISTO_HW_DURATION=300 \
python -m pytest -m hardware -v tests/hardware
```

## Cobertura da rotina

| Arquivo | Cobre |
|---------|-------|
| `test_hw_receiver.py` | abertura da porta, handshake, dump de status (`D1`+`?`), programa de aquisição (`%4`), single sweep (`P2`), contínuo + parada (`S0`) |
| `test_hw_files.py` | geração de FITS e HDF5 durante `CALLISTO_HW_DURATION`; overview espectral com todos os canais |
| `test_hw_zmq.py` | publicação ZeroMQ (requer `pip install .[zmq]`) |

## Fora do escopo automatizado

- Gravação da tabela de frequências na EEPROM (`FEx,db1,db2,cb,bb`): é uma
  operação de escrita com ferramenta própria (`callisto-frequencies`), que faz
  dry-run, backup e verificação. Não é executada pelo pytest; ver o README
  principal.
- Faixa calibrada 1300–1715 MHz: depende de instrumentação de RF; registrar
  como evidência de bancada, não como teste automatizado.
