#!/bin/zsh
set -euo pipefail
server_alias="${STUDIO_SSH_HOST:-}"
host_file="$HOME/.config/pdf2zh-studio/ssh-host"
if [[ -z "$server_alias" && -r "$host_file" ]]; then
  server_alias="$(<"$host_file")"
fi
server_alias="${server_alias:-pdf2zh-server}"
local_port="${STUDIO_PORT:-7862}"
local_url="http://127.0.0.1:${local_port}"
healthy() {
  curl -fsS --noproxy '*' --max-time 3 "$local_url/api/health" 2>/dev/null | grep -q '"pdf2zh-studio"'
}
if ! healthy; then
  socket_path="$(ssh -o ConnectTimeout=12 -- "$server_alias" 'bash ~/code/pdf2zh-studio/serve.sh')"
  if ! healthy; then
    ssh -fNT -o ExitOnForwardFailure=yes -o ServerAliveInterval=30 -o ServerAliveCountMax=3 \
      -L "127.0.0.1:${local_port}:${socket_path}" -- "$server_alias"
  fi
  for i in {1..20}; do
    if healthy; then break; fi
    sleep 0.3
  done
fi
if ! healthy; then
  print -u2 '无法连接对页，请检查 SSH 连接或本地端口占用。'
  exit 1
fi
if [[ "${1:-}" == "--no-open" ]]; then print -r -- "$local_url"; else open "$local_url"; fi
