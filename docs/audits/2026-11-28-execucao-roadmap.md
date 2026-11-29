# Execução do roadmap — 2026-11-28

**Escopo:** primeira rodada de execução do roadmap descrito em `TODO.md`,
logo após a [auditoria inicial](2026-11-28-auditoria-inicial.md).

**Método:** implementação incremental com validação a cada passo
(`ruff check`, `mypy`, `pytest`).

---

## 1. Resultado

| Indicador | Antes | Depois |
|-----------|------:|-------:|
| Testes unitários | 90 | **121** |
| Testes de hardware (coletados, skip por padrão) | 0 | **8** |
| Cobertura (linha) | 51% | **59%** |
| `ruff check` | não configurado | **0 erros** |
| `mypy` | 27 erros | **0 erros** (30 arquivos) |
| Lockfile | ausente | `uv.lock` (42 pacotes resolvidos) |

---

## 2. Entregas

### 2.1 Documentação sanitizada

- `TODO.md` deixou de ser um dump de protocolo (359 linhas) e virou backlog com
  checkboxes, IDs de dívida e registro de decisões.
- A especificação (*measurement modes*, códigos de foco da FPU, comandos
  seriais) foi para `docs/protocol_reference.md`, com a fonte original
  (README do e-Callisto para Unix) citada.
- `docs/index.md` e `docs/architecture.md` atualizados.

### 2.2 Qualidade no CI

- `pyproject.toml`:
  - `[dependency-groups]` (PEP 735) para `uv sync`;
  - extras `test` (com `pytest-cov`) e `dev` (com `ruff` e `mypy`);
  - `[tool.ruff]` (`E4,E7,E9,F,I,UP,B`), `[tool.mypy]`, `[tool.coverage.*]`;
  - `markers = ["hardware"]` e `addopts = "-ra -m 'not hardware'"`.
- `.github/workflows/ci.yml`: job `lint` (ruff + mypy) e job `test`
  (3.10–3.13) com cobertura e artefato `coverage.xml`.

### 2.3 Correções de tipo encontradas pelo mypy

- Callbacks de log anotados como `Callable[[int, str, object | None], None]`
  mas chamados com `*args` (formatação `%`) → `Callable[..., None]` em
  `calibration_controller.py`, `serial_backend.py` e `writers.py`.
- Módulos opcionais (`astropy`, `h5py`, `zmq`) atribuídos a atributos inferidos
  como `None` → anotados como `Any`.
- `writers.py`: `path` podia ser `None` antes de `os.path.exists`; guardas
  adicionadas (FITS e overview HDF5).
- `cli.py`: variável `socket` sombreava o módulo; `schedule_path` redefinido;
  caminho sem `return`.

### 2.4 Diagnósticos

- `callisto --verify-config` — atalho para a validação de configuração, agora
  também conferindo `mmode` e `focuscode` contra as tabelas de protocolo.
- `callisto --verify-hw` — novo `application/verify.py`:
  - `probe_hardware()` injeta o backend serial e devolve `HardwareReport`
    (porta aberta, identificado, firmware, transcrição, erro);
  - comandos usados são apenas de leitura/parada (`D0\rGD\rS0\r`, `S0\r`,
    `D1\r?\r`);
  - `verify_hardware()` imprime o resultado e devolve código POSIX.
- 7 testes novos em `tests/unit/application/test_verify.py` e
  `tests/unit/test_cli_verify.py`.

### 2.5 Rotina de testes de hardware

`tests/hardware/` (marcador `hardware`, fora do CI):

| Arquivo | Cobre |
|---------|-------|
| `test_hw_receiver.py` | handshake, `D1`+`?`, programa `%4`, single sweep `P2`, contínuo + `S0` |
| `test_hw_files.py` | FITS/HDF5 em aquisição de `CALLISTO_HW_DURATION` (padrão 300 s), overview de todos os canais |
| `test_hw_zmq.py` | publicação ZeroMQ |

