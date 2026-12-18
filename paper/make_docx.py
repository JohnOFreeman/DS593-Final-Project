#!/usr/bin/env python3
"""Build a Word (.docx) version of the report from main.tex.

    python paper/make_docx.py            # -> paper/Freeman_DS593_Final_Report.docx

Needs pandoc and a finished LaTeX build (main.aux supplies the figure,
table and section numbers, so run pdflatex twice first). Numbers come from
numbers.tex, exactly as in the PDF.
"""
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / "Freeman_DS593_Final_Report.docx"
TITLE = ("Did My \u201cReject All\u201d Do Anything? A Controlled, Verified Measurement "
         "of Browser Activity After Cookie-Consent Decisions")
FONT = "Times New Roman"


def latex_for_pandoc() -> str:
    t = (HERE / "main.tex").read_text(encoding="utf-8")
    nums = (HERE / "numbers.tex").read_text(encoding="utf-8")
    macros = {m.group(1): m.group(2) for m in
              re.finditer(r"\\newcommand\{\\(\w+)\}\{(.*)\}\s*$", nums, re.M)}
    m = re.search(r"\\newcommand\{\\CmpTableRows\}\{%\n(.*?)\}\n", nums, re.S)
    if m:
        macros["CmpTableRows"] = m.group(1)
    real = "\\realcrawltrue" in nums

    body = t[t.index(r"\maketitle") + len(r"\maketitle"):t.index(r"\end{document}")]
    keep = r"\1" if real else r"\2"
    body = re.sub(r"\\ifrealcrawl(.*?)\\else(.*?)\\fi", keep, body, flags=re.S)
    body = re.sub(r"\\ifrealcrawl(.*?)\\fi", r"\1" if real else "", body, flags=re.S)
    for k in sorted(macros, key=len, reverse=True):
        body = re.sub(r"\\" + k + r"(\{\})?(?![A-Za-z])", lambda _m, v=macros[k]: v, body)

    # cross-references, numbered as in the PDF
    labels = dict(re.findall(r"\\newlabel\{([^}]+)\}\{\{([^}]+)\}",
                             (HERE / "main.aux").read_text(encoding="utf-8")))
    body = re.sub(r"\\ref\{([^}]+)\}", lambda m: labels.get(m.group(1), "?"), body)

    def number_captions(env, word):
        nonlocal body

        def fix(m):
            blk = m.group(0)
            lab = re.search(r"\\label\{([^}]+)\}", blk)
            if lab and lab.group(1) in labels:
                blk = blk.replace(r"\caption{", r"\caption{" + f"{word} {labels[lab.group(1)]}: ", 1)
            return blk
        body = re.sub(r"\\begin\{" + env + r"\}.*?\\end\{" + env + r"\}", fix, body, flags=re.S)

    number_captions(r"figure\*", "Figure")
    number_captions("figure", "Figure")
    number_captions("table", "Table")
    body = body.replace(r"\begin{figure*}", r"\begin{figure}").replace(r"\end{figure*}", r"\end{figure}")
    body = re.sub(r"\\label\{[^}]+\}", "", body)

    # TikZ diagram -> pre-rendered image (figs/timeline.png)
    body = re.sub(r"\\begin\{tikzpicture\}.*?\\end\{tikzpicture\}",
                  lambda _m: r"\includegraphics[width=\linewidth]{figs/timeline.png}", body, flags=re.S)

    # citations -> [n] in bibliography order, and a plain reference list
    keys = re.findall(r"\\bibitem\{([^}]+)\}", body)
    body = re.sub(r"\\cite\{([^}]+)\}",
                  lambda m: "[" + ", ".join(str(keys.index(k.strip()) + 1)
                                            for k in m.group(1).split(",")) + "]", body)
    bib = re.search(r"\\begin\{thebibliography\}.*?\\end\{thebibliography\}", body, re.S).group(0)
    items = re.split(r"\\bibitem\{[^}]+\}", bib)[1:]
    items[-1] = items[-1].replace(r"\end{thebibliography}", "")
    refs = "\\section*{References}\n" + "\n\n".join(
        f"[{i + 1}] " + " ".join(x.split()) for i, x in enumerate(items))
    body = re.sub(r"\{\\footnotesize\s*\\begin\{thebibliography\}.*?\\end\{thebibliography\}\}",
                  lambda _m: refs, body, flags=re.S)

    body = re.sub(r"(?<!\\)\$(.+?)(?<!\\)\$", lambda m: math_to_text(m.group(1)), body, flags=re.S)
    body = re.sub(r"\\paragraph\{([^}]*)\}", r"\\textbf{\1}", body)
    body = re.sub(r"\\setlength\{\\tabcolsep\}\{\d+pt\}", "", body)
    body = body.replace(r"\textcolor{red}{TBD}", "TBD")
    pre = ("\\documentclass{article}\n\\usepackage{graphicx}\\usepackage{booktabs}\n"
           "\\title{" + TITLE.replace("\u201c", "``").replace("\u201d", "''") + "}\n"
           "\\author{John Freeman \\\\ DS593 Privacy-Conscious Computer Systems}\n\\date{}\n"
           "\\begin{document}\n\\maketitle\n")
    return pre + body + "\n\\end{document}\n"


