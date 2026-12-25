"""Read and write Word, Excel, and PowerPoint files with Python alone.

These files are ZIP archives with XML inside. SAM handles their text, not their design.
Existing files are only added to: every other part of them stays byte for byte.
"""

from __future__ import annotations

import io
import re
import zipfile
from collections.abc import Callable
from pathlib import Path

# Only used on XML without a document type, so entities cannot be declared.
from xml.etree import ElementTree  # nosec B405
from xml.sax.saxutils import escape  # nosec B406

from sam.pc_control.errors import PCControlError

DOCUMENT_TYPES = (".docx", ".xlsx", ".pptx")
_MAX_PART = 30_000_000
_MAX_PARTS = 5_000
_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_S = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_P = "http://schemas.openxmlformats.org/presentationml/2006/main"
_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_RELS = "http://schemas.openxmlformats.org/package/2006/relationships"
_TYPES = "http://schemas.openxmlformats.org/package/2006/content-types"
_TYPE = "application/vnd.openxmlformats-officedocument."
_HEAD = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
_NUMBER = re.compile(r"-?(?:0|[1-9]\d{0,14})(?:\.\d{1,10})?\Z")


def _open(path: Path) -> zipfile.ZipFile:
    try:
        archive = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError) as exc:
        raise PCControlError(f"{path.name} is damaged or protected with a password.") from exc
    parts = archive.infolist()
    if len(parts) > _MAX_PARTS or sum(p.file_size for p in parts) > 4 * _MAX_PART:
        archive.close()
        raise PCControlError(f"{path.name} is too big to read.")
    return archive


def _part(archive: zipfile.ZipFile, name: str) -> bytes:
    """Read one part, but never more than the limit, whatever the archive says."""
    try:
        with archive.open(name) as source:
            data = source.read(_MAX_PART + 1)
    except (KeyError, RuntimeError, zipfile.BadZipFile) as exc:
        raise PCControlError("The document is not complete.") from exc
    if len(data) > _MAX_PART:
        raise PCControlError("The document is too big to read.")
    return data


def _parse(data: bytes) -> ElementTree.Element:
    if b"<!" in data.replace(b"<![CDATA[", b"").replace(b"<!--", b"") or b"\0" in data[:200]:
        raise PCControlError("The document has unusual content, so I don't open it.")
    try:
        return ElementTree.fromstring(data)  # noqa: S314  # nosec B314
    except ElementTree.ParseError as exc:
        raise PCControlError("The document is damaged.") from exc


def _numbered(archive: zipfile.ZipFile, pattern: str) -> list[str]:
    found = [(int(m[1]), n) for n in archive.namelist() if (m := re.fullmatch(pattern, n))]
    return [name for _, name in sorted(found)]


def read_document(path: Path) -> str:
    kind = path.suffix.lower()
    with _open(path) as archive:
        if kind == ".docx":
            body = _parse(_part(archive, "word/document.xml"))
            return "\n".join(_paragraph(p, _W) for p in body.iter(f"{{{_W}}}p")).strip()
        if kind == ".pptx":
            slides = []
            for number, name in enumerate(_numbered(archive, r"ppt/slides/slide(\d+)\.xml"), 1):
                lines = [_paragraph(p, _A) for p in _parse(_part(archive, name)).iter(f"{{{_A}}}p")]
                slides.append(f"[Slide {number}]\n" + "\n".join(line for line in lines if line))
            return "\n\n".join(slides)
        if kind == ".xlsx":
            return _read_sheets(archive)
    raise PCControlError(f"I can't read {kind} documents.")


def _paragraph(paragraph: ElementTree.Element, space: str) -> str:
    text = ""
    for node in paragraph.iter():
        if node.tag == f"{{{space}}}t":
            text += node.text or ""
        elif node.tag == f"{{{space}}}tab":
            text += "\t"
        elif node.tag == f"{{{space}}}br":
            text += "\n"
    return text


