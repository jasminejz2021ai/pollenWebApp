"""Write docx_build/paper_v2_docx.tex: paper_v2.tex with LaTeX's numbering made explicit for pandoc.

pandoc drops natbib citations, \\ref numbers, caption numbers and appendix letters when writing
Word, so these are resolved here from paper_v2.aux and the \\bibitem labels.
Needs an up-to-date paper_v2.aux (run pdflatex twice first).
"""
import os
import re
import string

B = "docx_build"
t = open("paper_v2.tex").read()

# figures: compressed JPEG copies, scaled down
t = re.sub(r"(\\includegraphics\[[^]]*\]\{)([^}]+)\.png\}", r"\1" + B + r"/img/\2.jpg}", t)
scale = float(os.environ.get("FIG_SCALE", "0.8"))
t = re.sub(r"\\includegraphics\[width=([0-9.]*)\\textwidth\]",
           lambda m: r"\includegraphics[width=%.2f\textwidth]" % (float(m.group(1) or 1) * scale), t)

labels = dict(re.findall(r"\\newlabel\{([^}]+)\}\{\{([^}]*)\}", open("paper_v2.aux").read()))

# citations from \bibitem[Author et al.(Year)]{key}
bib = {k: (a.strip(), y) for a, y, k in re.findall(r"\\bibitem\[(.+?)\((\d{4}[a-z]?)\)\]\{([^}]+)\}", t)}
def cite(m):
    keys = [k.strip() for k in m.group(2).split(",")]
    if m.group(1) == "t":
        return "; ".join(f"{bib[k][0]} ({bib[k][1]})" for k in keys)
    return "(" + "; ".join(f"{bib[k][0]}, {bib[k][1]}" for k in keys) + ")"
t = re.sub(r"\\cite([pt])\{([^}]+)\}", cite, t)

# headings: explicit numbers, letters after \appendix
out, sec, sub, subsub, appendix = [], 0, 0, 0, False
for line in t.split("\n"):
    if line.strip() == "\\appendix":
        appendix, sec = True, 0
        continue
    m = re.match(r"\\(section|subsection|subsubsection)\{(.*)\}(.*)$", line)
    if m:
        kind, title, rest = m.groups()
        if kind == "section":
            sec, sub, subsub = sec + 1, 0, 0
            num = string.ascii_uppercase[sec - 1] if appendix else str(sec)
            title = f"Appendix {num}: {title}" if appendix else f"{num} {title}"
        elif kind == "subsection":
            sub, subsub = sub + 1, 0
            title = f"{string.ascii_uppercase[sec - 1] if appendix else sec}.{sub} {title}"
        else:
            subsub += 1
            title = f"{sec}.{sub}.{subsub} {title}"
        line = f"\\{kind}*{{{title}}}{rest}"
    out.append(line)
t = "\n".join(out)

# equation numbers
n_eq = 0
def number_eq(m):
    global n_eq
    n_eq += 1
    lab = re.search(r"\\label\{([^}]+)\}", m.group(1))
    assert lab is None or labels[lab.group(1)] == str(n_eq), (lab.group(1), n_eq)
    return m.group(0).replace("\\end{equation}", f"\\qquad\\text{{({n_eq})}}\n\\end{{equation}}")
t = re.sub(r"\\begin\{equation\}(.*?)\\end\{equation\}", number_eq, t, flags=re.S)

# caption numbers
count = {"figure": 0, "table": 0}
def number_caption(m):
    env = m.group(1)
    count[env] += 1
    lab = re.search(r"\\label\{([^}]+)\}", m.group(0))
    assert lab is None or labels[lab.group(1)] == str(count[env]), (lab.group(1), count[env])
    return m.group(0).replace("\\caption{", f"\\caption{{\\textbf{{{env.capitalize()} {count[env]}.}} ", 1)
t = re.sub(r"\\begin\{(figure|table)\}.*?\\end\{\1\}", number_caption, t, flags=re.S)

# cross-references
t = re.sub(r"\\eqref\{([^}]+)\}", lambda m: f"({labels[m.group(1)]})", t)
t = re.sub(r"\\ref\{([^}]+)\}", lambda m: labels[m.group(1)], t)

open(f"{B}/paper_v2_docx.tex", "w").write(t)
print(f"{count['figure']} figures, {count['table']} tables, {n_eq} equations, {len(bib)} references")
