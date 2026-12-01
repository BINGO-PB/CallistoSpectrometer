# Modo batch: pipeline declarativo (`settings.toml`)

Além do agendador por horário (`scheduler.cfg`) e dos comandos do servidor TCP,
o daemon aceita um **pipeline declarativo**: um arquivo TOML lista, em ordem, as
etapas de uma sessão de observação — cada uma com modo de medição, estado da
cadeia de RF (`focuscode`), duração e gatilhos.

```bash
callisto-pipeline observations/uirapuru_first_run_aux_v1/settings.toml
callisto-pipeline settings.toml --dry-run          # só mostra o plano
callisto-pipeline settings.toml --only sky --yes   # uma etapa, sem esperar
```

## Formato

```toml
config = "callisto.cfg"          # callisto.cfg usado pela sessão

[pipeline.cold01]
measurement_mode = 3             # 3 = gravação contínua, 8 = spectral overview
antenna_mode = 37               # focuscode enviado como fs37
interval = 300
output = "hdf5"
prefix = "CALLISTO_"
trigger_start = "operator"      # operator | automatic
trigger_stop = "operator"

[pipeline.sky]
measurement_mode = 8
antenna_mode = 63
interval = 24
unit = "hours"                  # seconds (default) | minutes | hours
output = "hdf5"
trigger_start = "operator"
trigger_stop = "automatic"
```

### Campos de cada etapa

| Campo | Default | Descrição |
|---|---|---|
| `measurement_mode` | `3` | `3` gravação contínua, `8` spectral overview |
| `antenna_mode` | *(do cfg)* | `focuscode` 0–63, enviado como `fsxy` antes de cada programa |
| `interval` | `60` | duração da etapa |
| `unit` | `seconds` | `seconds`, `minutes` ou `hours` |
| `n_sweeps` | — | limite de varreduras (aplicável ao modo 8) |
| `output` | `hdf5` | `fits`, `hdf5` ou `both` |
| `prefix` | `CALLISTO_` | prefixo dos arquivos gerados |
| `trigger_start` | `automatic` | `operator` espera `Enter` antes de começar |
| `trigger_stop` | `automatic` | `operator` espera `Enter` antes de seguir |
| `instructions` | — | texto mostrado ao operador antes da etapa (carga/cabo) |

### Semântica de duração

- **Modo 3** (gravação contínua): roda por `interval`; `n_sweeps` é ignorado
  (registrado como aviso), porque a duração vem do relógio. A janela conta a
  partir do fluxo já iniciado, então o handshake/verificação da EEPROM do
  `start_recording()` não encurta a aquisição.
- **Modo 8** (overview): repete `overview_once` até completar `n_sweeps` **ou**
  até cumprir `interval`, o que vier primeiro — cada overview leva ~40 s, então
  `interval = 300` com `n_sweeps = 10` termina em ~300 s (7 overviews) ou em
  10 overviews (~400 s), conforme o limite que fechar primeiro. Se um overview
  não trouxer dados, a etapa é encerrada.

### `focuscode` e a CalU

`antenna_mode` é o **código de foco** do firmware (`fsxy`), que seleciona o
caminho de RF (antena, unidade de calibração e híbridos). Ver
`docs/configurations.md`: `01` Tcold, `02` Twarm, `03` Thot, `04` Tsky durante a
calibração, `00` e `05…63` Tsky em observação normal. Os valores usados nos
pipelines do BINGO são `37` (cold), `39` (hot) e `63` (céu).

O daemon envia sempre **dois dígitos por campo**
(`FS{focus:02d}{focus-1:02d}`, ex.: `FS0100`, `FS0302`, `FS6362`). No firmware
V1.8 o código é lido como os dois primeiros dígitos do argumento: `FS0100`
resulta em `FPUcodex=1`, enquanto o formato `%i%i` do `callisto.c` para códigos
de um dígito (`FS10`) resulta em `FPUcodex=10`. Por isso a forma com dois
dígitos é obrigatória para `01…09`.

Exemplo de campanha de calibração com as três cargas e gatilho de operador em
cada etapa: `observations/calibracao_ganho_v1/settings.toml`.

O `antenna_mode` **não** altera o `callisto.cfg`: o valor efetivo é enviado
como `fsxy` e gravado por varredura em `beam_0/band_*/astronomy_data/focuscode`
(com `agclevel` e `t_start`). O atributo de arquivo `FOCUSCOD` é o do primeiro
sweep; para separar cold/hot/sky num mesmo arquivo use a coluna `focuscode`
(ver `docs/overview_hdf5.md`). `-1` indica estado não registrado.

### Numeração dos arquivos

O nome é **`<prefix><INSTRUME>_<YYYYmmdd_HHMMSS>.<ext>`**, onde o carimbo é o
instante de **criação** do arquivo. O prefixo é a chave da sessão:

- **mesmo prefixo** → o arquivo corrente é reaproveitado (o `start_run`
  detecta que o prefixo não mudou e faz *append*); nenhum arquivo novo é
  criado, por mais etapas que se sucedam;
- **prefixo diferente** → fecha o arquivo corrente e abre um novo, já com o
  novo prefixo no nome.

Exemplo: `cold01` + `cold02` com `prefix = "CALLISTO_"` produzem **um único**
`CALLISTO_BINGO_20261129_112918.h5` com os dados e os overviews das duas
etapas. Com `cold` em `COLD_` e `hot` em `HOT_` saem dois arquivos:
`COLD_BINGO_<ts1>.h5` e `HOT_BINGO_<ts2>.h5`.

No modo batch a rotação por tempo (`[filetime]`) fica **desligada** — um
arquivo por prefixo, que é o que garante o comportamento acima. Isso vale
também para o FITS canônico do modo `legacy` (`filetime=0` = sem rotação). Para
reativar (arquivos fatiados a cada N segundos) use `callisto-pipeline --filetime N`.

## Execução

O executor percorre as etapas em ordem, aplicando para cada uma:

1. `trigger_start` (se `operator`, espera `Enter`);
2. `apply_step` — formato de saída, prefixo e `set_focus_code`;
3. a medição (modo 3 ou 8) até a duração/limite;
4. `trigger_stop`;
5. o resultado (`ok`, `interrompido`, `falha ao iniciar`).

Ao final grava `pipeline_summary.json` ao lado do `settings.toml`:

```json
{
  "generated_utc": "2026-11-29T12:00:00+00:00",
  "steps": [
    {"name": "cold01", "measurement_mode": 3, "antenna_mode": 37,
     "started_utc": "...", "finished_utc": "...", "elapsed_s": 300.0,
     "sweeps": 300, "status": "ok"}
  ],
  "total_elapsed_s": 300.0,
  "modes": ["gravacao continua"]
}
```

`Ctrl+C` interrompe a etapa corrente (fechando o arquivo HDF5 no modo 3) e
encerra o pipeline.

## Relação com os outros agendadores

| Mecanismo | Quando usar |
|---|---|
| `scheduler.cfg` | rotina diária recorrente (por horário UTC) |
| servidor TCP | controle manual/interativo durante a sessão |
| `settings.toml` (pipeline) | sequência de bancada com estados de calibração e gatilhos |