Configuração por variáveis (`CALLISTO_HW_PORT`, `_BAUD`, `_FRQ`, `_DURATION`,
`_FILETIME`) e instruções em `tests/hardware/README.md`.
Escritas na EEPROM (`FEx,y,z`) e a faixa 1300–1715 MHz ficam fora do
automatizado (exigem procedimento/instrumentação).

### 2.6 Recursos de protocolo

`src/callisto/infrastructure/resources/`:

- `CALLISTOmodrd.json` — 10 *measurement modes*;
- `FPUcodes.json` — códigos de foco (incluindo faixas descendentes, ex. `55-54`);
- `CALLISTOserialcmds.json` — comandos por categoria;
- `__init__.py` com loader memoizado e validadores
  (`is_valid_measurement_mode`, `is_valid_focus_code`);
- empacotados via `[tool.setuptools.package-data]`;
- 4 testes em `tests/unit/infrastructure/test_resources.py`.

### 2.7 uv

- `[dependency-groups]` + `uv.lock` (42 pacotes) para `uv sync` reprodutível.
- O `pyproject.toml` continua compatível com `pip install -e .`.

### 2.8 Carga da tabela de frequências na EEPROM (hardware real)

Ferramentas novas:

- `application/frequency_uploader.py` — converte `frq*.cfg` em
  `FEx,db1,db2,cb,bb`:
  `sintetizador = round((F_tuner + IF2 + LO) / 0,0625)`, `db1 = //256`,
  `db2 = %256`; `F_tuner = |LO_ext - céu|`; LO interno `25.43 MHz` (>= V1.8) ou
  `27.0 MHz` (<= V1.7).
- `callisto-frequencies` (entrypoint) — dry-run por padrão, `--backup`,
  `--write`, `--verify N`, `--report`.
- `scripts/hw_apply_plan.py` — runner somente stdlib para hosts de bancada sem
  as dependências do pacote.
- 12 testes novos (valores conferidos contra a EEPROM real).

Operação executada em **bingo02** (`/dev/ttyUSB4`, FTDI FT232R):

| Etapa | Resultado |
|-------|-----------|
| Firmware | `$CRX:V1.8 / 2012-04-02` |
| Tabela | `examples/frq00400.cfg` (400 canais, LO externo 1760 MHz, tuner 860→467 MHz, banda alta) |
| cb/bb observados | `198,4` (todos os canais na banda alta) |
| Conferência da fórmula | ch1/ch200/ch400 reproduzidos byte a byte |
| Backup | 400/400 canais salvos antes da escrita |
| Comparação backup × plano | **0 diferenças** (gravação idempotente) |
| Gravação | 400/400 comandos com ack `]` |
| Verificação pós-escrita | 10/10 canais idênticos ao plano |

Evidências: `rescue/evidence/20261128T222615Z/` (plano, backup, relatório).

### 2.9 Aquisição de validação (hardware real)

`scripts/hw_acquire.py` (somente stdlib) reproduz o programa do daemon e o
parser do fluxo `%4`, gravando `sweeps.bin` (uint8, `n_channels` por varredura)
e `meta.json`.

| Ensaio | Resultado |
|--------|-----------|
| 3 varreduras, `M30` | 1200 bytes; `$CRX:Started` e `Stopped` |
| 20 s contínuo, `M5` | 8 varreduras × 400 canais; médias estáveis |
| `M2` (8 s) | 5 varreduras |
| `M1` (10 s) | **0 varreduras**; P2 alternando Stop/Start |

Descoberta: `M<n>` é o atraso **por ponto** em ms. Com 400 canais, `M30`
leva ~12 s por varredura (0,08 Hz), incompatível com
`number_of_sweeps_per_second=2` do arquivo. `M2`–`M5` funcionam; `M1` é
instável neste firmware. Registrado como pendência no `TODO.md`.

Evidências: `rescue/evidence/*-acq3/` e `rescue/evidence/*-acq-cont/`.

### 2.10 Aquisição longa com produtos FITS/HDF5

