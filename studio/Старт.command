#!/bin/bash
cd "$(dirname "$0")" || exit 1
bundled_python="$HOME/.cache/codex-runtimes/codex-primary-runtime/dependencies/python/bin/python3"
if [ -x "$bundled_python" ]; then
  python_bin="$bundled_python"
else
  python_bin=python3
fi

local_runtime="../../work/ollama"
base_url="http://127.0.0.1:11434"
if [[ " $* " != *" --api "* && -z "${LITERA_OLLAMA_URL:-}" ]]; then
  if ! curl --noproxy '*' -fsS --max-time 2 "$base_url/api/version" >/dev/null 2>&1 &&
     [ -x "$local_runtime/ollama" ] && [ -d "$local_runtime/models/manifests" ]; then
    OLLAMA_HOST=127.0.0.1:11434 OLLAMA_MODELS="$PWD/$local_runtime/models" "$local_runtime/ollama" serve &
    ollama_child=$!
    trap 'kill "$ollama_child" 2>/dev/null || true' EXIT
    for attempt in {1..30}; do
      curl --noproxy '*' -fsS --max-time 1 "$base_url/api/version" >/dev/null 2>&1 && break
      kill -0 "$ollama_child" 2>/dev/null || break
      sleep 0.25
    done
  fi
  if curl --noproxy '*' -fsS --max-time 2 "$base_url/api/version" >/dev/null 2>&1; then
    export LITERA_OLLAMA_URL="$base_url"
  fi
fi
"$python_bin" server.py --open-browser --port 0 "$@"
