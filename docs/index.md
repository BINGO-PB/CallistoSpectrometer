---
title: Callisto documentation
---

# Callisto

Daemon em Python para receptores e-Callisto, com arquitetura hexagonal,
escritores FITS/HDF5 e streaming opcional via ZeroMQ.

Esta documentação descreve a arquitetura, os arquivos de configuração, os
principais fluxos de runtime e uma referência mínima da API das camadas
hexagonais.

```{toctree}
:maxdepth: 2
:caption: Visão geral

architecture
configurations
protocol_reference
overview_hdf5
pipeline
```

```{toctree}
:maxdepth: 2
:caption: Unidade de calibração (CalU)

calibration_quickstart
calibration_controller_guide
```

```{toctree}
:maxdepth: 2
:caption: Referência da API

api/domain
api/application
api/ports
api/adapters
```

```{toctree}
:maxdepth: 2
:caption: Auditorias

audits/index
```

## Material não versionado

- `rescue/` — recuperação de firmware do controlador de calibração, evidências
  de bancada e firmware de reposição. Mantido apenas localmente (ver
  `rescue/README.md`).
- `docs/refs/` — datasheets e gráficos de referência (PDF/PNG/GIF), fora do git.

