#!/bin/bash
# Build a compact paper_v2.docx (<=20 pages, <=4 MB): JPEG figures, 11 pt body, 0.75 in margins.
set -e
cd "$(dirname "$0")/.."
B=docx_build
WIDTH=${WIDTH:-1400}
QUALITY=${QUALITY:-70}

mkdir -p $B/img
for f in $(grep -o 'includegraphics\[[^]]*\]{[^}]*}' paper_v2.tex | sed 's/.*{//;s/}//'); do
  sips -s format jpeg -s formatOptions $QUALITY --resampleWidth $WIDTH "$f" --out "$B/img/${f%.png}.jpg" >/dev/null
done

python3 $B/prep_docx.py

python3 - <<'PY'
import re, zipfile
B = "docx_build"
src = f"{B}/ref_default.docx"
files = {n: zipfile.ZipFile(src).read(n) for n in zipfile.ZipFile(src).namelist()}
s = files["word/styles.xml"].decode()
s = s.replace('<w:sz w:val="24" />\n        <w:szCs w:val="24" />', '<w:sz w:val="22" />\n        <w:szCs w:val="22" />')
s = s.replace('<w:spacing w:after="200" />', '<w:spacing w:after="60" />')
def style(sid, f):
    global s
    m = re.search(r'<w:style [^>]*w:styleId="%s".*?</w:style>' % sid, s, re.S)
    s = s[:m.start()] + f(m.group(0)) + s[m.end():]
style("BodyText", lambda x: x.replace('w:before="180" w:after="180"', 'w:before="40" w:after="60"'))
style("FirstParagraph", lambda x: x)
for sid, sz in [("Heading1", 28), ("Heading2", 24), ("Heading3", 22), ("Title", 34)]:
    style(sid, lambda x, sz=sz: re.sub(r'<w:sz w:val="\d+" />', f'<w:sz w:val="{sz}" />', x))
for sid in ("Heading1", "Heading2", "Heading3"):
    style(sid, lambda x: re.sub(r'<w:spacing w:before="\d+" w:after="\d+" />', '<w:spacing w:before="120" w:after="40" />', x))
for sid in ("Caption", "ImageCaption", "TableCaption", "Bibliography", "Abstract"):
    style(sid, lambda x: x.replace("</w:style>", '<w:rPr><w:sz w:val="18" /><w:szCs w:val="18" /></w:rPr></w:style>') if "<w:rPr>" not in x
          else re.sub(r'<w:sz w:val="\d+" />', '<w:sz w:val="18" />', x) if "<w:sz " in x
          else x.replace("<w:rPr>", '<w:rPr><w:sz w:val="18" /><w:szCs w:val="18" />', 1))
files["word/styles.xml"] = s.encode()
d = files["word/document.xml"].decode()
d = re.sub(r"<w:sectPr\s*/>|<w:sectPr>.*?</w:sectPr>",
           '<w:sectPr><w:pgSz w:w="12240" w:h="15840" /><w:pgMar w:top="1080" w:right="1080" w:bottom="1080" '
           'w:left="1080" w:header="720" w:footer="720" w:gutter="0" /></w:sectPr>', d, flags=re.S)
files["word/document.xml"] = d.encode()
with zipfile.ZipFile(f"{B}/ref.docx", "w", zipfile.ZIP_DEFLATED) as z:
    for n, v in files.items():
        z.writestr(n, v)
PY

pandoc $B/paper_v2_docx.tex -o paper_v2.docx --resource-path=. --reference-doc=$B/ref.docx
ls -la paper_v2.docx