def _read_sheets(archive: zipfile.ZipFile) -> str:
    shared: list[str] = []
    if "xl/sharedStrings.xml" in archive.namelist():
        table = _parse(_part(archive, "xl/sharedStrings.xml"))
        shared = ["".join(t.text or "" for t in item.iter(f"{{{_S}}}t")) for item in table]
    sheets = []
    for number, name in enumerate(_numbered(archive, r"xl/worksheets/sheet(\d+)\.xml"), 1):
        rows = []
        for row in _parse(_part(archive, name)).iter(f"{{{_S}}}row"):
            cells: list[str] = []
            for cell in row.iter(f"{{{_S}}}c"):
                value = "".join(
                    t.text or "" for t in cell.iter() if t.tag in (f"{{{_S}}}v", f"{{{_S}}}t")
                )
                if cell.get("t") == "s" and value.isdigit() and int(value) < len(shared):
                    value = shared[int(value)]
                column = _column(cell.get("r", ""))
                cells += [""] * min(200, column - 1 - len(cells))
                cells.append(value)
            rows.append(" | ".join(cells))
        sheets.append(f"[Sheet {number}]\n" + "\n".join(rows))
    return "\n\n".join(sheets)


def _column(reference: str) -> int:
    number = 0
    for letter in re.sub(r"[^A-Z]", "", reference.upper())[:3]:
        number = number * 26 + ord(letter) - 64
    return number


# Writing


def _clean(text: str) -> str:
    """Escape text, without the control characters that XML does not allow."""
    return escape(re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]", "", text))


def _word_lines(text: str) -> str:
    """Turn lines into paragraphs. "# ", "## ", and "- " at the start work as in Markdown."""
    paragraphs = []
    for line in text.splitlines():
        size, bold = 22, False
        if match := re.match(r"(#{1,3}) +", line):
            line, size, bold = line[match.end() :], 40 - 6 * len(match[1]), True
        elif line.startswith("- "):
            line = "• " + line[2:]
        look = f'<w:rPr>{"<w:b/>" if bold else ""}<w:sz w:val="{size}"/></w:rPr>'
        paragraphs.append(
            f'<w:p><w:r>{look}<w:t xml:space="preserve">{_clean(line)}</w:t></w:r></w:p>'
        )
    return "".join(paragraphs)


def table(text: str) -> list[list[str]]:
    """Read rows from lines, with cells divided by | or tab."""
    return [
        [cell.strip() for cell in re.split(r"[|\t]", line.strip().strip("|"))]
        for line in text.splitlines()
        if line.strip()
    ]


def _rows(rows: list[list[str]], start: int = 1) -> str:
    """Text stays text: a cell that begins with "=" never becomes a formula."""
    out = []
    for number, row in enumerate(rows, start):
        cells = ""
        for index, value in enumerate(row, 1):
            name, rest = "", index
            while rest:
                rest, letter = divmod(rest - 1, 26)
                name = chr(65 + letter) + name
            if _NUMBER.match(value):
                cells += f'<c r="{name}{number}"><v>{value}</v></c>'
            else:
                cells += (f'<c r="{name}{number}" t="inlineStr"><is><t xml:space="preserve">'
                          f"{_clean(value)}</t></is></c>")  # fmt: skip
        out.append(f'<row r="{number}">{cells}</row>')
    return "".join(out)


def slides_of(text: str) -> list[tuple[str, list[str]]]:
    """An empty line begins a new slide. The first line of each is its title."""
    blocks = [b.strip().splitlines() for b in re.split(r"\n\s*\n", text) if b.strip()]
    return [(b[0].lstrip("# "), [line.removeprefix("- ") for line in b[1:]]) for b in blocks]


def _slide(title: str, lines: list[str]) -> str:
    def box(number: int, name: str, y: int, height: int, size: int, texts: list[str]) -> str:
        paragraphs = "".join(
            f'<a:p><a:r><a:rPr lang="en-US" sz="{size}"/><a:t>{_clean(t)}</a:t></a:r></a:p>'
            for t in texts or [""]
        )
        return (
            f'<p:sp><p:nvSpPr><p:cNvPr id="{number}" name="{name}"/><p:cNvSpPr txBox="1"/>'
            f'<p:nvPr/></p:nvSpPr><p:spPr><a:xfrm><a:off x="600000" y="{y}"/>'
            f'<a:ext cx="10992000" cy="{height}"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/>'
            f'</a:prstGeom></p:spPr><p:txBody><a:bodyPr wrap="square"><a:normAutofit/></a:bodyPr>'
            f"<a:lstStyle/>{paragraphs}</p:txBody></p:sp>"
        )

    shapes = box(2, "Title", 400000, 1000000, 3600, [title])
    if lines:
        shapes += box(3, "Text", 1600000, 4700000, 2000, lines)
    return (
        f'{_HEAD}<p:sld xmlns:p="{_P}" xmlns:a="{_A}" xmlns:r="{_R}"><p:cSld>{_tree(shapes)}'
        "</p:cSld><p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sld>"
    )


