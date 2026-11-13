# Teste da fonte de ruído com analisador de espectro

Etapa funcional · D25 ligado à CalU · **Sem fonte externa** · Sem gravação de firmware

Este roteiro caracteriza a fonte de ruído da unidade de calibração observando a saída de RF
com um analisador de espectro no lugar do receptor. O objetivo é nomear os canais do
controlador (`r1…r12`) e medir o degrau de ruído de cada estado, sem injetar tensão por fora.

## 1. Estado de partida

- Firmware **v1.3** no Arduino Uno: `r1…r12` = D3…D14, ativo em alto; `rN` = posição física
  `modN-posM` (ver `evidence/20261027T171339Z/pin_mapping_confirmed.md`).
- Protocolo: 9600 8N1, `rN=0|1` terminado em CR, `s` = todos off, `v` = versão.
- Porta persistente:
  `/dev/serial/by-id/usb-Arduino_Srl_Arduino_Uno_55338343539351E0F110-if00`.
- Mapa de contatos **preliminar**: oito saídas de +14,7 V em D25 1…8, um par em cascata que
  libera o pino 14 (candidato a alimentação da fonte) e um relé de retorno no pino 12.
  Esse mapa veio da numeração antiga; a correlação com `r1…r12` ainda não está provada — é o
  que este teste resolve pela função.
- Modos documentados da CalU: Sky (A1), Cold (A2/50 Ω), Warm (+5 dB ENR) e Hot (+15 dB ENR).

## 2. Segurança

- **Meça a tensão DC na saída de RF da CalU antes de conectar o analisador.** Se houver
  qualquer DC, use *DC block*. Nunca conecte/desconecte o cabo de RF com sinal presente.
- Respeite o máximo de entrada do analisador. Na dúvida, use atenuador externo de 10–20 dB
  e confirme que ele cobre a faixa.
- CalU, controlador e analisador na mesma referência de terra.
- Fonte da CalU com limite de corrente; a saída de +15 V alimenta as bobinas e a fonte de
  ruído. Monitore aquecimento na primeira energização.
- O script desliga todos os relés a cada passo e ao sair, inclusive com Ctrl+C. Ainda assim,
  deixe a alimentação ao alcance para cortar em caso de anormalidade.
- Não deixe a fonte de ruído polarizada por longos períodos sem necessidade.

## 3. Bancada

```text
PC ──USB── CuC (Arduino Uno, v1.3) ──D25── CalU ──RF── SA
                                              (saída para o receptor)
```

- D25 conectado entre o controlador e a CalU, com o chicote original.
- Nenhuma carga adicional pendurada nos bornes; nada de pontas soltas.
- Se houver *breakout* do D25, ele permite medir o pino 14 sem abrir o conector — opcional.

## 4. Analisador de espectro

Configuração inicial (ajuste à faixa do receptor):

| Parâmetro | Valor sugerido |
| --- | --- |
| Center | 400 MHz (ou o centro da faixa de interesse) |
| Span | ≥ 200 MHz (varra largo na primeira passada) |
| RBW | 1 MHz |
| VBW | 10 kHz |
| Detector | RMS / average |
| Trace | média (20–50 varreduras), não max hold |
| Pré-amplificador | desligado |
| Reference level | −40 dBm |
| Marcador | frequência fixa; use *marker noise* (dBm/Hz) se disponível |

Registre a RBW usada: o valor em dBm do marcador só é comparável entre passos com a mesma
RBW. Uma captura de tela por estado ajuda na auditoria.

## 5. Execução

### 5.1 Pré-checagem sem cargas acionadas

```bash
# protocolo apenas (não energiza relés)
python3 rescue/bench_test_relay_controller.py --port /dev/serial/by-id/usb-Arduino_Srl_Arduino_Uno_55338343539351E0F110-if00
```

### 5.2 Varredura de um canal por vez

```bash
python3 rescue/noise_diode_test.py --freq 400
```

O script:

1. confirma o checklist de segurança e a versão do firmware;
2. registra o *baseline* com todos os relés desligados;
3. liga `r1…r12` um por vez, espera `--settle` (2 s por padrão), pede a leitura do marcador
   e desliga;
