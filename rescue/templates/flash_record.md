# Registro de backup, gravação e rollback

Use este modelo para os gates 2 e 4, e para qualquer gravação no equipamento.
Preencha com medições reais; `avrdude` só depois de identificar alvo/programador
no Gate 1.

## Identificação (preencher antes de tudo)

- Data/hora (UTC):
- Operador / revisor / aprovador:
- Porta persistente usada:
- MCU/alvo confirmado (`-p`):
- Programador/interface (`-c`):
- Baud (`-b`) / tensão lógica:
- Ferramenta e versão (`avrdude -v`):

## Pré-gravação

| Item | Valor |
|------|-------|
| Daemon Callisto parado? (comando/evidência) | |
| Cargas desconectadas / estado seguro | |
| Backups presentes e legíveis | |
| Hash do artefato a gravar (SHA-256) | |

## Backup (Gate 2)

| Memória | Arquivo | Tamanho | Formato | SHA-256 | Leitura repetida OK? |
|---------|---------|---------|---------|---------|----------------------|
| Flash | | | | | |
| EEPROM | | | | | |

Comandos exatos de leitura:

```text
avrdude -p <alvo> -c <prog> -P <porta> -b <baud> -U flash:r:<arquivo>.hex:i
avrdude -p <alvo> -c <prog> -P <porta> -b <baud> -U eeprom:r:<arquivo>.hex:i
```

- Fuses / lock bits / bootloader registrados (sem alteração):
- Observações / exceção formal (se backup impossível):

## Gravação (somente flash; EEPROM/fuses exigem plano separado)

- Comando exato de gravação:
- Alvo/programador/baud usados:
- Resultado (`avrdude` saída resumida):
- Verificação pós-gravação (leitura/comparação, se suportada):

## Pós-gravação

| Verificação | Resultado |
|-------------|-----------|
| Identidade/versão confirmadas | |
| Estado seguro antes de reconectar cargas | |
| Smoke tests (comunicação/sensores, sem relés) | |
| Testes funcionais (sequência aprovada) | |
| EEPROM/fuses não alterados (confirmado) | |
| Serviço Callisto restaurado + handshake | |

## Rollback (se aplicável)

- Motivo / critério de abortagem acionado:
- Estado das cargas no momento do aborto:
- Dump restaurado (arquivo + SHA-256):
- Comando exato de restauração:
- Verificação pós-rollback (isolado):
- Aprovador do rollback:

## Encerramento

- Decisão final: `implantado / revertido / NO-GO`
- Próximo passo:
- Registros/anexos (report.md, fotos, logs):
