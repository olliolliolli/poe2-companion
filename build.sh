#!/bin/bash
# Збирає PoE2-Companion.zip для Decky → Install Plugin from Zip.
set -e
cd "$(dirname "$0")"
if [ -f package-lock.json ]; then npm ci --no-audit --no-fund; else npm install --no-audit --no-fund; fi
npx tsc --noEmit -p .
npm run build
bash tools/fetch_pob.sh          # PoB2 без GUI → bin/pob, модель OCR → bin/tessdata (з кешем)
rm -rf out && mkdir -p "out/PoE2 Companion"
cp -r dist py_modules bin plugin.json package.json main.py README.md LICENSE "out/PoE2 Companion/"
rm -rf "out/PoE2 Companion/py_modules/__pycache__"
(cd out && zip -qr ../PoE2-Companion.zip "PoE2 Companion")
echo "Готово: $(pwd)/PoE2-Companion.zip"
