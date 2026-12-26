#!/bin/sh
# SPDX-License-Identifier: LicenseRef-BICAT-Proprietary
# Render the printable manual and quick reference to PDF and HTML.
# Build products; not committed.  Usage: tools/mkmanual.sh [outdir]   (default build/doc)
set -e
cd "$(dirname "$0")/.."
OUT="$(pwd)/${1:-build/doc}"
mkdir -p "$OUT"
FROM=markdown+yaml_metadata_block+pipe_tables

# pandoc is run from inside docs/, not the repo root, so that an image written as img/x.png resolves both
# here and for anyone reading docs/MANUAL.md in a markdown viewer. --resource-path does NOT fix this: the PDF
# is produced by weasyprint from pandoc's temporary HTML, and weasyprint resolves a relative src against its
# own working directory, which pandoc's flag never reaches. Rendering from the document's own directory is
# the one place both halves agree. OUT is absolute for the same reason.
render() {                       # render <STEM> <css> [extra pandoc args...]
    stem=$1; css=$2; shift 2
    ( cd docs
      pandoc "$stem.md" --from=$FROM --pdf-engine=weasyprint \
          --metadata=lang:en --css="$css" "$@" -o "$OUT/$stem.pdf"
      pandoc "$stem.md" --standalone --self-contained --from=$FROM \
          --metadata=lang:en --css="$css" "$@" -o "$OUT/$stem.html" )
    echo "  $OUT/$stem.pdf   $OUT/$stem.html"
}

render MANUAL   css/manual.css   --toc --toc-depth=2
render QUICKREF css/quickref.css
render PROGRAMMING_QUICKREF css/quickref.css
render DMR_CHANNELS_QUICKREF css/quickref.css
render INSTALL_GUIDE css/manual.css --toc --toc-depth=1
render FREQ_OFFSET css/manual.css
render SKYCOMMAND_MANUAL css/manual.css --toc --toc-depth=1
render SKYCOMMAND_QUICKREF css/quickref.css
