# TODO Callisto

Backlog de implementação. A especificação de protocolo (*measurement modes*,
códigos de foco da FPU e comandos seriais) foi movida para
[`docs/protocol_reference.md`](docs/protocol_reference.md); as tabelas também
estão em `src/callisto/infrastructure/resources/*.json`.

Última revisão: **2026-11-28**. Estado anterior e dívidas:
[`docs/audits/`](docs/audits/index.md).

---

## Concluído

- [x] Sanitizar este arquivo: spec de protocolo em `docs/protocol_reference.md`.
- [x] Licença GPLv3 (`GPL-3.0-only`, alinhada ao `LICENSE`).
- [x] Referência ao README do e-Callisto para Unix (`docs/protocol_reference.md`).
- [x] `ruff` e `mypy` no CI; cobertura publicada como artefato.
- [x] `callisto --verify-config` (valida config, caminhos, portas, `mmode` e
      `focuscode`).
- [x] `callisto --verify-hw` (abre a serial, faz handshake e detecta firmware).
- [x] Rotina de testes de hardware em `tests/hardware/` (marcador `hardware`,
      excluído por padrão).
- [x] Recursos de protocolo em `src/callisto/infrastructure/resources/`
      (`FPUcodes.json`, `CALLISTOmodrd.json`, `CALLISTOserialcmds.json`).
- [x] Carregar a tabela de frequências na EEPROM (`FEx,db1,db2,cb,bb`):
      `callisto-frequencies` + `scripts/hw_apply_plan.py` (visto no
      `frq00400.cfg`/`ttyUSB4`, firmware V1.8, 400 canais).
- [x] `uv`: `[dependency-groups]` e `uv.lock`.
- [x] CI com matriz Python 3.10–3.13.
- [x] `output_format=both`: grava FITS e HDF5 no mesmo ciclo, com caminhos e
      sequências independentes por backend.
- [x] `overview_once` real: sweep de banda completa (`T0/M/F0/L/%4`), conversão
      em `OVSItem` e gravação `OVS_*.h5` (pausa/retoma a aquisição).
- [x] Agendador não executa o histórico do dia na inicialização (aplica só o
      grupo vigente) e limpa as entradas na virada do dia UTC.
- [x] `config/scheduler_24h.cfg`: 120 overviews/dia (24 blocos × 5) + start à
      meia-noite local (03:00 UTC).
- [x] `docs/overview_hdf5.md`: formato do OVS e estrutura HDF5 verificados.
- [x] `overview_continuous(count, interval_s)`: thread própria até
      `overview_off`; cada ciclo grava um grupo OVS.
- [x] `unified_hdf5=1`: dados e OVS no MESMO arquivo HDF5 (`/DATA…` +
      `/OVERVIEW…`) com rotação comum.
- [x] Campanha de bancada (`scripts/hw_campaign.py`) e geração de produtos
      combinados (`hw_make_products.py --campaign --unified`).
- [x] Aquisição contínua no padrão do daemon C (`S1`+`GE`, `GS/GA`,
      `T/O/C`, `FS<focus><focus-1>`, 10 bits em 4 hex, sem `P2`), com
      FITS canônico em `digits` e HDF5 em dB; EEPROM verificada no início.

---

## Pendente

### 1. Empacotamento e versão

- [x] Fonte única de versão: `pyproject.toml` agora usa `dynamic = ["version"]`
      + `[tool.setuptools.dynamic] version = {attr = "callisto.__version__"}`,
      então `1.2.0` vem do pacote. Classifier de licença removido (PEP 639).
      Coberto por `tests/unit/test_packaging.py`.
- [ ] Workflow de publicação (`publish.yml`) com *Trusted Publishing* para
      test.pypi/pypi — hoje o repositório só tem `ci.yml` e `dependabot.yml`.
- [x] `settings.toml` (configuração declarativa de deploy): implementado como
      **modo batch** (`callisto-pipeline`), em paralelo ao `callisto.cfg` —
      ver `docs/pipeline.md`. Etapas com `measurement_mode`, `antenna_mode`
      (focuscode), `interval`/`unit`, `n_sweeps`, `output`, `prefix` e
      gatilhos `operator`/`automatic`; grava `pipeline_summary.json`.
- [ ] Extra `[viz]` com `PyQt5`/`pyqtgraph` para `examples/zmq_viewer.py`.
- [ ] Documentar a dependência opcional do daemon C legado (`ecallisto`).

### 2. Reestruturação de pacotes (roadmap original)

Alvo proposto:

```
src/callisto/
├── domain/
│   ├── spectrometer.py      # ex-callistoSpectrometermodel
│   ├── tcp.py               # ex-callistoTCPmodel
│   ├── serial_server.py     # ex-callistoSerialServerModel
│   ├── zmq_server.py        # ex-callistoZMQServerModel
│   └── data.py              # ex-callistoDataModel
├── infrastructure/
│   ├── config/load_config.py
│   ├── logger/
│   ├── writers/{h5,fits,stdout}writer.py
│   ├── servers/{TCP,Serial,ZMQ}server.py
│   └── resources/*.json     # (feito)
└── application/
    ├── config_loader.py     # (existe)
    ├── TCPcontroller.py
    ├── ZMQcontroller.py
    ├── daemonizer.py
    └── verify.py            # (feito)
```

- [ ] `domain/`: dividir `models.py` nos cinco modelos acima (mantendo re-export
      em `callisto.domain` para compatibilidade).
- [ ] `infrastructure/config/`: mover `application/config_loader.py` (camada
      correta segundo o roadmap).
