# Arquitetura do pacote `callisto`

Daemon em Python (assíncrono na camada serial) para receptores e-Callisto,
organizado em arquitetura hexagonal e instalável via `pip`.

## Camadas

| Camada | Pacote | Responsabilidade |
|--------|--------|------------------|
| **Domain** | `src/callisto/domain/` | Modelos Pydantic do domínio: `Config`, `Buffer`, `OVSItem`, `Firmware`, `ScheduleEntry`. |
| **Application** | `src/callisto/application/` | Casos de uso: carregamento de `callisto.cfg`/`scheduler.cfg`, tabela de frequências, processamento dos comandos do socket de controle e o controlador da CalU. |
| **Infrastructure** | `src/callisto/infrastructure/` | Adaptadores externos: backend serial assíncrono, transporte serial síncrono (`sync_serial`), escritores FITS/HDF5, publicador ZeroMQ e as *portas* (`Protocol`) que definem os contratos. |
| **API** | `src/callisto/api/` | Reservado para uma futura interface HTTP/REST; hoje vazio. |

### Portas (contratos)

`src/callisto/infrastructure/ports.py` define dois `Protocol`:

- `SerialBackendPort` — abrir/fechar porta, ler um caractere, escrever payload ASCII.
- `DataWriterPort` — inicializar FITS/HDF5, gravar buffer bruto e salvar overview.

As implementações concretas (`AsyncSerialBackend`, `DataWriterEngine`) vivem no
mesmo pacote e são as usadas pelo runtime.

## Estrutura de diretórios

```
callisto/
├── src/callisto/
│   ├── __init__.py            # versão do pacote
│   ├── __main__.py            # python -m callisto
│   ├── cli.py                 # entrypoint `callisto` (daemon / test-config)
│   ├── runtime.py             # daemon puro-Python + fallback para o legado
│   ├── constants.py           # constantes de protocolo e estados
│   ├── logging_utils.py       # logger compartilhado
│   ├── time_utils.py          # helpers UTC
│   ├── calibration_cli.py     # entrypoint `callisto-calibration`
│   ├── domain/                # modelos Pydantic
│   ├── application/           # casos de uso (+ verify.py)
│   ├── infrastructure/        # adaptadores + portas + resources/*.json
│   ├── api/                   # futuro HTTP/REST
│   └── <módulo>.py            # fachadas de compatibilidade (ver abaixo)
├── tests/
│   ├── unit/{application,domain,infrastructure,rescue}
│   ├── integration/
│   └── conftest.py
├── config/                    # callisto.cfg, scheduler.cfg, frq*.cfg
├── examples/                  # frq*.cfg, exemplos de código, zmq_viewer.py
├── docs/                      # documentação (MyST/Sphinx), templates JSON, auditorias
└── docs/refs/                 # PDFs/PNG de referência (LOCAL, fora do git)
```

### Fachadas de compatibilidade

Módulos no nível do pacote mantêm a API pública antiga e delegam para as
camadas:

| Fachada | Delega para |
|---------|-------------|
| `callisto/models.py` | `callisto.domain.models` |
| `callisto/serial_backend.py` | `callisto.infrastructure.serial_backend` |
| `callisto/writers.py` | `callisto.infrastructure.writers` |
| `callisto/legacy.py` | `callisto.infrastructure.legacy` (aquisição canônica + FITS original) |
| `callisto/zmq_pub.py` | `callisto.infrastructure.zmq_pub` |
| `callisto/control.py` | `callisto.application.control` |
| `callisto/calibration_controller.py` | `callisto.application.calibration_controller` |

Elas existem para não quebrar imports externos; código novo deve importar
diretamente da camada correta.

## Fluxo de dependências

```
CLI / API
    ↓
Application (casos de uso)
    ↓
Domain (modelos)
    ↑
Infrastructure (adaptadores implementam as portas)
```

## Ciclo de vida do daemon

1. `callisto --config <path>` (`cli.main`) resolve o caminho, carrega e valida
   `callisto.cfg` e `scheduler.cfg`, entra no diretório da configuração e chama
   `runtime.main`.