4. pergunta se deve entrar no console de combinações.

Aceita uma leitura por passo (`-95,2`) ou várias frequências (`200=-98,1; 400=-95,2`).
Ao final grava `noise_diode_test.json`, `noise_diode_test.md` e o transcrito serial em
`rescue/evidence/<UTC>/`.

### 5.3 Combinações (console)

```bash
python3 rescue/noise_diode_test.py --freq 400 --console
```

Comandos: `rN=1`, `rN=0`, `s`, `m` (registra leitura) e `q`.

Estratégia, em ordem:

1. **Achar o roteamento**: os canais que sozinhos já mudam o espectro (troca Sky ↔ Cold,
   degrau de atenuação) são as linhas que alimentam os relés de RF da CalU. Anote o efeito.
2. **Achar o intertravamento**: a fonte de ruído só deve ser liberada com **dois** canais
   fechados (o par em cascata do mapa de contatos). Comece pelos pares vizinhos no mesmo
   módulo (`r1+r2`, `r3+r4`, `r5+r6`, …), que é onde o par em cascata costuma estar.
3. **Achar hot/warm**: com o par fechado, percorra os demais canais um a um. O aparecimento
   de ruído largo identifica o canal de roteamento da fonte; o degrau entre estados
   identifica o diodo (5 dB ou 15 dB ENR).
4. Repita a leitura em 2–3 frequências para confirmar que o degrau é de banda larga, e não
   uma interferência ou produto de mistura.

Se houver *breakout* do D25, meça o pino 14 em tensão: o par que coloca +14,7 V nele é o
intertravamento. Isso reduz a busca no console.

## 6. Interpretação

Para uma fonte de ruído com ENR definido sobre 290 K, o degrau observado entre fonte
desligada (terminação em temperatura ambiente) e ligada é:

$$ENR = 10\log_{10}\frac{T_h - T_0}{T_0}
\qquad\Rightarrow\qquad
\Delta = 10\log_{10}\left(1 + 10^{ENR/10}\right)$$

| ENR nominal | Degrau esperado (fonte quente vs. fria a 290 K) |
| --- | --- |
| 5 dB | ≈ +6,2 dB |
| 15 dB | ≈ +15,2 dB |
| 20 dB | ≈ +20,0 dB |

- Degrau próximo de +6 dB → diodo **warm** (+5 dB ENR).
- Degrau próximo de +15 dB → diodo **hot** (+15 dB ENR).
- Sem degrau → o canal não alimenta a fonte, ou o caminho de RF ainda não seleciona ruído.
- Degrau comprimido (bem menor que o esperado) → o piso do analisador está dominando ou há
  atenuação no caminho; aumente a RBW ou reduza a atenuação de entrada, e registre a mudança.
- Degrau instável ou com espúrios → suspeitar de mau contato, fonte sobrecarregada ou
  intermodulação no analisador (verifique com atenuação externa).

## 7. Critérios de aceite

- [ ] Canal (ou par) que alimenta a fonte de ruído identificado e registrado.
- [ ] Canal de roteamento Sky/Cold identificado.
- [ ] Canal de roteamento Hot e Warm identificado, com degrau medido em ≥ 2 frequências.
- [ ] Leituras com RBW documentada, screenshots anexados e JSON/MD em `rescue/evidence/`.
- [ ] Nenhum estado deixou relé energizado ao final (`s` no transcrito).

## 8. O que este procedimento não faz

- Não injeta tensão externa nos diodos; toda alimentação vem da CalU pelo D25.
- Não grava firmware nem altera a pinagem.
- Não decide sozinho a semântica definitiva: a nomeação dos canais (`ant`, `cal`, `ns_hot`,
  `ns_warm`, …) só vale depois de repetida e revisada.

## 9. Registro

| Passo | Estado (relés) | Freq (MHz) | RBW | Leitura (dBm) | Δ vs baseline | Observação |
| --- | --- | --- | --- | --- | --- | --- |
| baseline | todos off | | | | — | |
| 1 | r1 | | | | | |
| 2 | r2 | | | | | |
| … | | | | | | |
| comb. 1 | rA + rB | | | | | |
| comb. 2 | rA + rB + rC | | | | | |