def _tree(shapes: str = "") -> str:
    return (
        '<p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
        f"<p:grpSpPr/>{shapes}</p:spTree>"
    )


def _rels(*targets: tuple[str, str]) -> str:
    links = "".join(
        f'<Relationship Id="rId{n}" Type="{_R}/{kind}" Target="{target}"/>'
        for n, (kind, target) in enumerate(targets, 1)
    )
    return f'{_HEAD}<Relationships xmlns="{_RELS}">{links}</Relationships>'


def _types(parts: dict[str, str]) -> str:
    listed = "".join(
        f'<Override PartName="/{name}" ContentType="{kind}"/>' for name, kind in parts.items()
    )
    return (
        f'{_HEAD}<Types xmlns="{_TYPES}"><Default Extension="rels" '
        'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        f'<Default Extension="xml" ContentType="application/xml"/>{listed}</Types>'
    )


def _pack(parts: dict[str, str]) -> bytes:
    target = io.BytesIO()
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in parts.items():
            archive.writestr(name, content)
    return target.getvalue()


def new_word(text: str) -> bytes:
    return _pack({
        "[Content_Types].xml": _types(
            {"word/document.xml": f"{_TYPE}wordprocessingml.document.main+xml"}
        ),
        "_rels/.rels": _rels(("officeDocument", "word/document.xml")),
        "word/document.xml": f'{_HEAD}<w:document xmlns:w="{_W}"><w:body>{_word_lines(text)}'
        '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1134" w:right="1134" '
        'w:bottom="1134" w:left="1134" w:header="709" w:footer="709" w:gutter="0"/></w:sectPr>'
        "</w:body></w:document>",
    })  # fmt: skip


def new_excel(text: str) -> bytes:
    kind = f"{_TYPE}spreadsheetml."
    return _pack({
        "[Content_Types].xml": _types(
            {"xl/workbook.xml": f"{kind}sheet.main+xml",
             "xl/worksheets/sheet1.xml": f"{kind}worksheet+xml"}
        ),
        "_rels/.rels": _rels(("officeDocument", "xl/workbook.xml")),
        "xl/workbook.xml": f'{_HEAD}<workbook xmlns="{_S}" xmlns:r="{_R}"><sheets>'
        '<sheet name="Sheet1" sheetId="1" r:id="rId1"/></sheets></workbook>',
        "xl/_rels/workbook.xml.rels": _rels(("worksheet", "worksheets/sheet1.xml")),
        "xl/worksheets/sheet1.xml": f'{_HEAD}<worksheet xmlns="{_S}"><sheetData>'
        f"{_rows(table(text))}</sheetData></worksheet>",
    })  # fmt: skip


