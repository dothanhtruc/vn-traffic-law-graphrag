#!/usr/bin/env bash
# M15: dựng demo trên máy GPU thuê TRẮNG (chạy ở local, Git Bash). Chạy lại được: bước đã xong thì
# nhanh (wheel/trọng số nằm trong cache máy thuê). In thời gian từng bước.
#
#   scripts/gpu/gpu.sh key config <IP> <cổng> [user] && scripts/gpu/gpu.sh key check
#   scripts/gpu/demo_up.sh            # dựng + chạy Gradio
#   scripts/gpu/demo_up.sh --bench    # dựng + chạy mọi câu mẫu (đo, ghi cache) thay vì mở UI
#   scripts/gpu/tunnel.sh --demo      # cửa sổ khác → http://127.0.0.1:7860
#   scripts/gpu/gpu.sh stop           # rồi TẮT MÁY trên trang aidev
#
# Trọng số tải bằng aria2c (hf_fetch.py) vì huggingface_hub/uv chậm trên aidev (CLAUDE.md mục 11);
# đúng repo@revision trong configs/, kiểm sha256.
set -euo pipefail
cd "$(dirname "$0")/../.."

case "${1:-}" in
    "") MODE=() ;;
    --bench) MODE=(--bench) ;;
    *) sed -n '2,12p' "$0"; exit 2 ;;
esac

GPU=scripts/gpu/gpu.sh
PY=(uv run --no-sync python)
HOST="$("${PY[@]}" -m scripts.serve_cmd remote ssh_host | tr -d '\r')"
SSH=(ssh -o BatchMode=yes "$HOST")
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
T0=$SECONDS
step() { echo "== [$((SECONDS - T0)) s] $*"; }

# File phải đẩy: đúng những file app đọc mà không có trong git (kiểm bằng audit hook khi viết).
PUSH=(
    data/graph/{nodes,edges_struct,edges_legal,nodes_semantic,edges_semantic}.jsonl
    data/index/{chunks.jsonl,manifest.json,bm25,faiss/aiteamvn-vi-emb-ft}
    data/processed/{unit_versions.jsonl,units_added.jsonl,amendment_todo.csv}
    results/m14-test/summary.json
)
for f in "${PUSH[@]}"; do [[ -e "$f" ]] || { echo "thiếu $f ở local" >&2; exit 1; }; done

step "môi trường dự án (embed + demo)"
"$GPU" setup --no-vllm --group embed --group demo --curl-wheels

step "venv vLLM"
VER="$("${PY[@]}" -c "from trafficlaw.llm.serve import load_serve_config as l; \
print(l('configs/serve.yaml').vllm_version)" | tr -d '\r')"
printf 'vllm==%s\nbitsandbytes\n' "$VER" > "$TMP/vllm.in"
uv pip compile -q "$TMP/vllm.in" --python-version 3.12 \
    --python-platform x86_64-manylinux_2_39 -o "$TMP/vllm.txt"
"${PY[@]}" scripts/gpu/wheel_urls.py --pypi --python 3.12 --requirements "$TMP/vllm.txt" \
    | tr -d '\r' > "$TMP/vllm.tsv"
"${SSH[@]}" 'mkdir -p ~/.cache/graphrag && cat > ~/.cache/graphrag/vllm.tsv' < "$TMP/vllm.tsv"
"${SSH[@]}" "VER=$(printf '%q' "$VER") bash -s" <<'REMOTE'
set -euo pipefail
export PATH="$HOME/.local/bin:$PATH"
V=~/.venvs/vllm; T=~/.cache/graphrag/vllm.tsv; W=~/.cache/graphrag/wheels-vllm
if [ -x "$V/bin/python" ] && [ "$("$V/bin/python" -c 'import importlib.metadata as m; print(m.version("vllm"))' 2>/dev/null)" = "$VER" ]; then
    echo "vLLM $VER đã có"
else
    mkdir -p "$W"
    awk -F'\t' -v w="$W" '{print $1; print "  out=" $3; print "  dir=" w}' "$T" > "$T.aria"
    aria2c -q -c -x16 -s16 -j4 --auto-file-renaming=false --max-tries=5 -i "$T.aria"
    awk -F'\t' -v w="$W" '{print $2 "  " w "/" $3}' "$T" | sha256sum -c --quiet -
    [ -x "$V/bin/python" ] || uv venv -q --python 3.12 "$V"
    awk -F'\t' -v w="$W" '{print w "/" $3}' "$T" |
        xargs uv pip install -q --python "$V/bin/python" --no-index --no-deps
    "$V/bin/python" -c 'import vllm; print("vLLM", vllm.__version__)'
fi
REMOTE

step "trọng số model"
"${PY[@]}" - > "$TMP/models.txt" <<'PY'
from trafficlaw.demo.config import load_demo_config
from trafficlaw.llm.serve import load_serve_config
from trafficlaw.retrieval.config import load_retrieval_config

d = load_demo_config("configs/demo.yaml")
r = load_retrieval_config("configs/retrieval.yaml")
m = load_serve_config("configs/serve.yaml").models["qwen3-14b-awq-shared"]
sc = r.system(d.config)
e, rr = r.spec(r.dense_key(sc)), r.reranker(r.reranker_key_for(sc))
print(f"{m.hf_repo}@{m.revision}")
print(f"{e.hf_repo}@{e.revision}")
print(f"{rr.hf_repo}@{rr.revision}")
print(f"{rr.count_tokenizer.hf_repo}@{rr.count_tokenizer.revision} --include tokenizer*"
      " --include special_tokens_map.json --include config.json --include sentencepiece*")
PY
"${SSH[@]}" 'cat > ~/.cache/graphrag/hf_fetch.py' < scripts/gpu/hf_fetch.py
tr -d '\r' < "$TMP/models.txt" | "${SSH[@]}" '
    set -ef; set -a; . ~/.config/graphrag/env; set +a
    while read -r spec; do /usr/bin/python3 ~/.cache/graphrag/hf_fetch.py $spec </dev/null; done'

step "dữ liệu"
"$GPU" push "${PUSH[@]}"

step "vLLM (qwen3-14b-awq-shared)"
"$GPU" serve qwen3-14b-awq-shared

step "demo ${MODE[*]:-}"
"${SSH[@]}" 'tmux kill-session -t job-demo 2>/dev/null; rm -f ~/GraphRAG/logs/demo.log; true'
"$GPU" run demo -- env HF_HUB_OFFLINE=1 uv run --no-sync python app/app.py "${MODE[@]}"
# chờ tối đa 10 phút; job thoát sớm → in log
"${SSH[@]}" 'for i in $(seq 1 300); do
    grep -qs "^sẵn sàng sau" ~/GraphRAG/logs/demo.log && { grep "^sẵn sàng" ~/GraphRAG/logs/demo.log; exit 0; }
    grep -qs "job demo kết thúc" ~/GraphRAG/logs/demo.log && { tail -n 40 ~/GraphRAG/logs/demo.log; exit 0; }
    sleep 2; done; echo "quá 10 phút" >&2; exit 1'
step "xong"
"$GPU" status
