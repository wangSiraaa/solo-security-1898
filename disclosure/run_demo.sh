#!/usr/bin/env bash
# 受控按案披露：从合成旧季工表到保密岗回执的端到端演练。
#
# 阶段一（馆方承办机）：办理题面底单、变异请求列、重新报价、相互制约复办案，
#                       以及成环/季别/归档/空集四类退件；调回反例；打离线包。
# 阶段二（另一台离线机器）：把核算器与内卷复制到隔离临时目录，禁网、python -I，
#                       只凭内卷里的表规格独立重算，再核回执/封存条与篡改侦测。
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

CAB="$ROOT/cabinet/cases"
OUT="$ROOT/outbox"
STAGE="$(mktemp -d -t disclosure-offline-XXXXXX)"
trap 'rm -rf "$STAGE"' EXIT

# 产物可由本脚本完整重建，先清掉上一轮的内卷与回执
rm -rf "$ROOT/cabinet" "$ROOT/outbox"
mkdir -p "$CAB" "$OUT"

echo "================ 阶段一：馆方承办机核算 ================"
for cid in A B C D E F G H I; do
  echo "--- 办理 $cid ---"
  python3 clerk.py --cabinet "$CAB" --outbox "$OUT" run "$cid"
done

echo
echo "--- 换许可报价：对 A 内卷把丙改为一分（复用同一批合法填写）---"
python3 clerk.py --cabinet "$CAB" --outbox "$OUT" \
  requote "$CAB/case_A-two-fee-zero-count.json" --cost C=1 --new-id C-requote-from-A

echo
echo "--- 调证：甲单栏为何不够（内卷反例，不出馆）---"
python3 clerk.py witness "$CAB/case_A-two-fee-zero-count.json" A

echo
echo "--- 不留全量的办法：回溯式冲突对搜索（B 案全套许可 / A 案甲乙）---"
python3 - "$STAGE/spec_B.json" "$STAGE/spec_A.json" <<'PY'
import sys
from pathlib import Path
from disc_lib.specs import case_a_baseline, case_b_equality_request
from disc_lib.casefile import dump_json
Path(sys.argv[1]).write_bytes(dump_json(case_b_equality_request()))
Path(sys.argv[2]).write_bytes(dump_json(case_a_baseline()))
PY
python3 clerk.py pairsearch "$STAGE/spec_B.json" A B C
python3 clerk.py pairsearch "$STAGE/spec_A.json" A B

echo
echo "================ 阶段二：另一台离线机器独立复核 ================"
echo "暂存目录（模拟异机存储介质）：$STAGE"
mkdir -p "$STAGE/disclosure"
cp -r clerk.py disc_lib "$STAGE/disclosure/"
cp "$CAB"/case_*.json "$STAGE/disclosure/" 2>/dev/null || true
mkdir -p "$STAGE/outbox"
cp "$OUT"/receipt_*.json "$STAGE/outbox/" 2>/dev/null || true
cp "$OUT"/sealed_*.json "$STAGE/outbox/" 2>/dev/null || true

# 禁网：代理指向本地黑洞、解除代理变量；-I 隔离模式忽略环境与用户 site 包
OFFLINE_ENV=(env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY \
  http_proxy=http://127.0.0.1:9 https_proxy=http://127.0.0.1:9 \
  no_proxy=localhost NO_PROXY=localhost)

echo "--- 标准库审计：核算器不得 import 第三方库 ---"
grep -RhoE '^(from|import) [a-zA-Z_][a-zA-Z0-9_.]*' "$STAGE/disclosure/disc_lib" \
  "$STAGE/disclosure/clerk.py" | awk '{print $2}' | cut -d. -f1 | sort -u \
  > "$STAGE/imports.txt"
if grep -vE '^(__future__|argparse|copy|dataclasses|disc_lib|hashlib|itertools|json|pathlib|sys|tempfile|typing)$' \
     "$STAGE/imports.txt" | grep .; then
  echo "发现非标准库依赖，离线机器无法运行"; exit 1
fi
echo "OK: 仅依赖标准库（含本地包 disc_lib）"

cd "$STAGE/disclosure"
for case in case_*.json; do
  cid="${case#case_}"; cid="${cid%.json}"
  receipt=""; sealed=""
  [ -f "$STAGE/outbox/receipt_$cid.json" ] && receipt="--receipt $STAGE/outbox/receipt_$cid.json"
  [ -f "$STAGE/outbox/sealed_$cid.json" ] && sealed="--sealed $STAGE/outbox/sealed_$cid.json"
  echo "--- 离线复核 $cid ---"
  "${OFFLINE_ENV[@]}" python3 -I clerk.py verify "$case" $receipt $sealed
done

echo
echo "--- 篡改侦测：改动内卷一个私格实值，离线复核必须失败 ---"
python3 - "$PWD/case_A-two-fee-zero-count.json" <<'PY'
import json, sys
p = sys.argv[1]
data = json.load(open(p, encoding="utf-8"))
data["legal_fillings"][0]["cells"]["fee1"] = 99
json.dump(data, open(p, "w", encoding="utf-8"), ensure_ascii=False)
PY
set +e
"${OFFLINE_ENV[@]}" python3 -I clerk.py verify case_A-two-fee-zero-count.json
rc=$?
set -e
[ "$rc" -eq 1 ] && echo "OK: 篡改被离线复核识破（退出码 1）"

echo
echo "================ 产物位置 ================"
echo "内卷（申办者不可读）：$CAB"
echo "寄出回执/封存条：     $OUT"
echo "静态回执示例："
cat "$OUT/receipt_A-two-fee-zero-count.json"
echo
echo "封存条示例（B：全套许可也分不开请求）："
cat "$OUT/sealed_B-two-fee-equality-request.json"
echo
echo "全部完成。"