Aquisição de 60 s (`M2`) no receptor: **49 varreduras × 400 canais**
(19.600 bytes). Os dados brutos foram convertidos no host de desenvolvimento
com `scripts/hw_make_products.py`, que usa o `DataWriterEngine` real:

| Produto | Verificação |
|---------|-------------|
| FITS | HDUs `DATA00000`/`FREQ00000`/`TIME00000`; `DATA` `(49, 400)` uint8; `INSTRUME=BINGO`; `FREQUENCY_MHZ` 900 → 1292.562 MHz |
| HDF5 | grupo `DATA00000` com `matrix` `(49, 400)` |

Comportamento observado: média estável em ~208 (níveis 8-bit) e queda para
~193 nas 3 últimas varreduras, com surgimento de estrutura no espectro
(`183.7`–`205.3`) — consistente com mudança de sinal/terminação durante o
ensaio.

Dívida encontrada e **corrigida** na sequência: o writer gravava `TITLECOMMENT`
(12 caracteres), gerando um card `HIERARCH` e `VerifyWarning` do astropy. Agora
`titlecomment` vai para `CONTENT` (7 caracteres, já presente no template) e há
teste de regressão garantindo keywords ≤ 8 caracteres.

Evidências: `rescue/evidence/20261128T230414Z-acq-long/` (sweeps, meta,
analysis.json, SVGs, `data_fits/`, `data_hdf5/`, `writer_summary.json`).

### 2.11 Tempo de sweep: overview × frq00400

Medições com `scripts/hw_acquire.py` (o `meta.json` passou a registrar a
duração de cada varredura):

| Ensaio | Canais | `M` | 1ª varredura | Tempo/varredura | Taxa | ms/canal |
|--------|-------:|----:|-------------:|----------------:|-----:|---------:|
| Overview (45–865 MHz) | 13120 | 2 | 38,51 s | **38,64 s** | 0,026 Hz | 2,95 |
| `frq00400` | 400 | 2 | 1,13 s | **1,184 s** | 0,845 Hz | 2,96 |
| `frq00400` | 400 | 1 | — | **0,784 s** | 1,276 Hz | 1,96 |

Conclusões:

- O custo é linear no número de canais: `M2` ≈ 2,95 ms/canal (≈ 0,95 ms de
  overhead sobre o delay de 2 ms); `M1` ≈ 1,96 ms/canal.
- Um overview de banda completa (13120 canais) leva ~39 s; a tabela de 400
  canais leva ~1,2 s — cerca de 33× mais rápida.
- `number_of_sweeps_per_second=2` **não é atingível** com 400 canais neste
  firmware: o mínimo observado é ~1,28 Hz (`M1`), e `M1` falhou em regime
  contínuo de 10 s (P2 alternando Stop/Start).

Evidências: `rescue/evidence/20261128T234916Z-sweep-timing/` (`ovs/`,
`frq400/`, `frq400_m1/`).

### 2.12 Agenda de 24 h, gravação FITS+HDF5 e overview real

Para atender à operação de 24 h com 5 overviews por hora:

- **`output_format=both`**: `DataWriterEngine` grava FITS e HDF5 no mesmo
  ciclo, com caminhos (`_fits_current_path` / `_hdf5_current_path`) e
  sequências de grupos independentes. Um teste cobre a geração dos dois
  arquivos.
- **`overview_once` implementado**: `_acquire_overview_sweep()` envia
  `T0/M<delay>/F0<start>/L<n>/%4` + `P2`/`S1`, lê um sweep completo pelo parser
  `%4` e converte em `OVSItem`; `overview_once` pausa a aquisição contínua,
  grava `OVS_*.h5` e retoma.
- **Agendador corrigido**: na inicialização aplica apenas o grupo com o maior
  `t` já vencido (não reexecuta o histórico do dia) e limpa o conjunto de
  entradas na virada do dia UTC.
- **`config/scheduler_24h.cfg`**: 1 start (03:00 UTC = 00:00 local, UTC-3) +
  24 blocos × 5 overviews (`action 8`) = **120 overviews/dia**, com o mesmo
  horário repetido cinco vezes para execução sequencial.
