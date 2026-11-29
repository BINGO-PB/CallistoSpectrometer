# Estrutura HDF5 (dados e spectral overview)

Layout único, com duas hierarquias por banda dentro de `beam_0`:

```
CALLISTO_<INSTRUME>_<YYYYmmdd_HHMMSS>.h5
└── beam_0/
    ├── band_0/                 # programa de frequências (aquisição)
    │   └── astronomy_data/
    │       ├── data        (N, nchan)      uint8
    │       ├── frequency   (nchan,)        float64
    │       └── time        (N,)            float64 (unix seconds)
    └── band_1/                 # spectral overview (OVS)
        └── astronomy_data/
            ├── data        (M, nchan_ovs)  float64
            ├── frequency   (nchan_ovs,)    float64
            └── time        (M,)            float64 (unix seconds)
```

- `data` é **uma matriz única**; cada sweep faz *append* de uma linha.
- `time` é o eixo temporal implícito de cada banda (mesma ordem das linhas de
  `data`); não há dataset de tempo por sweep.
- `frequency` é fixo por banda (eixo de frequência do programa/overview).

## Atributos

**Arquivo** (`/`): `LAYOUT="beam_band"`, `STATE` (`open`/`closed`),
`CREATED_UTC`, `CLOSED_UTC`, `INSTRUME`, `DATE-OBS`, `TIMEZONE`, `SAMPRATE`,
`NCHAN`, `FOCUSCOD`, `AGCLEVEL`, `CHGPUMP`, `CLOCKSRC`.

**Grupo `astronomy_data`**: `BAND` (`band_0`/`band_1`), `NCHAN`,
`TIME_UNIT="unix_s"`, `SWEEPS_COMMITTED` (linhas já gravadas). Em `band_1`
também `LAYOUT="overview"` e `COLUMNS="frequency_mhz,amplitude"`.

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

## FITS (inalterado)

O FITS continua com `DATA00000`/`FREQ00000`/`TIME00000` em extensões separadas
(ver `docs/architecture.md`).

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
