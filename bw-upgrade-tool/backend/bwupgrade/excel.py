"""Reads the cells of an Excel workbook (.xlsx), with nothing to install.

Only the values are read: formulas give their last saved result, and formats are ignored.
"""
import io
import re
import zipfile
from xml.etree import ElementTree

from .plan import Blocked

MAX_PART = 40_000_000      # one unpacked part, so that a small file cannot fill the memory
MAX_ROWS = 5000


def _name(el):
    return el.tag.rsplit("}", 1)[-1]


def _all(el, name):
    return [x for x in el.iter() if _name(x) == name]


def _text(el):
    """The words of a cell. Phonetic hints for Japanese are not part of them."""
    return "".join(t.text or "" for part in el for t in ([part] if _name(part) == "t" else _all(part, "t") if _name(part) == "r" else []))


def _place(ref):
    """'C5' -> (5, 3)"""
    m = re.fullmatch(r"\$?([A-Z]{1,3})\$?(\d{1,7})", ref or "")
    if not m:
        return None
    col = 0
    for ch in m[1]:
        col = col * 26 + ord(ch) - 64
    return int(m[2]), col


def _number(text):
    """1.0 -> 1, and 6.1000000000000005 -> 6.1, as Excel shows them."""
    try:
        return format(float(text), ".15g")
    except ValueError:
        return text


def read_sheets(data):
    """[(sheet name, {row number: {column number: text}})], in the order of the workbook."""
    if data[:4] == b"\xd0\xcf\x11\xe0":
        raise Blocked("This is an old .xls file, or it has a password. In Excel, save it as an Excel Workbook (.xlsx) without a password.")
    try:
        book = zipfile.ZipFile(io.BytesIO(data))

        def part(path):
            if book.getinfo(path).file_size > MAX_PART:
                raise Blocked("This workbook is too large.")
            return ElementTree.fromstring(book.read(path))

        names = set(book.namelist())
        links = {r.get("Id"): r.get("Target") for r in part("xl/_rels/workbook.xml.rels")}
        words = [_text(s) for s in part("xl/sharedStrings.xml")] if "xl/sharedStrings.xml" in names else []
        out = []
        for sheet in _all(part("xl/workbook.xml"), "sheet"):
            target = links[next(v for k, v in sheet.attrib.items() if k.endswith("}id"))]
            path = target.lstrip("/") if target.startswith("/") else "xl/" + target
            if path not in names or "worksheets" not in path:
                continue
            root, rows, r = part(path), {}, 0
            for row in _all(root, "row"):
                r = int(row.get("r") or r + 1)
                c = 0
                for cell in row:
                    c = (_place(cell.get("r")) or (r, c + 1))[1]
                    kind = cell.get("t", "n")
                    v = next((x.text or "" for x in cell if _name(x) == "v"), "")
                    if kind == "s" and v:
                        v = words[int(v)]
                    elif kind == "inlineStr":
                        v = "".join(_text(x) for x in cell if _name(x) == "is")
                    elif kind == "n":
                        v = _number(v) if v else ""
                    v = " ".join(v.split())
                    if v:
                        rows.setdefault(r, {})[c] = v
                if len(rows) > MAX_ROWS:
                    raise Blocked(f"This sheet has more than {MAX_ROWS} rows. Split it into smaller files.")
            # A merged cell holds its value once. Give it to every row that it covers.
            for m in _all(root, "mergeCell"):
                a, _, b = (m.get("ref") or "").partition(":")
                a, b = _place(a), _place(b)
                if a and b and a[1] == b[1] and rows.get(a[0], {}).get(a[1]):
                    for n in list(rows):
                        if a[0] < n <= b[0]:
                            rows[n].setdefault(a[1], rows[a[0]][a[1]])
            out.append((sheet.get("name", ""), dict(sorted(rows.items()))))
        return out
    except Blocked:
        raise
    except Exception:
        raise Blocked("This file could not be read. Choose an Excel Workbook (.xlsx).") from None