- **`config/callisto.cfg`**: `outputformat=both`, `schedulefile=scheduler_24h.cfg`,
  `timerinterval=2` e parâmetros de overview (`45.0 MHz`, `13120` canais,
  `M2`).
- **Formato verificado** em `docs/overview_hdf5.md`: arquivos `OVS_*.h5` com
  grupos `OVERVIEW%05d` (`matrix` float64 `(1, nchan)`, `frequencies_mhz`,
  `timestamps_*`, `COLUMNS`) versus `CALLISTO_*.h5` com grupos `DATA%05d`.

Testes: 5 de seleção do agendador, 2 do overview (backend falso) e 2 do writer
(`both` e paths/rotação). Suíte em **130 testes**.

Pendências mantidas: `overview_continuous` (sequência contínua) e a
possibilidade de unificar dados e overview no mesmo HDF5.

### 2.13 Overview contínuo, HDF5 unificado e campanha de 30 min

- **`overview_continuous(count, interval_s)`**: executa `overview_once` em
  thread própria até `overview_off()`; cada ciclo pausa/retoma a aquisição.
- **`unified_hdf5=1`**: dados e OVS no mesmo arquivo `CALLISTO_*.h5`, com
  grupos `DATA%05d` e `OVERVIEW%05d` e rotação comum (teste dedicado).
- **`scripts/hw_campaign.py`** (stdlib): N overviews no início, aquisição
  contínua com o programa de frequências e N overviews no final.
- **`hw_make_products.py --campaign --unified`**: gera FITS e HDF5 unificado a
  partir da campanha.
- Teste sintético do pipeline unificado: FITS com `CONTENT`, HDF5 com
  1 grupo `DATA` + 2 grupos `OVERVIEW` no mesmo arquivo.

Suíte em **132 testes**; `ruff`/`mypy` limpos.

### 2.14 Campanha de 30 min com produtos unificados

Campanha executada em `bingo02` (`/dev/ttyUSB4`) em 2026-11-29:

| Fase | Resultado |
|------|-----------|
| 20 overviews iniciais | 39,4 s cada (≈ 13,1 min) |
| Aquisição contínua (`F0=860`, `L=400`, `M2`, 240 s) | **96 sweeps**, 2,492 s/sweep |
| 20 overviews finais | 39,4 s cada (≈ 13,1 min) |
| Total | **1819,8 s** (30,3 min) |

Produtos em `data/` (`hw_make_products.py --campaign --unified`):

- `CALLISTO_BINGO_20261129_002603.fits` — `DATA00000` `(96, 400)` uint8,
  `FREQ00000` (900–1292.562 MHz), `TIME00000` (96).
- `CALLISTO_BINGO_20261129_002603.h5` (8,8 MB) — **41 grupos**: `DATA00000`
  `(96, 400)` uint8 e `OVERVIEW00000…00039` `(1, 13120)` float64, com attrs
  `TYPE=SPECTRAL_OVERVIEW`, `COLUMNS`, `FILETIME`, etc.
- Overviews estáveis: min/max/média ≈ 189/219/214,5.

Correções feitas durante a geração: `--output` passou a ser o diretório de
dados (sem `data/data` aninhado) e o gerador usa `campaign.json` como fallback
quando `acquire/meta.json` não traz `created_utc`.

### 2.15 Novo layout HDF5: `beam_0/band_*`

O layout anterior (`DATA%05d`/`OVERVIEW%05d` com `matrix`/`frequencies_mhz`)
foi substituído por hierarquias por banda, com uma matriz única e eixo de tempo
append-only:

```
beam_0/band_0/astronomy_data/{data,frequency,time}   # programa de frequências
beam_0/band_1/astronomy_data/{data,frequency,time}   # spectral overview
```

