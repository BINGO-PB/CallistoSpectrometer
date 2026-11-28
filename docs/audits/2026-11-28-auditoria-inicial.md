# Auditoria inicial — 2026-11-28

**Escopo:** estado do repositório `BINGO-PB/callisto` antes e depois da rodada de
limpeza, com inventário de funcionalidades, entrypoints e dívidas técnicas.

**Método:** inspeção do histórico Git e do índice, leitura dos módulos de
`src/callisto/`, execução da suíte de testes (`PYTHONPATH=src python -m pytest`),
verificação do empacotamento (`pyproject.toml`, `MANIFEST.in`) e revisão da
documentação.

---

## 1. Sumário executivo

O pacote está funcional e testado (90 testes passando), mas o repositório estava
poluído com artefatos de build, caches, logs, binários e material de recuperação
de firmware — 162 arquivos versionados, dos quais cerca de metade não deveria
estar no Git. A documentação também apontava para módulos e arquivos
inexistentes.

Esta rodada deixou **69 arquivos versionados**, com `.gitignore` e
`.gitattributes` explícitos, licença corrigida (GPL-3.0-only), CI de testes em
3.10–3.13, Dependabot válido e material de recuperação consolidado em `rescue/`
(fora do versionamento).

| Indicador | Antes | Depois |
|-----------|-------|--------|
| Arquivos versionados | 162 | 69 |
| Caches/artefatos versionados (`__pycache__`, `.pyc`, `.egg-info`) | ~25 | 0 |
| Material de recuperação versionado (`rescue/`, `callisto_reborn/`, `firmware/`, `.rescueplan.md`) | presente | fora do Git |
| Licença declarada | `MIT AND (Apache-2.0 OR BSD-2-Clause)` | `GPL-3.0-only` (igual ao `LICENSE`) |
| CI | ausente | `pytest` 3.10–3.13 |
| Testes | 90 passando (com `PYTHONPATH=src`) | 90 passando (sem variável, via `pythonpath`) |

---

## 2. Funcionalidades existentes

| Funcionalidade | Módulo principal | Estado |
|----------------|------------------|--------|
| Daemon e-Callisto (puro-Python) | `src/callisto/runtime.py` (`_PythonDaemon`) | Implementado; fallback para o daemon C `ecallisto` quando instalado |
| Handshake e programação serial | `runtime.py` (`_serial_handshake`, `_build_acquisition_program`) | Implementado |
| Aquisição de varreduras (`P2`/`S0`, frames hex `%4`) | `runtime.py` (`_acquisition_loop`, `_extract_frames`) | Implementado |
| Escrita FITS | `infrastructure/writers.py` | Implementado |
| Escrita HDF5 | `infrastructure/writers.py` | Implementado |
| Overview espectral (pontual e contínuo) | `runtime.py` + `writers.py` | Implementado |
| Streaming ZeroMQ PUB | `infrastructure/zmq_pub.py` | Implementado (extra `[zmq]`) |
| Agendador (`scheduler.cfg`) | `runtime.py` + `application/config_loader.py` | Implementado |
| Socket TCP de controle | `runtime.py` + `application/control.py` | Implementado (exceto `get`) |
| Configuração INI (`callisto.cfg`) | `application/config_loader.py` | Implementado |
| Tabela de frequências e `[external_lo]` | `application/frequencies.py` | Implementado |
| Validação de configuração | `cli.py` (`test-config`) | Implementado |
| Controle da CalU (D25) | `application/calibration_controller.py` | Implementado (CLI + API) |
| Transporte serial síncrono | `infrastructure/sync_serial.py` | Implementado |
| Interface HTTP/REST | `src/callisto/api/` | **Não implementada** (pacote vazio) |

---

## 3. Entrypoints

| Entrypoint | Implementação | Observações |
|------------|---------------|-------------|
| `callisto` | `callisto.cli:main` | Subcomandos `daemon` (padrão) e `test-config` |
| `callisto --config PATH test-config` | `cli._test_config` | Valida arquivo, porta serial, diretórios e tabela de frequências |
| `callisto-calibration` | `callisto.calibration_cli:main` | **Novo** nesta rodada; CLI interativa da CalU |
| `python -m callisto` | `callisto/__main__.py` | Equivalente a `callisto` |
| `python -m callisto.calibration_cli` | `calibration_cli.main` | Equivalente a `callisto-calibration` |
| Socket TCP (`net_port`) | `runtime._server_loop` | `start`, `stop`, `overview`, `overview-continuous`, `overview-stop`, `quit` |

---

## 4. Mapa de módulos

