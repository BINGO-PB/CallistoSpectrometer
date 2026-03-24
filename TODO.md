# TODO Callisto

## ✅ Refatoração COMPLETA!
- [x] Remover todas as referências a ecallisto no código e na documentação
- [x] Remover manipulação de arquivos com `os` → substituir por `pathlib`
- [x] Remove legacy behaviour in `runtime.py`
- [x] Garantir comunicação serial: 115200 BPS, 8 bits, Parity None, Stop bits 1, Flow Control None
- [x] Aumentar LOGs em DEBUG para negociação serial
- [x] Incluir porta TCP em callisto.cfg com default (5000)
- [x] Detalhar lógica de `PythonDaemon`
- [x] Remove legacy wrappers (control.py e zmq_pub.py são compatibility facades)

## 🎯 Features Pendentes
- [ ] Refatorar opção `--config` para aceitar caminho (já funciona, pode melhorar)
- [ ] Implementar validações CLI:
  - [x] `callisto test-config` - validar configuração
  - [ ] `callisto init-callisto` - serial handshake e diagnostico
- [ ] Implementar daemonização com `--no-daemon` flag
- [ ] Suporte a variáveis de ambiente (CALLISTO_DATADIR, etc)

