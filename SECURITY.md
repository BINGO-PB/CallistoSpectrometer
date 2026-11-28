# Política de segurança

## Versões suportadas

Correções de segurança são aplicadas à série `1.x` mais recente.

| Versão | Suporte |
|--------|---------|
| 1.x    | :white_check_mark: |
| < 1.0  | :x: |

## Como reportar uma vulnerabilidade

**Não abra uma issue pública** para vulnerabilidades de segurança.

Envie um e-mail para **radiotelescopiobingo@df.ufcg.edu.br** com:

- descrição do problema e impacto potencial;
- versão do pacote (`python -c "import callisto; print(callisto.__version__)"`)
  e sistema operacional;
- passos para reproduzir ou prova de conceito;
- se possível, sugestão de correção.

Você pode esperar um acuse de recebimento em até 5 dias úteis. Se a
vulnerabilidade for aceita, combinaremos um prazo de correção e divulgação
responsável; se for recusada, explicaremos o motivo.

## Escopo

O projeto controla hardware de radioastronomia e abre portas seriais e um socket
TCP de controle. São de interesse especial:

- exposição do socket TCP de controle (`net_port`) fora de rede confiável;
- comandos seriais arbitrários enviados à CalU/receptor;
- leitura de arquivos de configuração e escrita em diretórios de dados/logs.

Relate qualquer comportamento inesperado nesses caminhos.
