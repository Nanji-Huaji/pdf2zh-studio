#!/usr/bin/env bash
set -euo pipefail
umask 077
cd -- "$(dirname -- "$0")"
config_file="$HOME/.config/pdf2zh-studio/server.env"
if [[ -r "$config_file" ]]; then
  set -a
  source "$config_file"
  set +a
fi
state_dir="${STUDIO_STATE:-$HOME/.local/state/pdf2zh-studio}"
python_bin="${STUDIO_PYTHON:-$HOME/miniconda3/envs/pdfmathtranslate/bin/python}"
if [[ -z "${STUDIO_PYTHON:-}" && -x "$PWD/.venv/bin/python" ]]; then
  python_bin="$PWD/.venv/bin/python"
fi
socket_path="$state_dir/studio.sock"
mkdir -p -m 700 "$state_dir"
exec 9>"$state_dir/start.lock"
flock -x 9
healthy() {
  curl -fsS --noproxy '*' --max-time 2 --unix-socket "$socket_path" http://localhost/api/health 2>/dev/null | grep -q '"pdf2zh-studio"'
}
if ! healthy; then
  if [[ ! -x "$python_bin" ]]; then
    echo '找不到服务器上的 Python 环境，请设置 STUDIO_PYTHON。' >&2
    exit 1
  fi
  exec 8>"$state_dir/service.lock"
  if flock -xn 8; then
    if [[ -S "$socket_path" ]]; then unlink "$socket_path"; fi
    STUDIO_STATE="$state_dir" nohup "$python_bin" -m uvicorn server:app --uds "$socket_path" --no-access-log \
      </dev/null >>"$state_dir/server.log" 2>&1 9>&- &
    printf '%s\n' "$!" >"$state_dir/server.pid"
  fi
  exec 8>&-
  for ((i=0; i<45; i++)); do
    if healthy; then break; fi
    sleep 0.3
  done
  if ! healthy; then
    echo "启动失败，日志位于 $state_dir/server.log" >&2
    exit 1
  fi
fi
printf '%s\n' "$socket_path"
