#!/bin/bash
# Build the Regeneron STS version of the paper (PDF only, <= 4 MB): sts_build/paper_v2_sts.pdf
set -e
cd "$(dirname "$0")/.."
B=sts_build
mkdir -p $B/img
for f in $(grep -o 'includegraphics\[[^]]*\]{[^}]*}' paper_v2.tex | sed 's/.*{//;s/}//'); do
  sips -s format jpeg -s formatOptions ${QUALITY:-85} --resampleWidth ${WIDTH:-1800} "$f" --out "$B/img/${f%.png}.jpg" >/dev/null
done
python3 $B/prep_sts.py
pdflatex -interaction=nonstopmode -output-directory=$B $B/paper_v2_sts.tex >/dev/null || true
pdflatex -interaction=nonstopmode -output-directory=$B $B/paper_v2_sts.tex >/dev/null || true
grep "Output written" $B/paper_v2_sts.log
grep -c "^!" $B/paper_v2_sts.log || true
ls -la $B/paper_v2_sts.pdf
