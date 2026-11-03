"""Write sts_build/paper_v2_sts.tex: paper_v2.tex laid out per the Regeneron STS 2027 research report rules.

Title page first, abstract alone on page 2, page numbers bottom right from the first page after the
abstract, Times 11 pt, 1.5 line spacing, 1 in margins, no links outside the bibliography, a credit
line under every figure and table, JPEG figures so the PDF stays under 4 MB.
"""
import os
import re

B = "sts_build"
t = open("paper_v2.tex").read()


def rep(a, b):
    global t
    assert t.count(a) == 1, a[:70]
    t = t.replace(a, b)


rep("\\usepackage{amsmath,amssymb,amsfonts}\n", "\\usepackage{amsmath}\n\\usepackage{newtxtext,newtxmath}\n")
rep("\\usepackage{hyperref}\n", "\\usepackage[hidelinks]{hyperref}\n")
rep("\\usepackage{natbib}\n", "\\usepackage[round]{natbib}\n")
rep("\\usepackage{caption}\n",
    "\\usepackage{caption}\n\\captionsetup{font={small,stretch=1}}\n"
    "\\usepackage{setspace}\n\\onehalfspacing\n"
    "\\usepackage{etoolbox}\n\\AtBeginEnvironment{table}{\\singlespacing}\n"
    "\\AtBeginEnvironment{thebibliography}{\\singlespacing}\n"
    "\\usepackage{fancyhdr}\n\\fancypagestyle{sts}{\\fancyhf{}\\fancyfoot[R]{\\thepage}"
    "\\renewcommand{\\headrulewidth}{0pt}}\n"
    "\\newcommand{\\credit}[1]{\\par\\smallskip{\\footnotesize\\itshape #1\\par}}\n")

# title page and abstract page
title = re.search(r"\\title\{(.+?)\}\n", t).group(1)
abstract = re.search(r"\\begin\{abstract\}\n(.+?)\n\\end\{abstract\}", t, re.S).group(1)
keywords = re.search(r"\\noindent\\textbf\{Keywords:\}(.+?)\n", t).group(1)
i = t.index("\\maketitle")
j = t.index("\\vspace{0.5cm}\n", i) + len("\\vspace{0.5cm}\n")
front = (
    "\\begin{titlepage}\n\\centering\n\\vspace*{2.5in}\n"
    "{\\Large\\bfseries " + title + "\\par}\n\\vspace{0.6in}\n"
    "{\\large Jasmine J. Zhang\\par}\n\\vspace{0.15in}\n"
    "Henry M. Gunn High School, Palo Alto, California\\par\n\\vfill\n"
    "\\end{titlepage}\n\n"
    "\\thispagestyle{empty}\n\\section*{Abstract}\n" + abstract + "\n\n"
    "\\medskip\\noindent\\textbf{Keywords:}" + keywords + "\n\n"
    "\\clearpage\n\\pagestyle{sts}\n\\pagenumbering{arabic}\n\\setcounter{page}{1}\n\n")
t = t[:i] + front + t[j:]

# links only in the bibliography
rep("Source code and campus data are available at \\url{https://github.com/jasminejz2021ai/pollenWebApp}, "
    "and the web application at \\url{https://pollen-web-app-seven.vercel.app/}.",
    "Source code and campus data are available in the project repository \\citep{zhang2026code}, "
    "and the web application is publicly accessible \\citep{zhang2026app}.")
rep("\\begin{thebibliography}{99}",
    "\\clearpage\n\\begin{thebibliography}{99}\n\n"
    "\\bibitem[Zhang(2026a)]{zhang2026code}\nJ.~J. Zhang.\n\\newblock pollenWebApp: source code and campus data.\n"
    "\\newblock \\url{https://github.com/jasminejz2021ai/pollenWebApp}, 2026.\n\n"
    "\\bibitem[Zhang(2026b)]{zhang2026app}\nJ.~J. Zhang.\n\\newblock Campus pollen web application.\n"
    "\\newblock \\url{https://pollen-web-app-seven.vercel.app/}, 2026.\n")

# credit line under every graphic
SIM = ("Graphic created for this project in Python (Matplotlib) from OpenFOAM v2606 simulations, 2026; "
       "plotting code written with generative-AI assistance.")
EQN = "Graphic created for this project in Python (Matplotlib) from the model equations, 2026."
CREDIT = {
    "fig:steady_urans": SIM, "fig:dirs": SIM, "fig:speeds": SIM, "fig:campus": SIM,
    "fig:plume_steady": SIM, "fig:lpt_snap": SIM,
    "fig:humidity_fw": EQN, "fig:phenology": EQN, "fig:wind_stability": EQN, "fig:species": EQN,
    "tab:windflow_3bldg": "Table created for this project from OpenFOAM v2606 simulation results, 2026.",
    "tab:sites": "Table created for this project from the simulation results of Sections 6 and 7, 2026.",
    "tab:pollen_physics": "Table created for this project, 2026; settling velocities computed from Eq.~(2).",
    "tab:emission": "Table created for this project, 2026; representative values, not calibrated against local counts.",
    "tab:species": "Table created for this project, 2026; season definitions following \\citet{bastl2018}.",
    "tab:pg": "Table created for this project, 2026; Pasquill--Gifford stability classes "
              "\\citep{pasquill1961,gifford1961}.",
}
seen = set()


def add_credit(m):
    lab = re.search(r"\\label\{([^}]+)\}", m.group(0)).group(1)
    seen.add(lab)
    end = "\\end{%s}" % m.group(1)
    return m.group(0).replace(end, "\\credit{%s}\n%s" % (CREDIT[lab], end))


t = re.sub(r"\\begin\{(figure|table)\}.*?\\end\{\1\}", add_credit, t, flags=re.S)
assert seen == set(CREDIT), set(CREDIT) ^ seen

t = re.sub(r"(\\includegraphics\[[^]]*\]\{)([^}]+)\.png\}", r"\1" + B + r"/img/\2.jpg}", t)
scale = float(os.environ.get("FIG_SCALE", "0.85"))
t = re.sub(r"\\includegraphics\[width=([0-9.]*)\\textwidth\]",
           lambda m: r"\includegraphics[width=%.2f\textwidth]" % (float(m.group(1) or 1) * scale), t)
t = t.replace("\\begin{figure}[H]", "\\begin{figure}[tbp]").replace("\\begin{table}[H]", "\\begin{table}[tbp]")
t = t.replace("\\appendix\n", "\\clearpage\n\\appendix\n", 1)
open(f"{B}/paper_v2_sts.tex", "w").write(t)
print("wrote", f"{B}/paper_v2_sts.tex")
