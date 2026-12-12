#!/bin/bash
# Збирає обчислювальну частину Path of Building 2 (без GUI) і модель OCR у bin/ плагіна.
#  - PoB2: реліз за закріпленим тегом (sha256), обрізаний до src без картинок/Export, TreeData/*/tree.lua, runtime/lua;
#  - bin/pob/passives.lua: внутрішній id пасивки (.build BuildPlanner) → hash вузла дерева PoB (з repoe-fork, закріплений коміт);
#  - bin/tessdata/eng.traineddata: tessdata_fast за закріпленим комітом (sha256).
# Великі файли в git не комітимо — їх збирає CI (build.yml → build.sh). Завантаження кешуються в $POE2C_CACHE.
set -euo pipefail
cd "$(dirname "$0")/.."

POB_TAG="v0.25.0"
POB_SHA256="6a2f1cd9da8c508fd0eee8e0cba1385c52ed1f8876b82270f1d42ba655e576c2"
POB_URL="https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/archive/refs/tags/${POB_TAG}.tar.gz"
REPOE_COMMIT="5fd57bd592f1d08a9768e3283aa14ba7fbc71511"     # repoe-fork/poe2, «Export 1.0.0.2.8»
REPOE_SHA256="d868911b7d01f84a6c4ba812d388aebe75e86c93cfbabc79091eebe7d97801bb"
REPOE_URL="https://raw.githubusercontent.com/repoe-fork/poe2/${REPOE_COMMIT}/data/passive_skill_trees/Default.json"
TESS_COMMIT="87416418657359cb625c412a48b6e1d6d41c29bd"      # tesseract-ocr/tessdata_fast
TESS_SHA256="7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2"
TESS_URL="https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/${TESS_COMMIT}/eng.traineddata"

CACHE="${POE2C_CACHE:-${XDG_CACHE_HOME:-$HOME/.cache}/poe2c-build}"
mkdir -p "$CACHE"

sha_ok() { echo "$2  $1" | sha256sum -c --status - 2>/dev/null; }

fetch() {   # fetch URL SHA256 NAME → шлях у кеші
    local url="$1" sum="$2" out="$CACHE/$3"
    if [ -f "$out" ] && sha_ok "$out" "$sum"; then echo "$out"; return; fi
    curl -fsSL --retry 3 --retry-delay 5 -o "$out.part" "$url"
    if ! sha_ok "$out.part" "$sum"; then
        echo "sha256 не збігається: $url" >&2
        sha256sum "$out.part" >&2
        rm -f "$out.part"
        exit 1
    fi
    mv "$out.part" "$out"
    echo "$out"
}

POB_TGZ=$(fetch "$POB_URL" "$POB_SHA256" "pob2-${POB_TAG}.tar.gz")
REPOE_JSON=$(fetch "$REPOE_URL" "$REPOE_SHA256" "repoe-${REPOE_COMMIT:0:12}-Default.json")
TESS=$(fetch "$TESS_URL" "$TESS_SHA256" "eng-${TESS_COMMIT:0:12}.traineddata")

DEST="bin/pob"
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
tar -xzf "$POB_TGZ" -C "$TMP" --strip-components=1 \
    --wildcards '*/src/*' '*/runtime/lua/*' '*/LICENSE.md' \
    --exclude='*/src/Export' --exclude='*/src/Export/*' --exclude='*/src/Assets/*' \
    --exclude='*.png' --exclude='*.jpg' --exclude='*.webp' --exclude='*.zst' --exclude='*.dds' --exclude='*.json'

# TreeData: тільки tree.lua (+ legion); старі версії дерева лишаємо — їх просять старі збірки
find "$TMP/src/TreeData" -type f ! -name '*.lua' -delete
# не потрібні без GUI/оновлень
rm -f "$TMP/src/UpdateApply.lua" "$TMP/src/LaunchInstall.lua" "$TMP/src/LaunchServer.lua"

rm -rf "$DEST/src" "$DEST/runtime"
mkdir -p "$DEST"
mv "$TMP/src" "$DEST/src"
mv "$TMP/runtime" "$DEST/runtime"
cp "$TMP/LICENSE.md" "$DEST/LICENSE.md"
echo "$POB_TAG" > "$DEST/VERSION"

"${PYTHON:-python3}" - "$REPOE_JSON" "$DEST/passives.lua" <<'PY'
import json, re, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
ids = {}
for v in d["passives"].values():
    i, h = v.get("id"), v.get("hash")
    if isinstance(i, str) and isinstance(h, int) and re.fullmatch(r"[\w\-]+", i):
        ids[i] = h
with open(sys.argv[2], "w", encoding="utf-8") as f:
    f.write("-- Згенеровано tools/fetch_pob.sh з repoe-fork/poe2 (дані (c) Grinding Gear Games)\n")
    f.write("-- id пасивки в .build (PassiveSkills.Id) -> hash вузла дерева\nreturn {\n")
    for k in sorted(ids):
        f.write('["%s"]=%d,\n' % (k, ids[k]))
    f.write("}\n")
print("passives:", len(ids), file=sys.stderr)
PY

mkdir -p bin/tessdata
cp "$TESS" bin/tessdata/eng.traineddata

echo "PoB2 $POB_TAG → $DEST ($(du -sh "$DEST" | cut -f1)), tessdata → bin/tessdata"