MATH_WORDS = {r"\\times": "\u00d7", r"\\approx": "\u2248", r"\\to": "\u2192",
              r"\\rightarrow": "\u2192", r"\\sim": "\u223c", r"\\dagger": "\u2020", r"\\max": "max",
              r"\\le": "\u2264", r"\\ge": "\u2265", r"\\,": "\u2009"}  # "\\%" stays escaped: a bare % starts a LaTeX comment


def math_to_text(m: str) -> str:
    """Simple inline math ($T$, $\\times$, $[T, T{+}20]$) as plain text, so Word
    shows ordinary characters instead of equation objects."""
    for k, v in MATH_WORDS.items():
        m = re.sub(k + r"(?![A-Za-z])", v, m)
    m = m.replace("^", "").replace("{", "").replace("}", "")
    if re.search(r"\\(?!%)", m):
        raise ValueError(f"unhandled math: {m}")
    m = m.strip()
    return r"\emph{" + m + "}" if re.fullmatch(r"[A-Za-z]", m) else m


from lxml import etree

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
q = lambda tag: f"{{{W}}}{tag}"

# Schema (child-element) order for the containers we touch or that pandoc
# writes out of order. Unknown children keep their relative place at the end.
ORDER = {
    "rPr": "rStyle rFonts b bCs i iCs caps smallCaps strike dstrike outline shadow emboss imprint "
           "noProof snapToGrid vanish webHidden color spacing w kern position sz szCs highlight u "
           "effect bdr shd fitText vertAlign rtl cs em lang eastAsianLayout specVanish oMath",
    "pPr": "pStyle keepNext keepLines pageBreakBefore framePr widowControl numPr suppressLineNumbers "
           "pBdr shd tabs suppressAutoHyphens kinsoku wordWrap overflowPunct topLinePunct autoSpaceDE "
           "autoSpaceDN bidi adjustRightInd snapToGrid spacing ind contextualSpacing mirrorIndents "
           "suppressOverlap jc textDirection textAlignment textboxTightWrap outlineLvl divId cnfStyle "
           "rPr sectPr pPrChange",
    "tblPr": "tblStyle tblpPr tblOverlap bidiVisual tblStyleRowBandSize tblStyleColBandSize tblW jc "
             "tblCellSpacing tblInd tblBorders shd tblLayout tblCellMar tblLook tblCaption tblDescription",
    "tcPr": "cnfStyle tcW gridSpan hMerge vMerge tcBorders shd noWrap tcMar textDirection tcFitText "
            "vAlign hideMark",
    "style": "name aliases basedOn next link autoRedefine hidden uiPriority semiHidden unhideWhenUsed "
             "qFormat locked personal personalCompose personalReply rsid pPr rPr tblPr trPr tcPr tblStylePr",
    "settings": "writeProtection view zoom removePersonalInformation removeDateAndTime "
                "doNotDisplayPageBoundaries displayBackgroundShape printPostScriptOverText "
                "printFractionalCharacterWidth printFormsData embedTrueTypeFonts embedSystemFonts "
                "saveSubsetFonts saveFormsData mirrorMargins alignBordersAndEdges "
                "bordersDoNotSurroundHeader bordersDoNotSurroundFooter gutterAtTop hideSpellingErrors "
                "hideGrammaticalErrors activeWritingStyle proofState formsDesign attachedTemplate "
                "linkStyles stylePaneFormatFilter stylePaneSortMethod documentType mailMerge "
                "revisionView trackRevisions doNotTrackMoves doNotTrackFormatting documentProtection "
                "autoFormatOverride styleLockTheme styleLockQFSet defaultTabStop autoHyphenation "
                "consecutiveHyphenLimit hyphenationZone doNotHyphenateCaps showEnvelope summaryLength "
                "clickAndTypeStyle defaultTableStyle evenAndOddHeaders bookFoldRevPrinting "
                "bookFoldPrinting bookFoldPrintingSheets drawingGridHorizontalSpacing "
                "drawingGridVerticalSpacing displayHorizontalDrawingGridEvery "
                "displayVerticalDrawingGridEvery doNotUseMarginsForDrawingGridOrigin "
                "drawingGridHorizontalOrigin drawingGridVerticalOrigin doNotShadeFormData "
                "noPunctuationKerning characterSpacingControl printTwoOnOne strictFirstAndLastChars "
                "noLineBreaksAfter noLineBreaksBefore savePreviewPicture doNotValidateAgainstSchema "
                "saveInvalidXml ignoreMixedContent alwaysShowPlaceholderText doNotDemarcateInvalidXml "
                "saveXmlDataOnly useXSLTWhenSaving saveThroughXslt showXMLTags alwaysMergeEmptyNamespace "
                "updateFields hdrShapeDefaults footnotePr endnotePr compat docVars rsids mathPr "
                "attachedSchema themeFontLang clrSchemeMapping doNotIncludeSubdocsInStats "
                "doNotAutoCompressPictures forceUpgrade captions readModeInkLockDown smartTagType "
                "schemaLibrary shapeDefaults doNotEmbedSmartTags decimalSymbol listSeparator",
}
ORDER = {k: {n: i for i, n in enumerate(v.split())} for k, v in ORDER.items()}


