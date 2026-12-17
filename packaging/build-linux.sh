#!/usr/bin/env bash
# Build the frozen binary and Linux packages (.deb, .rpm, .tar.gz).
#
#   NFPM=/usr/local/bin/nfpm packaging/build-linux.sh 0.1.1
#
# Requires: pyinstaller, nfpm (https://github.com/goreleaser/nfpm).
# PDFTOALL_DIST_DIR / PDFTOALL_BUILD_DIR override output locations (default: inside repo).
set -euo pipefail

VERSION="${1:-$(python -c 'import pdftoall; print(pdftoall.__version__)')}"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
NFPM="${NFPM:-nfpm}"
DIST="${PDFTOALL_DIST_DIR:-$ROOT/dist}"
BUILD="${PDFTOALL_BUILD_DIR:-$ROOT/build}"
cd "$ROOT"

echo "== version $VERSION, $(uname -m) =="
# PyInstaller follows imports into optional neural engines if they happen to be
# installed in the build venv, pulling torch/transformers (GBs) into the binary.
HEAVY="$(python -c "import importlib.util as u; print(', '.join(m for m in ('torch', 'docling', 'marker', 'transformers') if u.find_spec(m)))")"
if [ -n "$HEAVY" ]; then
  echo "build environment has optional neural packages ($HEAVY); use a clean venv with only runtime deps + pyinstaller" >&2
  exit 1
fi
rm -rf "$BUILD/pyinstaller" "$DIST" "$BUILD/smoke"
mkdir -p "$DIST/packages" "$BUILD/smoke"

# --collect-all: python-pptx/python-docx ship .pptx/.docx templates inside the
# package; pdfminer ships cmap data. Missing any of them fails at runtime, not at
# build time, so they are all collected explicitly.
python -m PyInstaller \
  --noconfirm --clean --onedir --console \
  --name pdftoall \
  --paths src \
  --collect-all pdfplumber \
  --collect-all pdfminer \
  --collect-all pptx \
  --collect-all docx \
  --collect-all openpyxl \
  --collect-all fastapi \
  --collect-all starlette \
  --collect-all uvicorn \
  --collect-all pydantic \
  --hidden-import pdftoall.api \
  --distpath "$DIST" --workpath "$BUILD/pyinstaller" --specpath "$BUILD/pyinstaller" \
  packaging/pyinstaller_entry.py

BIN="$DIST/pdftoall/pdftoall"
echo "== smoke test =="
VERSION_TEXT="$("$BIN" --version)"
echo "$VERSION_TEXT"
case "$VERSION_TEXT" in
  *"$VERSION"*) ;;
  *) echo "frozen binary version mismatch: got '$VERSION_TEXT', expected $VERSION" >&2; exit 1 ;;
esac
"$BIN" info samples/quarterly-review.pdf
"$BIN" convert samples/quarterly-review.pdf -o "$BUILD/smoke"
for fmt in docx pptx xlsx; do
  test -s "$BUILD/smoke/quarterly-review.$fmt"
done
echo "smoke conversion ok (docx, pptx, xlsx)"

echo "== API smoke test =="
SMOKE_PORT="${PDFTOALL_SMOKE_PORT:-18765}"
"$BIN" serve --port "$SMOKE_PORT" > "$BUILD/serve.log" 2>&1 &
SERVE_PID=$!
API_OK=0
for attempt in $(seq 1 40); do
  if curl -fsS "http://127.0.0.1:${SMOKE_PORT}/health" >/dev/null 2>&1; then
    API_OK=1
    break
  fi
  sleep 0.25
done
kill "$SERVE_PID" 2>/dev/null || true
wait "$SERVE_PID" 2>/dev/null || true
if [ "$API_OK" != "1" ]; then
  echo "API smoke failed; log:" >&2
  cat "$BUILD/serve.log" >&2 || true
  exit 1
fi
echo "API smoke ok (pdftoall serve -> /health)"

cp "$ROOT/LICENSE" "$DIST/pdftoall/LICENSE"
python packaging/collect_licenses.py --output "$DIST/pdftoall/THIRD_PARTY_LICENSES.txt"

echo "== packages =="
python packaging/render_nfpm.py "$VERSION" > "$DIST/packages/nfpm.yaml"
for fmt in deb rpm; do
  "$NFPM" package -f "$DIST/packages/nfpm.yaml" -p "$fmt" -t "$DIST/packages/"
done
tar -czf "$DIST/packages/pdftoall-${VERSION}-linux-$(uname -m).tar.gz" -C "$DIST" pdftoall

ls -lh "$DIST/packages/"
