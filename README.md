# callisto

Daemon em Python para aquisição de dados de espectrômetros Callisto
(e-Callisto), com arquitetura hexagonal, escritores FITS/HDF5 e streaming
opcional via ZeroMQ para pipelines de análise (BINGO / KUNLUN).

[![CI](https://github.com/BINGO-PB/CallistoSpectrometer/actions/workflows/ci.yml/badge.svg)](https://github.com/BINGO-PB/CallistoSpectrometer/actions/workflows/ci.yml)
[![License: GPL v3](https://img.shields.io/badge/License-GPLv3-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)](https://www.python.org/)

## Funcionalidades

- Protocolo serial compatível com receptores Callisto.
- Arquitetura hexagonal (`domain` / `application` / `infrastructure`).
- Escritores FITS e HDF5, com cabeçalhos definidos a partir dos templates JSON
  (`docs/fitsheader.json`, `docs/hdf5atrrbs.json`).
- Stream ZeroMQ PUB opcional de espectros para consumidores em tempo real.
- Agendador compatível com arquivos `scheduler.cfg` legados.
- Configuração por arquivos INI (`callisto.cfg`).
- Diagnósticos de configuração e de hardware (`callisto --verify-config`,
  `callisto --verify-hw`).
- Controle da unidade de calibração (CalU) via `callisto-calibration`.

## Instalação

Em um ambiente virtual, a partir do clone do repositório:

```bash
pip install .
```

Com suporte opcional a ZeroMQ:

```bash
pip install .[zmq]
```

Entrypoints instalados:

| Comando | Módulo | Função |
|---------|--------|--------|
| `callisto` | `callisto.cli:main` | daemon, `test-config`, `--verify-config`, `--verify-hw` |
| `callisto-calibration` | `callisto.calibration_cli:main` | CLI da unidade de calibração |
| `callisto-frequencies` | `callisto.frequency_cli:main` | carrega a tabela `frq*.cfg` na EEPROM do receptor |

Também é possível rodar sem instalar, com `python -m callisto` e
`PYTHONPATH=src`.

## Início rápido

1. Copie os arquivos de configuração de `config/` para um diretório gravável
   (por exemplo, sob o seu home) e ajuste no mínimo:

   - `[datapath]` / `[logpath]` (ou `CALLISTO_DATADIR` / `CALLISTO_LOGDIR`);
   - `[rxcomport]` para a porta serial do receptor (ex.: `/dev/ttyUSB0`).

   ```bash
   mkdir -p ~/callisto-run && cp config/callisto.cfg config/scheduler.cfg ~/callisto-run/
   cp examples/frq00005.cfg ~/callisto-run/
   ```

2. Valide a configuração antes de subir o daemon:

   ```bash
   callisto --config ~/callisto-run/callisto.cfg test-config
   ```

3. Suba o daemon:

   ```bash
   callisto --config ~/callisto-run/callisto.cfg
   ```

4. Use a porta TCP de controle (`net_port`) para iniciar/parar a aquisição
   conforme os *measurement modes* descritos em `docs/configurations.md`.

Se o hardware não responder ao handshake serial, o daemon não entra no estado
`RUNNING` e registra o motivo em `callisto.log` no diretório de log
configurado.

## Fluxo serial

Depois do handshake, o modo `single_sweep` (usado pelo spectral overview e
pelos testes) programa o receptor com `T0`/`M`/`F0`/`L`/`%4` e solicita
varreduras com `P2`, uma por buffer. O modo contínuo canônico (`legacy`, ver
seção abaixo) usa `GS/GA`, `T/O/C`, `FS`, `L`, `S1` e `GE`, sem `P2`. Em ambos,
`stop` envia `S0`/`GD` e aguarda o reconhecimento `$CRX:Stopped`.

O receptor mantém o programa de canais na EEPROM; o upload (`FEx,y,z`) **não**
é feito pelo daemon, então `L<n>` deve corresponder ao número de canais
armazenados no receptor (ver `docs/configurations.md`).

Se o arquivo de frequências declarar `[external_lo]`, seus canais são as
frequências recebidas (céu) e o receptor sintoniza a banda intermediária: o
daemon envia `F0` com `|LO - RF|` (ex.: LO 1760 MHz e 900 MHz de céu →
860 MHz no tuner) e mantém os valores de céu como eixo de frequência do
FITS/HDF5.

## Aquisição contínua canônica (modo legacy)

Com `[acquisition_mode]=legacy` no `callisto.cfg`, a aquisição contínua segue
o daemon C original (`legacy/callisto.c`):

- `init`: `GS<86400/samplerate-1>` (interno) ou `GA<500000/samplerate-1>`
  (externo) e `T<clocksource>O<agclevel>C<chargepump>`;
- `start`: `FS<focus><focus-1>`, `L<nchannels>`, `S1`, `GE`;
- o receptor roda a máquina de estados e envia **10 bits em 4 dígitos hex**;
  o daemon converte `value >> 2` para 8 bits e **não envia `P2` por
  varredura** (é o padrão do FITS original, ~2 sweeps/s no `frq00400`);
- a escrita roda em thread própria: FITS canônico
  (`<INSTRUME>_<YYYYMMDD>_<HHMMSS>_<focus>.fit`, imagem primária `uint8`
  `tempo × frequência` + tabela `TIME/FREQUENCY`, `BUNIT="digits"`) e HDF5
  em dB (`beam_0/band_0`), com rotação por `filetime × pixel_rate`;
- no início, a EEPROM é lida com `FRx` e comparada ao `frq*.cfg`
  (`[eeprom_verify]=0` lê todos; `N>0` amostra; `-1` desliga).

O modo `single_sweep` mantém o `P2` por varredura para o spectral overview e
para os testes; ele é mais lento (~2,5 s/sweep) e apresentou uma deriva de
nível de ~2,7 dB que o modo canônico não tem (ver `data/canonical_10min/`).

## Streaming ZeroMQ

Se `zmq_pub_endpoint` estiver configurado (ou a variável
`CALLISTO_ZMQ_PUB_ENDPOINT`), o escritor publica cada buffer adquirido em um
socket PUB. O layout do frame (`schema: callisto-zmq-1`) está em
`src/callisto/infrastructure/zmq_pub.py`.

Um cliente GUI de exemplo está em `examples/zmq_viewer.py` (PyQt5/pyqtgraph,
waterfall ao vivo).

## Unidade de calibração (CalU)

O controle da CalU (`CtrlRelais_V1.ino`, D25 serial 9600 8N1) é feito por
`callisto-calibration` ou programaticamente via
`callisto.calibration_controller.CalibrationController`. Ver
`docs/calibration_quickstart.md` e `docs/calibration_controller_guide.md`.

## Carregar a tabela de frequências (EEPROM)

`callisto-frequencies` grava a tabela `frq*.cfg` na EEPROM do receptor com o
comando `FEx,db1,db2,cb,bb`. Por padrão é **dry-run**: mostra o plano (canal,
frequência de céu, frequência do tuner, banda e comando) sem abrir a porta.

```bash
# plano apenas (offline)
callisto-frequencies --config callisto.cfg --offline --lo 25.43

# ler a EEPROM, comparar e só então gravar (com backup)
callisto-frequencies --config callisto.cfg \
    --backup eeprom_backup.json --write --verify 10 --report upload.json
```

O LO interno é detectado pela versão do firmware (`V1.8` → 25.43 MHz;
`<=1.7` → 27.0 MHz); use `--lo` para forçar. Os bytes `cb`/`bb` são lidos dos
canais atuais da EEPROM por banda (default para a banda alta: `198,4`) e podem
ser informados com `--band-bytes high=198,4`.

Em um host de bancada sem as dependências do pacote, gere o plano com
`--report` e aplique com `scripts/hw_apply_plan.py` (somente stdlib).

Para uma aquisição de bancada sem instalar o pacote (handshake, programa
`T0/M/F0/L/%4`, `P2` contínuo e gravação de varreduras em bytes + JSON):

```bash
python3 scripts/hw_acquire.py /dev/ttyUSB4 --plan plan.json \
    --sweeps 200 --duration 60 --delay 5 --output /tmp/run
```

Para transformar essas varreduras em FITS/HDF5 no host de desenvolvimento
(onde `astropy`/`h5py` estão instalados):

```bash
PYTHONPATH=src python3 scripts/hw_make_products.py /tmp/run \
    --frqfile examples/frq00400.cfg --instrument BINGO
```

Campanha completa (vários OVS + aquisição contínua) e produtos com dados e
overview no **mesmo** HDF5. A aquisição contínua usa o mesmo modo canônico do
daemon (`S1`+`GE`, 10 bits em 4 hex, sem `P2`); `--mode p2` reproduz o caminho
antigo para comparação, e `--focus`/`--agc` devem refletir a cadeia de RF:

```bash
python3 scripts/hw_campaign.py /dev/ttyUSB4 --output /tmp/camp \
    --ovs-count 20 --acquire-seconds 240
PYTHONPATH=src python3 scripts/hw_make_products.py \
    --campaign /tmp/camp --unified --output data/
```

Com `[unified_hdf5]=1` no `callisto.cfg`, o daemon também grava dados e OVS no
mesmo arquivo, em `beam_0/band_0` (programa de frequências) e `beam_0/band_1`
(spectral overview); ver `docs/overview_hdf5.md`.

Para inspecionar e visualizar os produtos gerados em `data/` (waterfall, banda
passante, estabilidade e overviews) há um notebook de exemplo:

```bash
uv sync                      # instala ipykernel + matplotlib (extra `notebooks`)
uv run jupyter lab notebooks/00_fits_read.ipynb
```

Sessões de bancada com várias etapas (cold/hot/céu, com `focuscode` e gatilhos)
podem ser descritas num `settings.toml` e executadas em modo batch:

```bash
callisto-pipeline observations/uirapuru_first_run_aux_v1/settings.toml
callisto-pipeline settings.toml --dry-run      # só valida e mostra o plano
```

Ver `docs/pipeline.md`.

> Carregar a EEPROM é uma operação de **escrita**. Pare o daemon, faça backup
> (`--backup`) e confira o plano antes de usar `--write`.

## Estrutura do pacote

- `src/callisto/domain/` — modelos Pydantic de configuração e entidades.
- `src/callisto/application/` — carregamento de configuração, frequências,
  protocolo do socket de controle e controlador da CalU.
- `src/callisto/infrastructure/` — portas (`Protocol`) e adaptadores: serial
  assíncrono e síncrono, escritores FITS/HDF5, ZeroMQ e recursos de protocolo
  (`resources/*.json`).
- `src/callisto/runtime.py` — runtime do daemon puro-Python e compatibilidade
  com o daemon C legado (`ecallisto`).
- `src/callisto/cli.py` — entrypoint de linha de comando.
- `docs/` — documentação (MyST/Sphinx), templates de cabeçalho FITS/HDF5 e
  auditorias (`docs/audits/`).
- `examples/` — arquivos de frequência e utilitários de exemplo.
- `config/` — configuração padrão do receptor e do agendador.

Detalhes em `docs/architecture.md`.

## Desenvolvimento

```bash
# com uv (usa uv.lock e o grupo dev)
uv sync
uv run pytest -q
uv run ruff check src tests
uv run mypy
```

Sem uv, em um ambiente virtual:

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
python -m pytest -q --cov
ruff check src tests
mypy
```

A suíte roda direto do checkout (o `pyproject.toml` adiciona `src` ao
`sys.path`). O CI (`.github/workflows/ci.yml`) roda `ruff`, `mypy` e os testes
em Python 3.10–3.13, publicando o relatório de cobertura.

### Diagnósticos

```bash
callisto --config ~/callisto-run/callisto.cfg --verify-config
callisto --config ~/callisto-run/callisto.cfg --verify-hw
```

`--verify-hw` abre a porta serial e faz o handshake de identificação; pare o
daemon antes. Deve ser rodado com o receptor conectado.

### Testes de hardware

Os testes de bancada ficam em `tests/hardware/` e são excluídos por padrão:

```bash
CALLISTO_HW_PORT=/dev/serial/by-id/usb-... pytest -m hardware -v
```

Ver `tests/hardware/README.md`.

## Material não versionado

Este repositório **não** inclui:

- `rescue/` — recuperação de firmware do controlador de calibração, dumps,
  evidências de bancada e firmware de reposição. Ver `rescue/README.md` no
  checkout local.
- `docs/refs/` — datasheets e gráficos de referência (PDF/PNG/GIF).
- Dados de aquisição (`config/data/`, `data/`, `overview/`) e logs
  (`config/log/`, `log/`).

## Documentação

A arquitetura, os exemplos de configuração e os detalhes de protocolo estão em
`docs/`. O objetivo de longo prazo é publicar essa documentação como site
Sphinx/MyST (ver `AGENTS.md` para as convenções).

## Licença

GPL-3.0-only. Ver `LICENSE`.

## Agradecimentos

Este projeto é um porte em Python, com funcionalidades adicionais, do trabalho
original de Alex Myczko, distribuído como o pacote Debian `callisto`
(versão 1.1.0-3, mantenedor `Alex Myczko <tar@debian.org>`), adaptado e
estendido pela BINGO Collaboration.