def sort_children(root):
    for tag, order in ORDER.items():
        for el in root.iter(q(tag)):
            if el.text and not el.text.strip():
                el.text = None
            elif el.text:            # stray text inside an element-only container
                el.text = None
            kids = list(el)
            for k in kids:          # stray text between elements (e.g. a lone ">")
                if k.tail and k.tail.strip():
                    k.tail = None
            keyed = sorted(enumerate(kids), key=lambda ik: (
                order.get(etree.QName(ik[1]).localname, len(order)) if isinstance(ik[1].tag, str) else len(order),
                ik[0]))
            for _, k in keyed:
                el.remove(k)
                el.append(k)


STYLE_SIZES = {  # style id -> (size in half-points, bold, italic, space before, after in twips)
    "Normal": (22, None, None, 0, 120), "BodyText": (22, None, None, 0, 120),
    "FirstParagraph": (22, None, None, 0, 120), "Compact": (22, None, None, 0, 60),
    "Abstract": (22, None, None, 0, 120), "Title": (36, True, None, 0, 120),
    "Author": (24, None, None, 0, 40), "Date": (22, None, None, 0, 0),
    "Heading1": (28, True, None, 280, 120), "Heading2": (24, True, None, 200, 80),
    "Heading3": (22, True, None, 160, 60), "Caption": (20, None, True, 40, 200),
    "TableCaption": (20, None, True, 120, 80), "ImageCaption": (20, None, True, 40, 200),
    "AbstractTitle": (24, True, None, 120, 80),
}


def child(parent, tag):
    el = parent.find(q(tag))
    if el is None:
        el = etree.SubElement(parent, q(tag))
    return el


