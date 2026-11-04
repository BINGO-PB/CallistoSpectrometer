#!/usr/bin/env bash
# rescue/install_tools.sh
# Verifica/instala as ferramentas necessárias para inspecionar e (futuramente)
# programar o controlador AVR da unidade de calibração.
#
# Este script NUNCA abre portas seriais, NUNCA lê/grava memórias de dispositivo
# e NUNCA grava firmware. Ele apenas verifica/instala pacotes e informa
# permissões do usuário.
#
# Uso:
#   bash rescue/install_tools.sh --check     # (padrão) só verifica, não instala
#   bash rescue/install_tools.sh --install   # instala o que faltar (usa sudo)
#
# Copyright BINGO Collaboration
# Last modified: 2026-10-09

set -euo pipefail

MODE="check"

usage() {
    cat <<'EOF'
Uso: bash rescue/install_tools.sh [--check | --install]

  --check    (padrão) verifica ferramentas e permissões; não altera o sistema.
  --install  instala os pacotes que faltarem (requer sudo interativo).
  -h, --help mostra esta ajuda.
EOF
}

while [ $# -gt 0 ]; do
    case "$1" in
        --check) MODE="check" ;;
        --install) MODE="install" ;;
        -h|--help) usage; exit 0 ;;
        *) echo "Opção desconhecida: $1" >&2; usage; exit 2 ;;
    esac
    shift
done

# --- Detecção de distribuição ------------------------------------------------
DISTRO_ID=""
DISTRO_LIKE=""
if [ -r /etc/os-release ]; then
    # shellcheck disable=SC1091
    . /etc/os-release
    DISTRO_ID="${ID:-}"
    DISTRO_LIKE="${ID_LIKE:-}"
fi

case "$DISTRO_ID $DISTRO_LIKE" in
    *debian*|*ubuntu*) PKG_MGR="apt" ;;
    *fedora*|*rhel*|*centos*) PKG_MGR="dnf" ;;
    *arch*) PKG_MGR="pacman" ;;
    *suse*) PKG_MGR="zypper" ;;
    *) PKG_MGR="unknown" ;;
esac

# --- Ferramentas obrigatórias e seus pacotes ---------------------------------
REQUIRED_CMDS="avrdude lsusb udevadm sha256sum python3"

pkg_for() {
    # Nome do pacote por ferramenta e gerenciador; quase sempre iguais.
    case "$1" in
        python3) [ "$PKG_MGR" = "pacman" ] && echo "python" || echo "python3" ;;
        *) echo "$1" ;;
    esac
}

MISSING_PKGS=""
missing_count=0

echo "== Verificação de ferramentas (modo: $MODE) =="
echo "Distribuição: ${PRETTY_NAME:-desconhecida} (gerenciador: $PKG_MGR)"
echo

for cmd in $REQUIRED_CMDS; do
    if command -v "$cmd" >/dev/null 2>&1; then
        # Alguns utilitários (ex.: avrdude) usam -v em vez de --version.
        ver="$("$cmd" --version 2>&1 | grep -m1 . || true)"
        case "$ver" in
            *"invalid option"*|*"unrecognized option"*|*"usage"*|*"Usage"*)
                ver="$("$cmd" -v 2>&1 | grep -m1 . || true)" ;;
        esac
        printf '  [ok]      %-10s %s\n' "$cmd" "${ver:-presente}"
    else
        printf '  [faltando] %-9s\n' "$cmd"
        MISSING_PKGS="$MISSING_PKGS $(pkg_for "$cmd")"
        missing_count=$((missing_count + 1))
    fi
done

echo
echo "Opcional (não instalado por este script): arduino-cli (instalação manual)."
echo

# --- Comandos de instalação por gerenciador ----------------------------------
install_cmd() {
    local pkgs="$1"
    case "$PKG_MGR" in
        apt)    echo "sudo apt-get update && sudo apt-get install -y$pkgs" ;;
        dnf)    echo "sudo dnf install -y$pkgs" ;;
        pacman) echo "sudo pacman -S --needed$pkgs" ;;
        zypper) echo "sudo zypper install -y$pkgs" ;;
        *)      echo "" ;;
    esac
}

if [ "$missing_count" -eq 0 ]; then
    echo "Todas as ferramentas obrigatórias estão presentes."
else
    CMD="$(install_cmd "$MISSING_PKGS")"
    if [ -z "$CMD" ]; then
        echo "Gerenciador não reconhecido. Instale manualmente:$MISSING_PKGS" >&2
        exit 1
    fi
    echo "Pacotes faltantes:$MISSING_PKGS"
    echo "Comando sugerido:"
    echo "  $CMD"
    if [ "$MODE" = "install" ]; then
        echo
        echo "Executando instalação (pode solicitar senha)..."
        # shellcheck disable=SC2086
        eval "$CMD"
        echo "Instalação concluída; rode novamente com --check para confirmar."
    else
        echo
        echo "Modo --check: nada foi alterado. Use --install para instalar."
    fi
fi

# --- Permissões de acesso à porta serial -------------------------------------
case "$PKG_MGR" in
    pacman) SERIAL_GROUP="uucp" ;;
    *)      SERIAL_GROUP="dialout" ;;
esac

echo
echo "== Permissão de acesso à porta serial =="
echo "Grupo necessário: $SERIAL_GROUP"
if id -nG 2>/dev/null | tr ' ' '\n' | grep -qx "$SERIAL_GROUP"; then
    echo "  [ok] usuário '$(id -un)' já pertence ao grupo '$SERIAL_GROUP'."
else
    echo "  Usuário '$(id -un)' NÃO pertence a '$SERIAL_GROUP'."
    echo "  Para habilitar (requer logout/login depois):"
    echo "    sudo usermod -aG $SERIAL_GROUP $(id -un)"
fi
