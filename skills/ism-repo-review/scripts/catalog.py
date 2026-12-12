#!/usr/bin/env python3
"""Index the edition's ASD System security plan annex and read small control batches."""

import argparse
import hashlib
import io
import json
import os
import re
import tempfile
import zipfile
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit
from xml.etree import ElementTree as ET

MAIN = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
RID = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
MARKINGS = ("NC", "OS", "P", "S", "TS")
FIELDS = {
    "Identifier": "id", "Guideline": "guideline", "Section": "section", "Topic": "topic",
    "Description": "statement", "Revision": "revision", "Updated": "updated",
}
MAX_BATCH = 20


def rich_text(element):
    return "".join(t.text or "" for t in element.iter(MAIN + "t"))


def worksheet(book, edition):
    workbook = ET.fromstring(book.read("xl/workbook.xml"))
    expected = "Controls - " + edition
    sheets = [s for s in workbook.iter(MAIN + "sheet") if s.get("name") == expected]
    if len(sheets) != 1:
        names = [s.get("name") for s in workbook.iter(MAIN + "sheet")]
        raise ValueError(f"expected one {expected!r} worksheet, found {names!r}")
    rels = ET.fromstring(book.read("xl/_rels/workbook.xml.rels"))
    target = next((r.get("Target") for r in rels if r.get("Id") == sheets[0].get(RID)), None)
    if not target:
        raise ValueError("controls worksheet relationship is missing")
    name = target.lstrip("/") if target.startswith("/") else "xl/" + target
    return ET.fromstring(book.read(name))


def row_values(row, strings):
    values = {}
    for cell in row.findall(MAIN + "c"):
        address = re.fullmatch(r"([A-Z]+)[1-9][0-9]*", cell.get("r", ""))
        if address is None:
            raise ValueError(f"invalid cell address in worksheet row {row.get('r')}")
        column = address.group(1)
        value = cell.findtext(MAIN + "v", "")
        if cell.get("t") == "s":
            index = int(value)
            if not 0 <= index < len(strings):
                raise ValueError("invalid shared string index")
            value = strings[index]
        elif cell.get("t") == "inlineStr":
            value = rich_text(cell)
        if value.strip():
            values[column] = value.strip()
    return values


def read_controls(book, edition):
    strings = []
    if "xl/sharedStrings.xml" in book.namelist():
        strings = [rich_text(s) for s in ET.fromstring(book.read("xl/sharedStrings.xml"))]
    rows = iter(worksheet(book, edition).findall(MAIN + "sheetData/" + MAIN + "row"))
    header_row = next(rows, None)
    if header_row is None:
        raise ValueError("empty controls worksheet")
    headers = row_values(header_row, strings)
    required = [*FIELDS, *MARKINGS]
    if any(list(headers.values()).count(name) != 1 for name in required):
        raise ValueError(f"unsupported controls worksheet headers: {list(headers.values())}")
    columns = {name: col for col, name in headers.items() if name in required}
    controls, seen = [], set()
    for row in rows:
        values = row_values(row, strings)
        if not values:
            continue
        source_row = row.get("r")
        missing = [name for name, col in columns.items() if col not in values]
        if missing:
            raise ValueError(f"missing {missing} at worksheet row {source_row}")
        control = {key: values[columns[name]] for name, key in FIELDS.items()}
        cid = control["id"]
        if not re.fullmatch(r"ISM-[0-9]{4}", cid) or cid in seen:
            raise ValueError(f"invalid or duplicate ID {cid!r} at row {source_row}")
        seen.add(cid)
        marks = {k: values[columns[k]] for k in MARKINGS}
        if not all(mark in {"Yes", "No"} for mark in marks.values()):
            raise ValueError(f"unsupported applicability marking for {cid}: {marks}")
        control.update(applicability=marks, source_row=int(source_row))
        controls.append(control)
    if not controls:
        raise ValueError("no controls in worksheet")
    return controls


def build(args):
    url = urlsplit(args.source)
    if url.scheme != "https" or url.hostname not in {"cyber.gov.au", "www.cyber.gov.au"}:
        raise ValueError("use the HTTPS annex download URL from ASD's edition page")
    if args.output.exists():
        raise ValueError("catalogue output exists; reuse it or select a fresh path")
    data = args.workbook.read_bytes()
    with zipfile.ZipFile(io.BytesIO(data)) as book:
        controls = read_controls(book, args.edition)
    metadata = {
        "edition": args.edition, "source": args.source,
        "worksheet": "Controls - " + args.edition, "sha256": hashlib.sha256(data).hexdigest(),
    }
    encoded = json.dumps({**metadata, "controls": controls}, ensure_ascii=False)
    with tempfile.NamedTemporaryFile(dir=args.output.parent, mode="w", encoding="utf-8") as handle:
        handle.write(encoded + "\n")
        handle.flush()
        os.link(handle.name, args.output)
    print(json.dumps({**metadata, "count": len(controls)}))


def browse(args):
    cat = json.loads(args.catalog.read_text(encoding="utf-8"))
    rows = cat["controls"]
    if args.command == "topics":
        print(json.dumps(Counter(r["guideline"] for r in rows), ensure_ascii=False))
        return
    if args.command == "show":
        if len(args.ids) > MAX_BATCH:
            raise ValueError(f"request at most {MAX_BATCH} IDs")
        lookup = {r["id"]: r for r in rows}
        missing = [cid for cid in args.ids if cid not in lookup]
        if missing:
            raise ValueError(f"IDs missing from this catalogue: {missing}")
        result = [lookup[cid] for cid in args.ids]
    else:
        if args.offset < 0 or not 1 <= args.limit <= MAX_BATCH:
            raise ValueError(f"offset must be nonnegative and limit between 1 and {MAX_BATCH}")
        if args.guideline:
            rows = [r for r in rows if r["guideline"] == args.guideline]
            if not rows:
                raise ValueError("unknown guideline; see topics for exact names")
        result = rows[args.offset:args.offset + args.limit]
    for row in result:
        print(json.dumps(row, ensure_ascii=False))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    index = commands.add_parser("index", help="create a pinned index from the current edition's annex")
    index.add_argument("workbook", type=Path)
    index.add_argument("output", type=Path)
    index.add_argument("--edition", required=True, help="edition on ASD's publication page, e.g. December 2026")
    index.add_argument("--source", required=True, help="official XLSX download URL")
    for command, help_text in (("topics", "count controls by guideline"), ("batch", "page controls in source order"),
                               ("show", "look up controls by exact ID")):
        sub = commands.add_parser(command, help=help_text)
        sub.add_argument("catalog", type=Path)
        if command == "batch":
            sub.add_argument("--guideline", help="exact guideline name from topics")
            sub.add_argument("--offset", type=int, default=0)
            sub.add_argument("--limit", type=int, default=8)
        if command == "show":
            sub.add_argument("ids", nargs="+")
    args = parser.parse_args()
    try:
        if args.command == "index":
            build(args)
        else:
            browse(args)
    except (ValueError, KeyError, OSError, zipfile.BadZipFile, ET.ParseError) as error:
        parser.exit(2, f"catalog: {error}\n")


if __name__ == "__main__":
    main()