| Módulo | Linhas | Papel |
|--------|-------:|-------|
| `runtime.py` | 820 | Daemon puro-Python, scheduler, socket TCP, aquisição |
| `infrastructure/writers.py` | 474 | FITS/HDF5/overview |
| `application/calibration_controller.py` | 463 | Protocolo e sequências da CalU |
| `cli.py` | 327 | CLI e validação de configuração |
| `infrastructure/sync_serial.py` | 277 | Transporte serial síncrono |
| `application/config_loader.py` | 266 | Parsers de `callisto.cfg`/`scheduler.cfg` |
| `calibration_cli.py` | 265 | CLI interativa da CalU |
| `application/frequencies.py` | 209 | Tabela de frequências e LO externo |
| `infrastructure/serial_backend.py` | 179 | Backend serial assíncrono |
| `domain/models.py` | 131 | Modelos Pydantic |
| `infrastructure/zmq_pub.py` | 128 | Publisher ZeroMQ |
| `infrastructure/ports.py` | 75 | `Protocol` de serial e writer |
| `application/control.py` | 67 | Protocolo textual do socket |
| `constants.py` | 50 | Constantes de protocolo/estado |
| `logging_utils.py` | 58 | Logging |
| Fachadas (`models`, `control`, `writers`, `serial_backend`, `zmq_pub`, `calibration_controller`) | 16–41 cada | Re-export de compatibilidade |
| `time_utils.py` | 13 | Helpers UTC |

---

## 5. Qualidade e empacotamento

- **Testes:** 90 testes; cobertura concentrada em `application/` e
  `infrastructure/`. `tests/integration/` e `tests/unit/domain/` contêm apenas
  `__init__.py`.
- **CI:** adicionado `.github/workflows/ci.yml` (matriz 3.10–3.13, instalação
  `pip install -e ".[test]"`, import do pacote e `pytest`).
- **Empacotamento:** `pyproject.toml` com `src` layout, `data-files` para
  configuração/exemplos; `MANIFEST.in` reescrito (o anterior citava `AUTHORS`,
  `COPYING`, `debian/` e `man/`, que não existem).
- **Dependabot:** estava com `package-ecosystem: "?"` (inválido); corrigido para
  `pip` e `github-actions`.
- **Licença:** `LICENSE` é GPLv3, mas o `pyproject.toml` declarava
  `MIT AND (Apache-2.0 OR BSD-2-Clause)`; alinhado para `GPL-3.0-only`.
- **Ambiente local:** `.venv` (Python 3.13) rodou a suíte; `venv/` (3.12) aponta
  para um checkout externo (`/home/lbarosi/code/callisto`) e não deve ser usado
  para validar este repositório.

---

## 6. Dívidas técnicas

| ID | Dívida | Evidência | Impacto | Prioridade |
|----|--------|-----------|---------|------------|
| D1 | Versão divergente | `pyproject.toml` = `1.0.0`; `callisto/__init__.py` = `1.2.0` | Publicação e `pip show` inconsistentes | **Alta** |
| D2 | `runtime.py` monolítico | 820 linhas; `_PythonDaemon` mistura I/O serial, parsing, scheduler e TCP | Difícil testar e evoluir | Média |
| D3 | `api/` vazio | pacote só com docstring | Promessa da arquitetura não cumprida | Baixa |
| D4 | `calport` não usado no runtime | `Config.calport` + loader, sem consumo | CalU não é orquestrada pelo daemon | Média |
| D5 | Comando TCP `get` fixo | `application/control.py` retorna `ERROR no data (yet)` | Protocolo incompleto | Média |
| D6 | Sem linter/type-check/cobertura no CI | workflow só roda `pytest` | Regressões de estilo/tipos passam | Média |
| D7 | Pastas de teste vazias | `tests/integration/`, `tests/unit/domain/` | Sinal de cobertura incompleta | Baixa |
| D8 | Dependência de exemplo não declarada | `examples/zmq_viewer.py` usa PyQt5/pyqtgraph | Exemplo falha em ambiente limpo | Baixa |
| D9 | Fallback `ecallisto` não declarado | `runtime._import_legacy_main` | Comportamento difere entre ambientes | Baixa |
| D10 | Docs dependem de material local | `docs/refs/`, `rescue/` fora do Git | Links quebrados em clone limpo (documentado) | Baixa |
| D11 | Evidências de recuperação sem backup versionado | `rescue/` fora do Git | Perda do histórico de bancada | **Alta** (processo) |
| D12 | Sem `CHANGELOG.md` | URL removida do `pyproject.toml` | Difícil rastrear versões | Baixa |
| D13 | `TODO.md` mistura spec e backlog | 12 KB de protocolo + pendências | Ambiguidade de prioridades | Baixa |
| D14 | Fachadas duplicam superfície pública | 6 módulos de re-export | Manutenção duplicada | Baixa |
| D15 | Cobertura parcial do `runtime.py` | testes focam frames/programa, não o laço completo | Regressões no ciclo de aquisição | Média |
| D16 | Build de docs não reproduzível | `docs/conf.py` exige Sphinx/MyST sem `requirements` | Documentação não é publicada | Baixa |

---

## 7. Ações executadas nesta rodada

### 7.1 Material de recuperação (fora do Git)

- Movidos para `rescue/`: `callisto_reborn/`, `firmware/` e `.rescueplan.md`
  (agora `rescue/rescueplan.md`).