def restyle(xml: bytes) -> bytes:
    root = etree.fromstring(xml)
    # one font, no theme fonts or theme colours, anywhere in the styles
    for rf in root.iter(q("rFonts")):
        rf.attrib.clear()
        for a in ("ascii", "hAnsi", "cs", "eastAsia"):
            rf.set(q(a), FONT)
    for c in root.iter(q("color")):
        c.attrib.clear()
        c.set(q("val"), "141414")
    for st in root.iter(q("style")):
        sid = st.get(q("styleId"))
        if sid not in STYLE_SIZES:
            continue
        sz, b, i, before, after = STYLE_SIZES[sid]
        rpr = child(st, "rPr")
        rf = child(rpr, "rFonts")
        for a in ("ascii", "hAnsi", "cs", "eastAsia"):
            rf.set(q(a), FONT)
        child(rpr, "color").set(q("val"), "141414")
        child(rpr, "sz").set(q("val"), str(sz))
        child(rpr, "szCs").set(q("val"), str(sz))
        if b:
            child(rpr, "b"); child(rpr, "bCs")
        if i:
            child(rpr, "i"); child(rpr, "iCs")
        ppr = child(st, "pPr")
        sp = child(ppr, "spacing")
        sp.set(q("before"), str(before)); sp.set(q("after"), str(after))
        if sid.startswith("Heading"):
            child(ppr, "keepNext")
    sort_children(root)
    return etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)


def fix_document(xml: bytes) -> bytes:
    root = etree.fromstring(xml)
    body = root.find(q("body"))
    sect = body.find(q("sectPr"))
    if sect is None:
        sect = etree.SubElement(body, q("sectPr"))
    for tag in ("pgSz", "pgMar"):
        for el in sect.findall(q(tag)):
            sect.remove(el)
    pg = etree.Element(q("pgSz")); pg.set(q("w"), "12240"); pg.set(q("h"), "15840")
    mar = etree.Element(q("pgMar"))
    for k, v in (("top", 1440), ("right", 1440), ("bottom", 1440), ("left", 1440),
                 ("header", 720), ("footer", 720), ("gutter", 0)):
        mar.set(q(k), str(v))
    sect.insert(0, mar); sect.insert(0, pg)
    # sectPr children order: ... pgSz, pgMar ... (headers/footers refs first)
    refs = [e for e in sect if etree.QName(e).localname in ("headerReference", "footerReference")]
    for e in refs:
        sect.remove(e)
    for e in reversed(refs):
        sect.insert(0, e)
    # "start" is not a valid table alignment in this schema version
    for jc in root.iter(q("jc")):
        if jc.get(q("val")) == "start":
            jc.set(q("val"), "left")
        elif jc.get(q("val")) == "end":
            jc.set(q("val"), "right")
    sort_children(root)
    return etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)


def fix_settings(xml: bytes) -> bytes:
    root = etree.fromstring(xml)
    sort_children(root)
    return etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)


def fix_numbering(xml: bytes) -> bytes:
    root = etree.fromstring(xml)
    for n in root.iter(q("nsid")):
        v = n.get(q("val"))
        if v and len(v) != 8:
            n.set(q("val"), v[-8:].rjust(8, "0"))
    return etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)


def fix_content_types(xml: bytes, names) -> bytes:
    """Declare every image extension used in word/media/."""
    s = xml.decode("utf-8")
    mime = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "gif": "image/gif"}
    exts = {n.rsplit(".", 1)[-1].lower() for n in names if n.startswith("word/media/")}
    for e in sorted(exts):
        if e in mime and f'Extension="{e}"' not in s:
            s = re.sub(r"(<Types[^>]*>)", lambda m: m.group(1) +
                       f'<Default Extension="{e}" ContentType="{mime[e]}"/>', s, count=1)
    return s.encode("utf-8")


def main():
    if not shutil.which("pandoc"):
        sys.exit("pandoc is required: https://pandoc.org/installing.html")
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        src = tmp / "report.tex"
        src.write_text(latex_for_pandoc(), encoding="utf-8")
        raw = tmp / "raw.docx"
        subprocess.run(["pandoc", str(src), "-f", "latex", "-t", "docx", "--number-sections",
                        f"--resource-path={HERE}", "-o", str(raw)], check=True)
        fixers = {"word/styles.xml": restyle, "word/document.xml": fix_document,
                  "word/settings.xml": fix_settings, "word/numbering.xml": fix_numbering}
        with zipfile.ZipFile(raw) as zin, zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as zout:
            names = zin.namelist()
            for item in zin.infolist():
                if item.filename.endswith("/"):
                    continue  # no folder entries
                data = zin.read(item.filename)
                if item.filename in fixers:
                    data = fixers[item.filename](data)
                elif item.filename == "[Content_Types].xml":
                    data = fix_content_types(data, names)
                zout.writestr(item, data)
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