2. `runtime.main` tenta importar o daemon legado `ecallisto` (implementação C da
   Debian). Se indisponível, usa `_PythonDaemon` — o daemon puro-Python, caminho
   padrão em desenvolvimento e CI.
3. `_PythonDaemon` pré-carrega a tabela de frequências (ajustando `nchannels`),
   cria `AsyncSerialBackend` e `DataWriterEngine`, abre o socket TCP de controle
   (`net_port`, `0` desabilita) e roda o laço do agendador.
4. Handshake serial: identifica o receptor, programa ganho, trigger, delay,
   frequência inicial, comprimento de varredura e formato `%4` (hex), e passa a
   pedir varreduras com `P2`. `stop` envia `S0` e aguarda `$CRX:Stopped`.
5. Cada varredura recebida é decodificada e entregue ao `DataWriterEngine`, que
   grava FITS ou HDF5 conforme `output_format` e, se configurado, publica o
   frame em ZeroMQ.

### Protocolo de controle TCP

`application/control.py` implementa o protocolo textual do socket:

| Comando | Resposta |
|---------|----------|
| `start` | inicia nova aquisição (novo arquivo FITS) |
| `stop` | encerra aquisição |
| `overview` | overview espectral pontual |
| `overview-continuous` / `overview-cont` | overview contínuo em HDF5 |
| `overview-stop` / `overview-off` | encerra overview contínuo |
| `get` | `ERROR no data (yet)` (reservado) |
| `quit` | fecha a conexão |

## Scheduler

`scheduler.cfg` é lido por `application/config_loader.load_schedule_file` em
`ScheduleEntry(t, action, focuscode)`, onde `t` é o segundo do dia (UTC) e
`action` segue os *measurement modes* do e-Callisto (documentados em
`TODO.md` e `docs/configurations.md`). O laço do agendador aplica a entrada
vigente e dorme até a próxima.

## Persistência e metadados

- `infrastructure/writers.py` grava FITS/HDF5; os cabeçalhos vêm dos templates
  `docs/fitsheader.json` e `docs/hdf5atrrbs.json`.
- O overview espectral é acumulado em HDF5 (`save_overview_hdf5`).
- ZeroMQ é opcional (`pip install .[zmq]`) e configurado por
  `zmq_pub_endpoint`/`CALLISTO_ZMQ_PUB_ENDPOINT`.

## Unidade de calibração (CalU)

`application/calibration_controller.py` implementa o protocolo do firmware
`CtrlRelais_V1.ino` (`ant`, `cal`, `hot`, `warm`, `ns-on`, `ns-off`, `-v`,
`-h`) sobre um transporte serial. Duas formas de acesso:

- `callisto-calibration` (`calibration_cli.py`) — CLI interativa com estado
  seguro ao sair.
- `infrastructure/sync_serial.py` — transporte síncrono com atraso de boot e
  listagem de portas persistentes em `/dev/serial/by-id`.

O hardware, os procedimentos de bancada e a recuperação de firmware **não** são
versionados: ficam em `rescue/` (ver `rescue/README.md`).

## Verificações de configuração e hardware

- `callisto --verify-config` — reusa a validação de `test-config` e também
  confere `mmode`/`focuscode` contra as tabelas de
  `infrastructure/resources/`.
- `callisto --verify-hw` — `application/verify.py` abre a serial, envia a
  sequência de reset/identificação e reporta a versão do firmware. O backend é
  injetado, então o fluxo é testável sem hardware.
- `callisto-frequencies` — `application/frequency_uploader.py` converte a
  tabela `frq*.cfg` em comandos `FEx,db1,db2,cb,bb` e grava a EEPROM (dry-run
  por padrão, com backup e verificação).

## Princípios de código

Conforme `AGENTS.md`:

- nomes em `snake_case` para módulos, funções e arquivos;
- docstring de módulo com caminho do arquivo, descrição breve, copyright BINGO
  Collaboration e data da última modificação;
- classes e funções públicas documentadas e anotadas com tipos primitivos;
- comentários curtos em funções privadas não triviais.

## Compatibilidade

`requires-python = ">=3.10"`. A suíte é executada em CI para 3.10–3.13.