- `data` = matriz redimensionável (`maxshape=(None, nchan)`, chunks de 1 linha);
- `frequency` fixo por banda; `time` em unix seconds (eixo implícito);
- **arquivo criado no início da medida** (`start_run`), append por sweep e
  gravação em blocos a cada `hdf5_flush_every` sweeps (`flush_hdf5`);
- **failsafe**: `STATE`, `CREATED_UTC`/`CLOSED_UTC`, `SWEEPS_COMMITTED` e
  `recover_astronomy()` truncando caudas incompletas/fora de ordem;
- FITS inalterado (`DATA`/`FREQ`/`TIME` em extensões).

Produtos da campanha regenerados em `data/`:

| Banda | `data` | `frequency` | `time` |
|-------|--------|-------------|--------|
| `band_0` | `(96, 400)` uint8 | `(400,)` | `(96,)` |
| `band_1` | `(40, 13120)` float64 | `(13120,)` | `(40,)` |

Testes: append em blocos e truncamento de cauda (134 no total).

### 2.16 Potência em dB e eixo do overview com o LO de 1760 MHz

Duas mudanças de contrato nos dados gravados:

1. **Saída em dB.** O detector de vídeo tem sensibilidade nominal de
   25,4 mV/dB; os dígitos de 8 bits do ADC passam a ser convertidos na
   gravação:

   $$P[\mathrm{dB}] = \mathrm{digits}\times\frac{\texttt{adc\_mv\_per\_count}}{\texttt{detector\_sens}} + \texttt{power\_offset\_db}$$

   Novas chaves em `callisto.cfg` (ambas já previstas no modelo de
   configuração): `[adc_mv_per_count]` (default `9.765625` mV/dígito) e
   `[power_offset_db]` (default `0.0`). Com os padrões o passo é
   **0,38447 dB por dígito** e o fundo de escala fica em **≈ 98,4 dB**.
   Consequências: `band_0/data` e `band_1/data` passam a `float32` e o
   `DATA00000` do FITS a `float32` (`BITPIX=-32`) com `BUNIT='dB'`,
   `DATAMIN`/`DATAMAX` calculados e os cards `DETSENS`, `ADCMV`, `POWOFFS`,
   `DBPERCNT`. A escala fica também em `DB_PER_COUNT` (atributo do arquivo),
   de modo que arquivos futuros possam ser reinterpretados. Arquivos antigos
   (`uint8`) não recebem mais append: o writer detecta a incompatibilidade de
   dtype, loga em nível 0 e não corrompe o arquivo.

   A escala foi fixada com as referências de bancada em `docs/refs/`
   (`Reeve-Monstein_CallistoGainSetting_SARA.pdf`): `Digits = (mV/2500) × 256`
   (⇒ 9,765625 mV/dígito) e 25,4 mV/dB medidos na tabela NA-TEST
   (PWM250: 1884 mV a −95 dBm → 2138 mV a −85 dBm). O mesmo documento
   recomenda fundo de céu em **meia escala (128 dígitos ≈ 1250 mV)**; a
   campanha de bancada opera em ~207–214 dígitos, então há pouca margem para
   bursts — vale reavaliar o `[agclevel]` (150) ou inserir atenuador.

   **Medição de 2026-11-29 (AGC 100 vs 150 vs 250).** `[agclevel]` foi reduzido
   para 100 e os scripts de bancada passaram a enviar `O<agc>` (antes o
   `hw_campaign.py` **não** enviava o comando, então o ganho da campanha era o
   que estivesse no receptor). Resultado da verificação em `bingo02`:

   | Ganho | aquisição (`F0=860`, 400 ch) | overview, 3 faixas |
   |---|---|---|
   | 100 | min 213–214 / max 216 / média 215,0 | 209,7 / 215,5 / 215,1 |
   | 150 | min 214 / max 217 / média 215,3 | — |
   | 250 | min 214 / max 217 / média 215,4 | 214,9 / 215,5 / 215,4 |

   O nível **não responde** ao ganho e fica achatado em ~215 dígitos em toda a
   banda (45–865 MHz no tuner), com o `U2` (tensão de AGC) variando apenas
   2,16–2,22 V entre PWM 100 e 250. Conclusão: o front-end está **saturado** e
   o AGC tem pouca autoridade nessa faixa de PWM. Antes de refazer a campanha
   de 30 min é preciso resolver a cadeia de entrada (atenuador de 10–20 dB,
   conferir estado da CalU/fonte de ruído e a conexão da antena); os dados
   atuais estão em compressão e não são radiometricamente utilizáveis.

   **Campanha de verificação com AGC 50 (2026-11-29).** Campanha de 27,4 min
   (20 OVS + 60 s + 20 OVS) com `--agc 50` e saída **apenas HDF5**
   (`hw_make_products.py --formats hdf5 --agc 50`). Resultado:

   | Métrica | AGC 100 | AGC 50 |
   |---|---|---|
   | mediana de `band_0` | 82,66 dB (215 díg.) | 82,28 dB (214 díg.) |
   | meia escala do ADC | 49,21 dB (128 díg.) | 49,21 dB (128 díg.) |
   | excesso sobre a meia escala | 33,5 dB | **33,1 dB** |

   Reduzir de 100 para 50 (o mínimo do firmware) mudou apenas 0,38 dB no nível
   mediano. Em compensação, o `band_1` **ganhou faixa dinâmica acima de
   1400 MHz** (região do tuner abaixo de ~360 MHz): apareceram quedas de 82,5
   para 72 dB (~1500 MHz) e 67,5 dB (~1700 MHz) que na campanha anterior
   estavam achatadas. Ou seja, o detector estava comprimido em praticamente
   toda a banda e o AGC não resolve: para chegar à meia escala é preciso
   **~33 dB de atenuação** na cadeia de entrada (ou encontrar a causa do
   excesso — LNA, fonte de ruído/CalU, entrada aberta).

   Os "notches" estreitos vistos no waterfall do `band_0` são **transitórios**
   (aparecem em varreduras isoladas e não sobrevivem à mediana no tempo), então
   são ruído impulsivo, não estrutura espectral.