- `rescue/`, `callisto_reborn/` e `firmware/` adicionados ao `.gitignore`.
- Ajustados os links internos afetados (`rescue/README.md`,
  `rescue/firmware/controller_relay/README.md`, `rescue/templates/evidence_log.md`)
  e os caminhos absolutos `/share/callisto_reborn/...` nos scripts de engenharia
  reversa, que agora usam o diretório do próprio script.

### 7.2 Limpeza do índice Git

Removidos do versionamento (mantidos no disco quando aplicável):

- `__pycache__/` e `*.pyc` (~25 arquivos);
- `callisto.egg-info/`;
- `config/log/ecallisto.log`;
- binários de documentação (`docs/*.pdf`, `docs/*.png`, `docs/*.gif`, agora em
  `docs/refs/` e ignorados);
- artefatos soltos `serial_msg.json`, `test_config.py`, `QUICKSTART_CalU.md`;
- código morto `config/settings.py` e `config/__init__.py` (pacote `config` não
  instalável e sem importadores; dependia de PostgreSQL, nunca usado).

### 7.3 Configuração do repositório

- `.gitignore` reescrito por categorias (Python, ambientes, runtime, recuperação,
  binários, editores).
- `.gitattributes` criado (normalização LF, binários marcados).
- `.github/workflows/ci.yml` criado.
- `.github/dependabot.yml` corrigido.
- `pyproject.toml`: licença `GPL-3.0-only`, classifiers 3.10–3.13,
  `pythonpath = ["src"]`, entrypoint `callisto-calibration`, URL de changelog
  removida.
- `MANIFEST.in` reescrito sem referências inexistentes.

### 7.4 Código e testes

- Removidos marcadores de revisão pendentes `LB:COMMENT::...` em
  `config_loader.py`, `domain/models.py`, `infrastructure/zmq_pub.py` e
  `runtime.py`.
- Corrigidas docstrings de `infrastructure/ports.py` que apontavam para
  `callisto.adapters.*` (módulo inexistente).
- `tests/unit/rescue/test_calu_restore.py` passa a pular quando
  `rescue/calu_restore.py` não existe (clone limpo sem material de recuperação).

### 7.5 Documentação

- `docs/architecture.md` reescrito (camadas, portas, ciclo do daemon, protocolo
  TCP, scheduler, CalU, convenções); `docs/ARCHITECTURE.md` duplicado removido.
- `README.md` reescrito: caminhos de configuração corretos, entrypoints,
  desenvolvimento, licença, material não versionado.
- `docs/index.md` reorganizado (visão geral, CalU, API, auditorias).
- `docs/calibration_quickstart.md` criado a partir do antigo `QUICKSTART_CalU.md`,
  com os comandos reais da CLI (o antigo citava `calibrate-hot`, inexistente).
- `docs/calibration_controller_guide.md` e `docs/api/*.md` corrigidos
  (`callisto.adapters.*` e `callisto.ports` → `callisto.infrastructure.*`).

---

## 8. Recomendações (próximos passos)

1. **D1** — fonte única de versão: ler `__version__` no build (ou
   `setuptools-dynamic-versioning`) e alinhar `pyproject.toml`.
2. **D2/D15** — extrair de `runtime.py` o laço de aquisição e o servidor TCP para
   `application/`/`infrastructure/`, com testes de integração usando backend
   serial falso.
3. **D4** — decidir se o daemon orquestra a CalU (`calport`); se sim, integrar
   `CalibrationController` ao ciclo de aquisição; se não, remover o campo ou
   documentar como reservado.
4. **D6** — adicionar `ruff` e `mypy` (ou `pyright`) ao CI; publicar cobertura.
5. **D11** — definir backup/sincronização própria de `rescue/` (repositório
   privado, armazenamento aprovado) já que sai do Git.
6. **D5** — implementar ou remover o comando `get` do protocolo TCP.
7. **D8/D9** — declarar extras (`[viz]` para PyQt5/pyqtgraph) e documentar a
   dependência opcional do daemon C `ecallisto`.

---

## Apêndice A — Material não versionado

| Caminho | Conteúdo | Onde está documentado |
|---------|----------|-----------------------|
| `rescue/` | Plano de recuperação, diagnósticos somente leitura, procedimentos D25, dumps de firmware, evidências, firmware de reposição | `rescue/README.md` |
| `docs/refs/` | Datasheets e gráficos (PDF/PNG/GIF) | `docs/index.md` |
| `config/data/`, `data/`, `overview/` | Dados de aquisição (HDF5) | `.gitignore` |
| `config/log/`, `log/` | Logs de runtime | `.gitignore` |

## Apêndice B — Comandos de verificação

```bash
# suíte de testes (sem instalar)
PYTHONPATH=src python -m pytest -q

# ou, em ambiente virtual
pip install -e ".[test]" && python -m pytest -q

# validação de configuração
callisto --config config/callisto.cfg test-config

# conferir que nada proibido está versionado
git ls-files | grep -E '(__pycache__|\.pyc$|\.egg-info|^rescue/|^firmware/|\.hex$|\.elf$)'
```
