#!/usr/bin/env bash
# ReelForge setup for macOS (brew) and Linux (apt). Idempotent: safe to re-run.
# Installs missing uv / ffmpeg / git / Node LTS (asks before system-wide installs unless --yes), the pinned Python
# env, the web UI, model weights (size printed first), then runs `reelforge doctor`.
# Never installs GPU drivers or the CUDA toolkit.
#   ./setup.sh [--yes] [--with-inpaint] [--skip-models]
set -euo pipefail
cd "$(dirname "$0")"

YES=0; INPAINT=0; SKIP_MODELS=0
for a in "$@"; do
  case "$a" in
    --yes|-y) YES=1 ;;
    --with-inpaint) INPAINT=1 ;;
    --skip-models) SKIP_MODELS=1 ;;
    *) echo "unknown option $a"; exit 2 ;;
  esac
done

say() { printf '\033[36m==> %s\033[0m\n' "$*"; }
has() { command -v "$1" >/dev/null 2>&1; }
confirm() {
  [ "$YES" = 1 ] && return 0
  read -r -p "$1 [y/N] " ans; [[ "$ans" =~ ^([yY]|yes)$ ]]
}

OS="$(uname -s)"
pkg_install() {  # $1 = brew name, $2 = apt name, $3 = label
  if [ "$OS" = "Darwin" ]; then
    has brew || { echo "Homebrew is required: https://brew.sh"; exit 1; }
    confirm "Install $3 with brew?" || { echo "$3 is required"; exit 1; }
    brew install "$1"
  else
    has apt-get || { echo "Install $3 with your package manager and re-run."; exit 1; }
    confirm "Install $3 system-wide with apt (sudo)?" || { echo "$3 is required"; exit 1; }
    sudo apt-get update -y && sudo apt-get install -y "$2"
  fi
}

say "Checking prerequisites"
if ! has uv; then
  confirm "Install uv (user-level, ~/.local/bin) from astral.sh?" || { echo "uv is required"; exit 1; }
  curl -LsSf https://astral.sh/uv/install.sh | sh
  export PATH="$HOME/.local/bin:$PATH"
fi
has ffmpeg || pkg_install ffmpeg ffmpeg ffmpeg
has git || pkg_install git git git
if ! has node; then
  if [ "$OS" = "Darwin" ]; then pkg_install node nodejs "Node.js"; else pkg_install node nodejs "Node.js (use NodeSource for the current LTS if your distro's is old)"; fi
fi
echo "uv:     $(uv --version)"
echo "ffmpeg: $(ffmpeg -version | head -1)"
echo "node:   $(node --version)"

if has nvidia-smi; then
  echo "GPU:    $(nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv,noheader)"
elif [ "$OS" = "Darwin" ]; then
  echo "GPU:    Apple Silicon MPS will be used if available"
else
  echo "WARNING: no NVIDIA driver (nvidia-smi). Running on CPU. Driver: https://www.nvidia.com/Download/index.aspx (CUDA toolkit not needed)."
fi

say "Python 3.11 (user-level, via uv)"
uv python install 3.11

say "Python environment (pinned, from uv.lock)"
EXTRAS=(--extra paddle)
[ "$INPAINT" = 1 ] && EXTRAS+=(--extra inpaint)
uv sync --frozen "${EXTRAS[@]}"

say "Verifying PyTorch device"
uv run --no-sync python -c "import torch; d='cuda' if torch.cuda.is_available() else ('mps' if torch.backends.mps.is_available() else 'cpu'); print('torch', torch.__version__, '->', d)"

say "Web UI"
(cd ui && npm ci --no-audit --no-fund && npm run build)

if [ "$SKIP_MODELS" = 0 ]; then
  say "Model weights (sizes are printed before anything is fetched)"
  FLAGS=()
  [ "$INPAINT" = 1 ] && FLAGS+=(--with-inpaint)
  [ "$YES" = 1 ] && FLAGS+=(--yes)
  uv run --no-sync reelforge models download ${FLAGS[@]+"${FLAGS[@]}"}
fi

say "reelforge doctor"
uv run --no-sync reelforge doctor
