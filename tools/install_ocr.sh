#!/usr/bin/env bash
# Installe Tesseract (fra + eng) et Poppler dans ./.ocr sans droits root — utilisé au build sur Render
# (environnement Python natif, sans apt-get install). Ne fait jamais échouer le déploiement : en cas d'échec,
# la conversion automatique des relevés scannés est simplement indisponible.
set -u
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DEST="$ROOT/.ocr"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
if [ -x "$DEST/usr/bin/tesseract" ]; then echo "[ocr] déjà installé"; exit 0; fi
command -v apt-get >/dev/null || { echo "[ocr] apt-get absent : conversion automatique indisponible"; exit 0; }

mkdir -p "$WORK/lists/partial" "$WORK/cache/archives/partial" "$WORK/debs"
OPTS=(-o Dir::State::Lists="$WORK/lists" -o Dir::Cache="$WORK/cache" -o Debug::NoLocking=1 -o APT::Sandbox::User=root)
apt-get "${OPTS[@]}" -qq update >/dev/null 2>&1 || { echo "[ocr] apt update impossible"; exit 0; }

WANT="tesseract-ocr tesseract-ocr-fra tesseract-ocr-eng tesseract-ocr-osd poppler-utils"
# dépendances récursives non installées sur l'image (on n'embarque jamais la libc ni libstdc++)
PKGS=$(apt-cache "${OPTS[@]}" depends --recurse --no-recommends --no-suggests --no-conflicts --no-breaks \
        --no-replaces --no-enhances $WANT 2>/dev/null | grep -E '^[a-z0-9]' | sort -u)
TODO=""
for p in $PKGS; do
  case "$p" in libc6|libc-bin|libgcc-s1|libstdc++6|debconf|dpkg|perl-base|tar) continue;; esac
  if [ -n "${OCR_FORCE:-}" ]; then TODO="$TODO $p"; else dpkg -s "$p" >/dev/null 2>&1 || TODO="$TODO $p"; fi
done
cd "$WORK/debs" && apt-get "${OPTS[@]}" -qq download $TODO >/dev/null 2>&1 || { echo "[ocr] téléchargement incomplet"; exit 0; }
mkdir -p "$DEST"
for d in "$WORK"/debs/*.deb; do dpkg -x "$d" "$DEST"; done

LIBS=$(find "$DEST/usr/lib" -type d | tr '\n' ':')
TD=$(find "$DEST/usr/share" -type d -name tessdata | head -1)
if PATH="$DEST/usr/bin:$PATH" LD_LIBRARY_PATH="$LIBS" TESSDATA_PREFIX="$TD" tesseract --list-langs 2>/dev/null | grep -q fra &&
   PATH="$DEST/usr/bin:$PATH" LD_LIBRARY_PATH="$LIBS" pdftoppm -v >/dev/null 2>&1; then
  echo "[ocr] Tesseract + Poppler installés dans .ocr"
else
  echo "[ocr] installation inutilisable : retirée"; rm -rf "$DEST"
fi
exit 0
