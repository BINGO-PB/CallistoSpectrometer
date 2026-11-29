# Estrutura HDF5 (dados e spectral overview)

Layout único, com duas hierarquias por banda dentro de `beam_0`:

```
CALLISTO_<INSTRUME>_<YYYYmmdd_HHMMSS>.h5
└── beam_0/
    ├── band_0/                 # programa de frequências (aquisição)
    │   └── astronomy_data/
    │       ├── data        (N, nchan)      float32  dB
    │       ├── frequency   (nchan,)        float64  MHz
    │       └── time        (N,)            float64  (unix seconds)
    └── band_1/                 # spectral overview (OVS)
        └── astronomy_data/
            ├── data        (M, nchan_ovs)  float32  dB
            ├── frequency   (nchan_ovs,)    float64  MHz
            └── time        (M,)            float64  (unix seconds)
```

- `data` é **uma matriz única**; cada sweep faz *append* de uma linha.
- `time` é o eixo temporal implícito de cada banda (mesma ordem das linhas de
  `data`); não há dataset de tempo por sweep.
- `frequency` é fixo por banda (eixo de frequência do programa/overview).

## Unidade dos dados: dB

Os dígitos de 8 bits do ADC são convertidos para dB na gravação, usando a
sensibilidade do detector de vídeo:

$$
P\,[\mathrm{dB}] = \mathrm{digits}\times\frac{\texttt{adc\_mv\_per\_count}}
{\texttt{detector\_sens}} + \texttt{power\_offset\_db}
$$

| Chave | Default | Significado |
|---|---|---|
| `[detector_sens]` | `25.4` | sensibilidade do detector (mV/dB) |
| `[adc_mv_per_count]` | `9.765625` | passo do ADC: `Digits = (mV/2500)*256` |
| `[power_offset_db]` | `0.0` | offset aditivo (calibração absoluta) |

Com os padrões o passo é ≈ **0,38447 dB por dígito** e o fundo de escala
(256 dígitos = 2500 mV) fica em ≈ **98,4 dB**. A escala efetiva vai gravada
como atributo (`DB_PER_COUNT`) para que os arquivos antigos possam ser
reinterpretados.

Origem dos dois parâmetros (ver `docs/refs/`):

- **passo do ADC** — `Reeve-Monstein_CallistoGainSetting_SARA.pdf`, seção da
  figura 4: *"The log detector output in mV is converted into digits according
  to: `Digits = (mV/2500) x 256`"*. Meia escala = 128 dígitos = 1250 mV, valor
  recomendado para o fundo de céu (deixa margem para bursts solares).
- **sensibilidade** — mesma referência, tabela NA-TEST: com PWM250 o detector
  sai de 1884 mV (−95 dBm) para 2138 mV (−85 dBm), ou seja 25,4 mV/dB.

## Atributos

**Arquivo** (`/`): `LAYOUT="beam_band"`, `STATE` (`open`/`closed`),
`CREATED_UTC`, `CLOSED_UTC`, `INSTRUME`, `DATE-OBS`, `TIMEZONE`, `SAMPRATE`,
`NCHAN`, `FOCUSCOD`, `AGCLEVEL`, `CHGPUMP`, `CLOCKSRC`, `BUNIT="dB"`,
`DB_PER_COUNT`, `POWER_OFFSET_DB`, `DETECTOR_SENS`, `ADC_MV_PER_COUNT`.

**Grupo `astronomy_data`**: `BAND` (`band_0`/`band_1`), `NCHAN`, `BUNIT="dB"`,
`TIME_UNIT="unix_s"`, `SWEEPS_COMMITTED` (linhas já gravadas). Em `band_1`
também `LAYOUT="overview"` e `COLUMNS="frequency_mhz,power_db"`.

Arquivos gerados por versões anteriores (dados `uint8`, em *digits*) não
recebem *append*: o writer detecta a incompatibilidade de dtype e registra o
erro em nível 0, sem corromper o arquivo.

## Ciclo de vida

1. `DataWriterEngine.start_run(ts_us)` — cria o arquivo **no início da medida**
   com `beam_0/band_0/astronomy_data` (e recupera caudas incompletas se o
   arquivo já existir).
2. `write_data_buffer(...)` — acumula sweeps em memória e grava em **blocos** a
   cada `hdf5_flush_every` sweeps (`[hdf5_flush_every]=10` no `callisto.cfg`).
3. `save_overview_hdf5(points, ts_epoch)` — faz *append* imediato de uma linha
   em `band_1` (cada OVS fica persistido assim que é medido).
4. `close_run()` — descarrega o bloco pendente e marca `STATE="closed"`.

A rotação por `filetime` continua valendo: cada novo arquivo nasce com a mesma
estrutura.

## Failsafe / recuperação de crash

- Cada flush abre o arquivo, faz *append* e `flush()` antes de fechar; o que já
  foi gravado permanece íntegro se o processo morrer.
- `SWEEPS_COMMITTED` registra quantas linhas são válidas na última gravação.
- `recover_astronomy()` (chamado em `start_run` e antes de cada append) trunca
  `data`/`time` para o menor tamanho comum e corta a cauda a partir do primeiro
  ponto fora de ordem temporal — removendo linhas parciais de um crash.

## Modo não unificado

Sem `[unified_hdf5]=1`, o overview vai para `ovsdir/OVS_<INSTRUME>_<ts>.h5` com
a mesma estrutura (somente `beam_0/band_1`). Com `unified_hdf5=1`, dados e OVS
compartilham o arquivo `CALLISTO_*.h5` e a mesma rotação.

## FITS (inalterado na estrutura)

O FITS continua com `DATA00000`/`FREQ00000`/`TIME00000` em extensões separadas
(ver `docs/architecture.md`). O `DATA00000` agora é `float32` (BITPIX=-32) com
`BUNIT='dB'`, `DATAMIN`/`DATAMAX` calculados e os cards `DETSENS`, `ADCMV`,
`POWOFFS` e `DBPERCNT` documentando a conversão.

## Eixo do spectral overview e o LO externo de 1760 MHz

O sweep do overview é feito no **tuner** (`F0` = 45 MHz, 62,5 kHz por canal).
Quando o programa de frequências declara `[external_lo]`, o eixo gravado é a
frequência de céu (RF), pelo mesmo critério do programa de canais:

$$
\mathrm{RF} = |\mathrm{LO} - \mathrm{tuner}|
$$

Com `[external_lo]=1760` e a varredura de 45 a 864,94 MHz, o eixo de `band_1`
vai de **1715,0 MHz (tuner 45) até 895,06 MHz (tuner 864,94)** — ou seja,
decrescente em ordem de varredura. Sem `[external_lo]` o eixo fica igual ao
tuner.

Como `band_0` é gravado em frequência crescente, o writer **reordena cada
linha do OVS** para que `band_1/frequency` também seja monotônica crescente:
o consumidor nunca precisa inverter o eixo para plotar. Arquivos gerados antes
dessa ordenação (eixo decrescente) são normalizados na primeira gravação
seguinte — o eixo e todas as linhas já gravadas são invertidos uma vez, com
registro em nível 1 no log.

## Validação rápida

```bash
python - <<'PY'
import h5py
with h5py.File("data/CALLISTO_BINGO_YYYYmmdd_HHMMSS.h5") as f:
    print(dict(f.attrs))
    for band in ("band_0", "band_1"):
        g = f[f"beam_0/{band}/astronomy_data"]
        print(band, g["data"].shape, g["data"].dtype,
              g["frequency"].shape, g["time"].shape,
              g.attrs.get("SWEEPS_COMMITTED"))
PY
```