def _theme() -> str:
    names = ("dk1", "lt1", "dk2", "lt2", "accent1", "accent2", "accent3", "accent4", "accent5",
             "accent6", "hlink", "folHlink")  # fmt: skip
    colors = ("000000", "FFFFFF", "333344", "EEEEF4", "7B5EA7", "D9739F", "4F8FBF", "5BA37B",
              "D99A4E", "8C8C99", "2F6FB0", "7B5EA7")  # fmt: skip
    scheme = "".join(f'<a:{n}><a:srgbClr val="{c}"/></a:{n}>'
                     for n, c in zip(names, colors, strict=True))  # fmt: skip
    font = '<a:latin typeface="Segoe UI"/><a:ea typeface=""/><a:cs typeface=""/>'
    fill = '<a:solidFill><a:schemeClr val="phClr"/></a:solidFill>'
    effect = "<a:effectStyle><a:effectLst/></a:effectStyle>"
    return (
        f'{_HEAD}<a:theme xmlns:a="{_A}" name="SAM"><a:themeElements><a:clrScheme name="SAM">'
        f'{scheme}</a:clrScheme><a:fontScheme name="SAM"><a:majorFont>{font}</a:majorFont>'
        f'<a:minorFont>{font}</a:minorFont></a:fontScheme><a:fmtScheme name="SAM">'
        f"<a:fillStyleLst>{fill * 3}</a:fillStyleLst><a:lnStyleLst>"
        f'{f"<a:ln>{fill}</a:ln>" * 3}</a:lnStyleLst><a:effectStyleLst>{effect * 3}'
        f"</a:effectStyleLst><a:bgFillStyleLst>{fill * 3}</a:bgFillStyleLst></a:fmtScheme>"
        "</a:themeElements></a:theme>"
    )


def new_slides(text: str) -> bytes:
    kind = f"{_TYPE}presentationml."
    slides = slides_of(text) or [("", [])]
    spaces = f'xmlns:p="{_P}" xmlns:a="{_A}" xmlns:r="{_R}"'
    colors = ('<p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" accent1="accent1" '
              'accent2="accent2" accent3="accent3" accent4="accent4" accent5="accent5" '
              'accent6="accent6" hlink="hlink" folHlink="folHlink"/>')  # fmt: skip
    parts = {
        "[Content_Types].xml": _types(
            {"ppt/presentation.xml": f"{kind}presentation.main+xml",
             "ppt/slideMasters/slideMaster1.xml": f"{kind}slideMaster+xml",
             "ppt/slideLayouts/slideLayout1.xml": f"{kind}slideLayout+xml",
             "ppt/theme/theme1.xml": f"{_TYPE}theme+xml"}
            | {f"ppt/slides/slide{n}.xml": f"{kind}slide+xml" for n in range(1, len(slides) + 1)}
        ),
        "_rels/.rels": _rels(("officeDocument", "ppt/presentation.xml")),
        "ppt/presentation.xml": f"{_HEAD}<p:presentation {spaces}><p:sldMasterIdLst>"
        '<p:sldMasterId id="2147483648" r:id="rId1"/></p:sldMasterIdLst><p:sldIdLst>'
        + "".join(f'<p:sldId id="{255 + n}" r:id="rId{n + 1}"/>'
                  for n in range(1, len(slides) + 1))
        + '</p:sldIdLst><p:sldSz cx="12192000" cy="6858000"/><p:notesSz cx="6858000" '
        'cy="9144000"/></p:presentation>',
        "ppt/_rels/presentation.xml.rels": _rels(
            ("slideMaster", "slideMasters/slideMaster1.xml"),
            *(("slide", f"slides/slide{n}.xml") for n in range(1, len(slides) + 1)),
        ),
        "ppt/slideMasters/slideMaster1.xml": f"{_HEAD}<p:sldMaster {spaces}><p:cSld>{_tree()}"
        f'</p:cSld>{colors}<p:sldLayoutIdLst><p:sldLayoutId id="2147483649" r:id="rId1"/>'
        "</p:sldLayoutIdLst></p:sldMaster>",
        "ppt/slideMasters/_rels/slideMaster1.xml.rels": _rels(
            ("slideLayout", "../slideLayouts/slideLayout1.xml"), ("theme", "../theme/theme1.xml")
        ),
        "ppt/slideLayouts/slideLayout1.xml": f'{_HEAD}<p:sldLayout {spaces} type="blank">'
        f'<p:cSld name="Blank">{_tree()}</p:cSld><p:clrMapOvr><a:masterClrMapping/>'
        "</p:clrMapOvr></p:sldLayout>",
        "ppt/slideLayouts/_rels/slideLayout1.xml.rels": _rels(
            ("slideMaster", "../slideMasters/slideMaster1.xml")
        ),
        "ppt/theme/theme1.xml": _theme(),
    }  # fmt: skip
    for number, (title, lines) in enumerate(slides, 1):
        parts[f"ppt/slides/slide{number}.xml"] = _slide(title, lines)
        parts[f"ppt/slides/_rels/slide{number}.xml.rels"] = _rels(
            ("slideLayout", "../slideLayouts/slideLayout1.xml")
        )
    return _pack(parts)


