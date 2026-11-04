# Relatório de diagnóstico do controlador da unidade de calibração

Anexar o `report.md` gerado por `rescue/diagnose_readonly.py` (motor) e completar
abaixo as conclusões humanas. Referencie arquivos e hashes da árvore de evidência.

## 1. Contexto da janela

- Data/hora (UTC) de início / fim:
- Operador / revisor:
- Host, kernel e distribuição:
- Estado do serviço Callisto no início (comando/evidência):

## 2. Dispositivos seriais encontrados

| Caminho persistente (by-id/by-path) | VID:PID | Serial | Caminho físico | Função confirmada |
|-------------------------------------|---------|--------|----------------|-------------------|
| | | | | |
| | | | | |

- Quantos tty existem? Está de acordo com o esperado (2 dispositivos)?
- Qual porta pertence ao Callisto e qual ao controlador da calibração? Como foi
  provado?
- Interface da calibração: USB CDC / adaptador USB-serial / outra:

## 3. Placa, MCU e bootloader

- Referência/serigrafia da placa:
- MCU observado (fotos em anexo):
- Cristal / clock:
- Bootloader e header ISP:
- Nível lógico e conversão de nível no cabo D-sub de 25 pinos:

## 4. Sondagem passiva (se realizada)

- Porta, baud, paridade e duração:
- Banner/respostas capturados (texto bruto):
- Risco de reset por DTR/RTS observado: sim/não

## 5. Memórias (referência; detalhar em `flash_record.md`)

- Flash: arquivo, tamanho, formato, SHA-256 — ou motivo de inacessibilidade
- EEPROM: arquivo, tamanho, formato, SHA-256 — ou motivo de inacessibilidade
- Fuses / lock bits / bootloader:

## 6. Riscos e limitações

- O que não foi possível acessar e por quê:
- Incertezas que impedem avançar:

## 7. Conclusão e decisão

- Resultado do Gate 1: `GO / NO-GO`
- Decisão: `NO-GO / ensaio de bancada / implantação / rollback`
- Justificativa e próximo passo:
- Aprovadores (nome / data):
