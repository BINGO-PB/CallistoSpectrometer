# Formato do spectral overview e estrutura HDF5

Verificação do formato de gravação do OVS e do HDF5 de dados, conforme o
`DataWriterEngine` (`src/callisto/infrastructure/writers.py`) e o template
`docs/hdf5atrrbs.json`. Validado com `h5py` em 2026-11-28.

## Dados de aquisição (`CALLISTO_*.h5`)

- Arquivo: `CALLISTO_<INSTRUME>_<YYYYmmdd_HHMMSS>.h5` em `datadir`.
- Rotação por `filetime` (segundos).
- Um grupo por sweep: `DATA00000`, `DATA00001`, …

| Dataset | dtype | shape | Conteúdo |
|---------|-------|-------|----------|
| `matrix` | `uint8` | `(nsweeps, nchan)` | amostras (formato `%4`) |
| `frequencies_mhz` | `float64` | `(nchan,)` | eixo de frequência (céu) |
| `timestamps_unix_us` | `int64` | `(nsweeps,)` | tempo de cada sweep |
| `timestamps_utc` | `S32` | `(nsweeps,)` | ISO-8601 |

Atributos do grupo: `file_level_attributes` + `dataset_group_attributes` do
template (`INSTRUME`, `DATE-OBS`, `TIMEZONE`, `SAMPRATE`, `NCHAN`, `FOCUSCOD`,
`AGCLEVEL`, `CHGPUMP`, `CLOCKSRC`; `BUNIT`, `DATAMIN`, `DATAMAX`; eixos
`CTYPE*`/`CRVAL*`/`CRPIX*`/`CDELT*`).

## Spectral overview (`OVS_*.h5`)

- Arquivo: `OVS_<INSTRUME>_<YYYYmmdd_HHMMSS>.h5` em **`ovsdir`**.
- Rotação independente por `filetime`.
- Um grupo por overview executado: `OVERVIEW00000`, `OVERVIEW00001`, …

| Dataset | dtype | shape | Conteúdo |
|---------|-------|-------|----------|
| `matrix` | `float64` | `(1, nchan)` | amplitude do sweep de overview |
| `frequencies_mhz` | `float64` | `(nchan,)` | `F0 + i × 0,0625 MHz` |
| `timestamps_unix_us` | `int64` | `(1,)` | instante do overview |
| `timestamps_utc` | `S32` | `(1,)` | ISO-8601 |

Atributos do grupo:

- `COLUMNS = "frequency_mhz,amplitude"`;
- `overview_file_attributes` do template (`TYPE = SPECTRAL_OVERVIEW`,
  `TIMEZONE = UTC`, `FILETIME`, `AGCLEVEL`, `CLOCKSRC`, …);
- `extra_observatory_metadata` (OBS_*, FRQFILE, PWM_VAL, ORIGIN, TELESCOP,
  OBJECT, CONTENT, COMMENT).

## Comando de aquisição do OVS

`runtime.overview_once()`:

1. pausa a aquisição contínua (se ativa);
2. abre a serial e faz o handshake;
3. envia `T0`, `M<overview_delay_ms>`, `F0<overview_start_mhz>`,
   `L<overview_channels>`, `%4`, `P2`, `S1`;
4. lê exatamente `overview_channels` amostras `%4`;
5. converte em `OVSItem(freq, value)` e grava via `save_overview_hdf5`;
6. retoma a aquisição contínua.

Parâmetros em `callisto.cfg`:

```ini
[overview_start_mhz]=45.0
[overview_channels]=13120
[overview_delay_ms]=2
```

Tempo medido: `M2` ≈ 2,95 ms/canal → **~39 s** para 13.120 canais.

## Validação rápida

```bash
python - <<'PY'
import h5py
with h5py.File("overview/OVS_BINGO_YYYYmmdd_HHMMSS.h5") as f:
    for name, grp in f.items():
        print(name, {k: grp[k].shape for k in grp}, dict(grp.attrs))
PY
```

## Decisão pendente (TODO)

O `TODO.md` registra a possibilidade de **dados e overview no mesmo arquivo
HDF5**, em hierarquias próprias (`/DATA…` e `/OVERVIEW…`) com eixo temporal
contínuo e eixo de frequência constante. Hoje são arquivos separados
(`CALLISTO_*.h5` em `datadir` e `OVS_*.h5` em `ovsdir`). A unificação exige
definir o ciclo de rotação comum e não foi feita nesta rodada.