NEW: dict[str, Callable[[str], bytes]] = {
    ".docx": new_word, ".xlsx": new_excel, ".pptx": new_slides,
}  # fmt: skip


# Adding to an existing file


def add_to(path: Path, text: str) -> bytes:
    """Return the file with `text` added at the end."""
    with _open(path) as archive:
        if any(name.startswith("_xmlsignatures") for name in archive.namelist()):
            raise PCControlError("The document is signed. A change would break the signature.")
        names = set(archive.namelist())
        changed: dict[str, str] = {}

        def get(name: str) -> str:
            data = _part(archive, name)
            _parse(data)
            return data.decode("utf-8-sig")

        kind = path.suffix.lower()
        if kind == ".docx":
            xml = get("word/document.xml")
            place = xml.rfind("<w:sectPr")
            if place < 0 or "</w:p>" in xml[place:]:
                place = xml.rfind("</w:body>")
            changed["word/document.xml"] = _insert(xml, place, _word_lines(text))
        elif kind == ".xlsx":
            name = _numbered(archive, r"xl/worksheets/sheet(\d+)\.xml")[0]
            xml = re.sub(r"<sheetData\s*/>", "<sheetData></sheetData>", get(name))
            last = max((int(n) for n in re.findall(r'<row [^>]*?\br="(\d+)"', xml)), default=0)
            rows = _rows(table(text), last + 1)
            changed[name] = _insert(xml, xml.rfind("</sheetData>"), rows)
        else:
            changed = _add_slides(archive, get, slides_of(text))
        target = io.BytesIO()
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as new:
            for item in archive.infolist():
                content = changed.get(item.filename)
                new.writestr(item, _part(archive, item.filename) if content is None else content)
            for name in changed.keys() - names:
                new.writestr(name, changed[name])
    return target.getvalue()


def _insert(xml: str, place: int, new: str) -> str:
    if place < 0:
        raise PCControlError("The document has an unusual structure, so I don't change it.")
    return xml[:place] + new + xml[place:]


def _add_slides(
    archive: zipfile.ZipFile, get: Callable[[str], str], slides: list[tuple[str, list[str]]]
) -> dict[str, str]:
    existing = _numbered(archive, r"ppt/slides/slide(\d+)\.xml")
    if not existing:
        raise PCControlError("The presentation has no slides.")
    number = int(re.sub(r"\D", "", existing[-1].rpartition("/")[2]))
    layout = re.search(
        r'Target="([^"]*slideLayout\d+\.xml)"',
        get(f"ppt/slides/_rels/slide{number}.xml.rels"),
    )
    show, links = get("ppt/presentation.xml"), get("ppt/_rels/presentation.xml.rels")
    types = get("[Content_Types].xml")
    if layout is None:
        raise PCControlError("The presentation has an unusual structure, so I don't change it.")
    next_id = max(int(n) for n in re.findall(r'<p:sldId [^>]*?\bid="(\d+)"', show)) + 1
    changed = {}
    for title, lines in slides:
        number += 1
        name = f"ppt/slides/slide{number}.xml"
        changed[name] = _slide(title, lines)
        changed[f"ppt/slides/_rels/slide{number}.xml.rels"] = _rels(("slideLayout", layout[1]))
        show = _insert(show, show.rfind("</p:sldIdLst>"),
                       f'<p:sldId xmlns:r="{_R}" id="{next_id}" r:id="samSlide{number}"/>')
        links = _insert(links, links.rfind("</Relationships>"),
                        f'<Relationship Id="samSlide{number}" Type="{_R}/slide" '
                        f'Target="slides/slide{number}.xml"/>')
        types = _insert(types, types.rfind("</Types>"),
                        f'<Override PartName="/{name}" '
                        f'ContentType="{_TYPE}presentationml.slide+xml"/>')  # fmt: skip
        next_id += 1
    return changed | {
        "ppt/presentation.xml": show,
        "ppt/_rels/presentation.xml.rels": links,
        "[Content_Types].xml": types,
    }