- [ ] `infrastructure/logger/`: extrair `logging_utils.py`.
- [ ] `infrastructure/writers/`: dividir `writers.py` em FITS/HDF5/stdout.
- [ ] `infrastructure/servers/`: extrair o servidor TCP de `runtime.py`.
- [ ] `application/TCPcontroller.py` e `ZMQcontroller.py`: separar os comandos
      do socket da orquestração.
- [ ] `application/daemonizer.py`: ciclo de vida do daemon fora do `runtime.py`.
- [ ] Manter as fachadas `callisto/*.py` durante a migração.

> Refatoração de risco médio/alto: fazer em PRs pequenos, com a suíte verde a
> cada passo.

### 3. Funcionalidades

- [ ] Comando TCP `get` (hoje responde `ERROR no data (yet)`).
- [ ] Integrar a CalU ao runtime usando `calport` (hoje só carregado no
      `Config`).
- [ ] Interface HTTP/REST (`src/callisto/api/`) ou remover o pacote vazio.

### 4. Testes e cobertura

- [ ] Elevar a cobertura de `runtime.py` (hoje ~42%) com backend serial falso.
- [ ] Testes de integração reais em `tests/integration/` (hoje vazio).
- [ ] Cobrir `DataWriterEngine` (FITS/HDF5) com arquivos temporários
      (hoje ~32%).

### 5. Rotina de hardware (manual, fora do CI)

Marcadores em `tests/hardware/`; ver `tests/hardware/README.md`.

- [x] Conexão serial + handshake (`test_hw_receiver.py`).
- [x] Status com debug (`D1` + `?`).
- [x] Aquisição single sweep (`P2`).
- [x] Aquisição contínua e parada (`S0`).
- [x] Geração de FITS e HDF5 em aquisição de `CALLISTO_HW_DURATION` (padrão
      300 s).
- [x] Overview espectral com todos os canais.
- [x] Streaming ZeroMQ.
- [x] Carregar tabela de frequências na EEPROM (`FEx,db1,db2,cb,bb`) —
      ferramenta `callisto-frequencies` (dry-run + backup + verificação);
      validada no hardware em 2026-11-28 (`frq00400`, 400 canais).
- [x] Aquisição de validação em bancada (`scripts/hw_acquire.py`): 3 e 8
      varreduras de 400 canais, `$CRX:Started`/`Stopped` observados.
- [x] Aquisição longa (60 s, 49 varreduras) com geração de FITS e HDF5 pelo
      `DataWriterEngine` (`scripts/hw_make_products.py`): `(49, 400)` uint8,
      eixo 900–1292.562 MHz validado.
- [x] Corrigir `TITLECOMMENT` no header FITS: agora `titlecomment` → `CONTENT`
      (7 caracteres) e teste de regressão para keywords ≤ 8.
- [x] Medir tempo de sweep (`M`) para overview e `frq00400`: `M2` ≈ 2,95 ms/canal
      (13120 canais ≈ 38,6 s; 400 canais ≈ 1,18 s); `M1` ≈ 1,96 ms/canal.
- [ ] Revisar `timerinterval` (comando `M<n>`): 30 ms por ponto → ~12 s por
      varredura (0,08 Hz), incompatível com `number_of_sweeps_per_second=2`.
      Medido: `M2` ≈ 2,95 ms/canal, `M1` ≈ 1,96 ms/canal — o máximo real com
      400 canais é ~1,28 Hz, então 2 Hz não é atingível neste firmware.
- [ ] Faixa calibrada 1300–1715 MHz — requer instrumentação de RF; registrar
      como evidência de bancada. O eixo do spectral overview já cobre
      1715–895 MHz com o LO de 1760 MHz (ver auditoria §2.16), mas a
      **calibração absoluta em dB** (`power_offset_db`) segue indefinida.


      - code quality
    - remover uso de `os.path`usando pathlib
    - variáveis dummy em loops ou comprehensions não utilizadas são `_`
    - logger com mensagens formatadas separadamente, designadas msg
    - docstrings para modulos, classes e funções

- `writers.py`
    - hdf5 com a seguinte estrutura semelhante ao projeto bingo-sdhdf:
        - Observação mno modo sky é gravada da hierarquia `astronomy` observações em modos hot, warm, cold são armazenadas em calibração. 
        - Metadados da observação indicam SKY, COLD, WARM, HOT, eixo de frequencias e eixo temporal em segundos + t_start. Unidade de tempo nos metadados.
        - Uma observação reutiliza a mesma estrutura hdf ao longo de 24h, quando arquivo é rotacionado.
        - Dados de spectral overview e pograma de frequencia podem ocupar o mesmo arpuivo hdf, em hierarquias próprias com seu eixo temporal continuo e frequencia constante.
    - [x] metadados por varredura (`focuscode`, `agclevel`, `t_start`) e
          `T_START` por banda; `-1` marca estado não registrado.
    - [ ] hierarquia `astronomy` (sky) vs `calibration` (hot/warm/cold), com
          rótulo de estado por observação (hoje o estado é só por varredura).

---

## Registro de decisões

| Data | Decisão |
|------|---------|
| 2026-11-28 | Spec de protocolo sai do `TODO.md` para `docs/protocol_reference.md`. |
| 2026-11-28 | `rescue/`, `callisto_reborn/` e `firmware/` ficam fora do Git. |
| 2026-11-28 | Licença `GPL-3.0-only` (o `LICENSE` não concede "or later"). |
| 2026-11-28 | Testes de hardware usam marcador e ficam fora do CI. |
, 