2. **Eixo do spectral overview.** O sweep do overview é feito no tuner
   (45 → 864,94 MHz). Como o front-end usa um LO de **1760 MHz**, o eixo
   gravado passa a ser a frequência de céu, `RF = |LO - tuner|` — o mesmo
   critério já usado pelo programa de canais. Resultado: `band_1/frequency`
   vai de **1715,0 MHz** (canal 0) a **895,06 MHz** (último canal), decrescente
   em ordem de canal. Sem `[external_lo]` o eixo continua igual ao tuner.

Campanha de 30 min refeita em `bingo02` (1819,6 s: 20 OVS + 96 sweeps +
20 OVS) e produtos regenerados em dB:

| Banda | `data` | `frequency` | faixa |
|-------|--------|-------------|-------|
| `band_0` | `(96, 400)` float32 | `(400,)` | 900,000–1292,562 MHz (60,63–85,43 dB) |
| `band_1` | `(40, 13120)` float32 | `(13120,)` | 1715,0–895,06 MHz (70,87–87,40 dB) |

Testes: 154 no total, incluindo `tests/unit/domain/test_power.py`, a escrita em
dB nos dois backends e o eixo do OVS com `[external_lo]=1760`.

---

## 3. O que ficou pendente

| Item | Motivo |
|------|--------|
| Reestruturação de `domain/`, `infrastructure/config|logger|servers`, `application/*controller` | refactor de risco; deve ir em PRs pequenos |
| `settings.toml` | depende da decisão sobre `callisto.cfg` |
| Comando TCP `get` | exige definir o formato de dados no protocolo |
| Integração da CalU ao runtime (`calport`) | decisão de produto |
| Cobertura de `runtime.py` (42%) e `writers.py` (32%) | requer backend falso e arquivos temporários |
| Faixa calibrada 1300–1715 MHz | exige instrumentação de RF |

O `TODO.md` lista cada pendência com checkbox.
