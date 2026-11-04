# Toolkit de recuperação do controlador da unidade de calibração

Este diretório transforma o [`../.rescueplan.md`](../.rescueplan.md) em um
procedimento executável por um operador, com registros e relatórios
padronizados. Leia o plano antes de começar: ele define os gates, os limites de
segurança e o estado atual (**NO-GO para gravação**).

## Princípios invioláveis

- **Diagnóstico é somente leitura.** Nenhuma ferramenta deste diretório grava
  flash, EEPROM, fuses ou lock bits por conta própria.
- **Nada de adivinhação.** Não inferir MCU, pinagem, baud rate ou função a partir
  de nome de arquivo ou de `/dev/ttyUSB0`. Identidade se prova com evidência.
- **Uma porta por vez.** Parar o daemon Callisto antes de abrir uma porta que ele
  possa estar usando.
- **Evidência antes de ação.** Backups de flash e de EEPROM vêm antes de
  qualquer escrita e cada etapa vai para o registro.

## Papéis

| Papel | Responsabilidade |
|-------|------------------|
| Operador | Executa scripts, coleta evidência, preenche registros |
| Revisor | Confere registros e hashes, valida o firmware candidato |
| Responsável de hardware | Aprova pinagem, níveis elétricos e cada gate |

## Início rápido

```bash
# 1. Verificar (não instala nada) se as ferramentas existem
bash rescue/install_tools.sh --check

# 2. Instalar o que faltar (pede sudo explicitamente)
bash rescue/install_tools.sh --install

# 3. Inventário e diagnóstico somente leitura -> grava em rescue/evidence/<data>/
python3 rescue/diagnose_readonly.py

# 4. (Opcional, com cautela) captura passiva de banner, somente leitura
#    ATENÇÃO: abrir a porta pode resetar a placa. Ver seção "Sondagem passiva".
python3 rescue/diagnose_readonly.py --passive-read /dev/serial/by-id/<id> --baud 9600
```

O diagnóstico cria:

```text
rescue/evidence/<AAAAmmddTHHMMSSZ>/
├── report.md      # relatório legível, pronto para anexar
├── report.json    # mesma informação em formato estruturado
└── raw/           # saída bruta de cada comando (auditoria)
```

`rescue/evidence/` é ignorado pelo Git; trate-o como dado de campo com permissões
restritas.

## Fluxo e gates

Cada gate exige evidência registrada. Nada avança sem aprovação explícita.

| Gate | Etapa | Ferramenta | Registro |
|------|-------|------------|----------|
| 0 | Preparação e autorização | — | `templates/gate_checklist.md` |
| 1 | Identificação de tty/placa | `diagnose_readonly.py` | `templates/diagnostic_report.md` |
| 2 | Backup de flash e EEPROM | `avrdude` (leitura) | `templates/flash_record.md` |
| 3 | Revisão do firmware candidato | revisão manual | `templates/gate_checklist.md` |
| 4 | Ensaio isolado em bancada | `avrdude` + bancada | `templates/flash_record.md` |

### Como usar os modelos

1. Copie o modelo para dentro do diretório de evidência da janela atual.
2. Preencha todos os campos; campos sem medição recebem `N/A` e o motivo.
3. Referencie arquivos e hashes pelo nome exato dentro da mesma árvore.
4. Anexe o `report.md` do diagnóstico como evidência do Gate 1.

```bash
cp rescue/templates/diagnostic_report.md rescue/evidence/<data>/
cp rescue/templates/evidence_log.md      rescue/evidence/<data>/
```

### Registro contínuo

Use `templates/evidence_log.md` como diário append-only da janela: cada comando,
cada resultado, cada desvio. Um registro sem horário e sem responsável não conta
como evidência.

## Sondagem passiva (opcional e com risco)

`--passive-read` abre a porta e **apenas lê** um banner por alguns segundos.
Abrir uma porta CDC/USB-serial costuma acionar DTR/RTS e **pode resetar a placa**,
o que explica por que ela é opcional e fica desligada por padrão. Regras:

- Só usar dentro do Gate 1, com o daemon Callisto parado.
- Nunca enviar `RESET`, comandos de relé, Peltier ou seleção de carga.
- Registrar baud, porta, duração e qualquer resposta observada no log.

## O que este toolkit NÃO faz

- Não compila nem seleciona o firmware candidato (ver Gate 3 no plano).
- Não grava flash nem EEPROM.
- Não altera fuses, lock bits ou regras `udev`.
- Não decide identidade de dispositivo: ele apresenta fatos e o operador/revisor
  conclui.

## Glossário de evidências mínimas

- Porta: caminho persistente (`/dev/serial/by-id` ou `by-path`), VID:PID,
  serial e caminho físico.
- Placa: referência/serigrafia, MCU, cristal, bootloader e fotos.
- Memórias: tamanho, formato e SHA-256 de cada leitura (flash e EEPROM separados).
- Artefato: arquivo exato, ferramenta/compilador, flags e SHA-256.
- Teste: entrada, resposta, estado medido e resultado (passou/falhou).
