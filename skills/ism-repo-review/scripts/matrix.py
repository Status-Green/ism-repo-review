"""Export a pinned assessment and reconcile the saved CSV or XLSX by control ID."""

from collections import defaultdict
from contextlib import ExitStack
import csv
import hashlib
import json
import os
import re
import tempfile
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

import actions
import evidence
from catalog import MAIN, MARKINGS, RID, rich_text

LEGACY_FIELDS = ["status", "basis", "observed", "expected"]
DECISION_FIELDS = [
    "status", "assessed_applicability", "evidence_boundary", "component",
    "configuration", "condition", "basis", "observed", "expected",
    "finding_ids", "request_ids",
]
ASSESSMENT_FIELDS = [*DECISION_FIELDS, "second_pass_status", "second_pass_review"]
COMPONENT_FIELDS = ["id", *DECISION_FIELDS, "finding_owners", "request_owners"]
COMPONENT_KEY = ("component", "configuration", "condition")
OPTIONAL_FIELDS = ("component_results", "artifact_records", "carry_forward")
OOXML = MAIN[1:-1]
REL = "http://schemas.openxmlformats.org/package/2006/relationships"
OFFICE_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
REVIEWED_STATUSES = {"gap", "evidenced", "not-applicable"}


def needs_review(decision):
    return any(part["status"] in REVIEWED_STATUSES for part in (decision, *decision.get("component_results", [])))


def decision_digest(metadata, result, db=None):
    """Bind second-pass evidence to the decision and both reviewed baselines."""
    inputs = [metadata["index_sha256"], metadata["scope_sha256"], metadata["snapshot"], result]
    if db is not None:
        decision = json.loads(result)
        revisions = actions.material_revisions(db, decision)
        if revisions:
            inputs.append(revisions)
        registry = evidence.linked_artifacts(db, decision)
        if registry:
            inputs.append(registry)
    return hashlib.sha256(json.dumps(inputs, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def cell_text(value):
    if isinstance(value, (list, dict)):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def matrix_data(db):
    metadata = dict(db.execute("SELECT key,value FROM metadata"))
    structured = metadata.get("assessment_schema") == "2"
    source_fields = {}
    rows = {}
    reviews = dict(db.execute("SELECT id,review FROM second_pass")) if structured else {}
    for cid, source, decision in db.execute("SELECT id,source_record,result FROM controls ORDER BY id"):
        official = json.loads(source)
        if official["id"] != cid:
            raise ValueError(f"ledger source ID mismatch for {cid}")
        row = {"id": cid, **metadata}
        for name, value in official.items():
            if name == "id":
                continue
            if structured and name == "applicability":
                for mark in MARKINGS:
                    field = "control_" + mark
                    source_fields[field] = None
                    row[field] = value[mark]
            else:
                field = "control_" + name
                source_fields[field] = None
                row[field] = cell_text(value)

        if decision:
            result = json.loads(decision)
            if result["id"] != cid:
                raise ValueError(f"ledger decision ID mismatch for {cid}")
            for field, value in result.items():
                if field == "observed" and not structured:
                    row[field] = "\n".join(value)
                else:
                    row[field] = cell_text(value)
        else:
            row["status"] = "pending"

        if structured and decision:
            registry = evidence.linked_artifacts(db, result)
            if registry:
                row["artifact_records"] = cell_text(registry)
            if cid in reviews:
                review = json.loads(reviews.pop(cid))
                if review["id"] != cid or review["decision_sha256"] != decision_digest(metadata, decision, db):
                    raise ValueError(f"second pass does not match the current decision for {cid}")
                row["second_pass_status"] = "reviewed"
                row["second_pass_review"] = cell_text(review)
            else:
                row["second_pass_status"] = "pending" if needs_review(result) else "not-required"
        rows[cid] = row
    if reviews:
        raise ValueError("second-pass records without corresponding decisions")
    fields = ["id", *source_fields, *LEGACY_FIELDS, *metadata]
    if structured:
        extra = [name for name in OPTIONAL_FIELDS if any(name in row for row in rows.values())]
        fields = ["id", *ASSESSMENT_FIELDS, *extra, *source_fields, *metadata]
    return fields, rows


def csv_text(value):
    # Preserve the existing spreadsheet-safe presentation of formula-like text in CSV.
    return "'" + value if value.lstrip().startswith(("=", "+", "-", "@")) else value


def column_letter(index):
    result = ""
    while index:
        index, remainder = divmod(index - 1, 26)
        result = chr(65 + remainder) + result
    return result


def column_number(letter):
    index = 0
    for char in letter:
        index = index * 26 + ord(char) - 64
    return index


ESCAPE = re.compile(r"_x([\da-fA-F]{4})_")
ILLEGAL_TEXT = re.compile(r"[\x00-\x08\x0b-\x0d\x0e-\x1f\ufffe\uffff]")


def spreadsheet_text(value):
    if len(value.encode("utf-16-le")) // 2 > 32767:
        raise ValueError("matrix cell exceeds the Excel text limit; use the full CSV")
    escaped = ESCAPE.sub(lambda m: "_x005F_" + m.group()[1:], value)
    return ILLEGAL_TEXT.sub(lambda m: f"_x{ord(m.group()):04X}_", escaped)


def worksheet(fields, records):
    sheet = ET.Element("worksheet", xmlns=OOXML)
    views = ET.SubElement(sheet, "sheetViews")
    view = ET.SubElement(views, "sheetView", workbookViewId="0")
    ET.SubElement(view, "pane", xSplit="1", ySplit="1", topLeftCell="B2",
                  activePane="bottomRight", state="frozen")
    cols = ET.SubElement(sheet, "cols")
    wide = {"control_statement", "basis", "observed", "expected", "condition",
            "component", "second_pass_review", "source", "snapshot"}
    for index, name in enumerate(fields, 1):
        width = 68 if name in wide else max(16, min(34, len(name) + 8))
        ET.SubElement(cols, "col", min=str(index), max=str(index), width=str(width), customWidth="1")
    data = ET.SubElement(sheet, "sheetData")
    for index, values in enumerate(records, 1):
        row = ET.SubElement(data, "row", r=str(index))
        for number, value in enumerate(values, 1):
            if not value:
                continue
            cell = ET.SubElement(row, "c", r=f"{column_letter(number)}{index}", t="inlineStr",
                                 s="1" if index == 1 else "2")
            string = ET.SubElement(ET.SubElement(cell, "is"), "t", {"xml:space": "preserve"})
            string.text = spreadsheet_text(value)
    ET.SubElement(sheet, "autoFilter", ref=f"A1:{column_letter(len(fields))}{len(data)}")

    return ET.tostring(sheet, encoding="utf-8", xml_declaration=True)


def write_workbook(stream, sheets):
    sheet_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"
    sheet_overrides = [f'<Override PartName="/xl/worksheets/sheet{i}.xml" ContentType="{sheet_type}"/>'
                       for i in range(1, len(sheets) + 1)]
    content_types = f"""<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
      <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
      <Default Extension="xml" ContentType="application/xml"/>
      <Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>
      {''.join(sheet_overrides)}
      <Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>
    </Types>"""
    styles = f"""<styleSheet xmlns="{OOXML}">
      <fonts count="2"><font><sz val="11"/><name val="Calibri"/></font><font><b/><sz val="11"/><name val="Calibri"/></font></fonts>
      <fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill></fills>
      <borders count="1"><border/></borders><cellStyleXfs count="1"><xf/></cellStyleXfs>
      <cellXfs count="3"><xf/><xf xfId="0" fontId="1" applyFont="1"/><xf xfId="0" applyAlignment="1"><alignment vertical="top" wrapText="1"/></xf></cellXfs>
      <cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>
    </styleSheet>"""
    with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as book:
        book.writestr("[Content_Types].xml", content_types)
        book.writestr("_rels/.rels", f'<Relationships xmlns="{REL}"><Relationship Id="r1" Type="{OFFICE_REL}/officeDocument" Target="xl/workbook.xml"/></Relationships>')
        workbook = ET.Element("workbook", xmlns=OOXML, attrib={"xmlns:r": OFFICE_REL})
        sheet_list = ET.SubElement(workbook, "sheets")
        rels = ET.Element("Relationships", xmlns=REL)
        for i, (name, fields, records) in enumerate(sheets, 1):
            ET.SubElement(sheet_list, "sheet", name=name, sheetId=str(i), attrib={"r:id": f"r{i}"})
            target = f"worksheets/sheet{i}.xml"
            ET.SubElement(rels, "Relationship", Id=f"r{i}", Type=OFFICE_REL + "/worksheet", Target=target)
            book.writestr("xl/" + target, worksheet(fields, records))
        ET.SubElement(rels, "Relationship", Id="styles", Type=OFFICE_REL + "/styles", Target="styles.xml")
        book.writestr("xl/workbook.xml", ET.tostring(workbook))
        book.writestr("xl/_rels/workbook.xml.rels", ET.tostring(rels))
        book.writestr("xl/styles.xml", styles)


def component_rows(db, controls):
    rows = {}
    for cid, control in controls.items():
        for detail in json.loads(control.get("component_results", "[]")):
            key = (cid, *(detail[name] for name in COMPONENT_KEY))
            if key in rows:
                raise ValueError(f"duplicate component assessment {key}")
            row = {"id": cid, **{name: cell_text(value) for name, value in detail.items()}}
            linked = actions.linked_actions(db, detail)
            for kind in ("finding", "request"):
                row[kind + "_owners"] = cell_text(sorted({a["owner"] for a in linked if a["kind"] == kind}))
            rows[key] = row
    return rows


def records(fields, rows):
    yield fields
    for row in rows.values():
        yield [row.get(key, "") for key in fields]


def workbook_fields(fields):
    return [name for name in fields if name != "component_results"]


def export(db, path, component_path=None):
    fields, controls = matrix_data(db)
    details = component_rows(db, controls)
    path = Path(path)
    outputs = [(path, fields, controls)]
    if component_path is not None:
        if "assessed_applicability" not in fields or component_path.suffix.lower() != ".csv":
            raise ValueError("--components requires a structured ledger and a .csv destination")
        if component_path.resolve() == path.resolve():
            raise ValueError("choose separate paths for the matrix and component CSV")
        outputs.append((component_path, COMPONENT_FIELDS, details))
    with ExitStack() as stack:
        staged = []
        for dest, columns, rows in outputs:
            if dest.exists():
                raise ValueError(f"matrix output exists: {dest}")
            if dest.suffix.lower() == ".csv":
                out = stack.enter_context(tempfile.NamedTemporaryFile(dir=dest.parent, mode="w", encoding="utf-8", newline=""))
                csv.writer(out).writerows([csv_text(cell) for cell in row] for row in records(columns, rows))
            elif dest.suffix.lower() == ".xlsx":
                out = stack.enter_context(tempfile.NamedTemporaryFile(dir=dest.parent))
                main_fields = workbook_fields(fields)
                sheets = [("Controls", main_fields, records(main_fields, controls))]
                if details:
                    sheets.append(("Components", COMPONENT_FIELDS, records(COMPONENT_FIELDS, details)))
                write_workbook(out, sheets)
            else:
                raise ValueError("matrix output must have a .csv or .xlsx extension")
            out.flush()
            staged.append((out.name, dest))
        linked = []
        try:
            for source, dest in staged:
                os.link(source, dest)
                linked.append((source, dest))
        except OSError:
            for source, dest in linked:
                if dest.exists() and os.path.samefile(source, dest):
                    dest.unlink()
            raise


def workbook_rows(book, name="Controls"):
    workbook = ET.fromstring(book.read("xl/workbook.xml"))
    sheets = [s for s in workbook.iter(MAIN + "sheet") if s.get("name") == name]
    if len(sheets) != 1:
        raise ValueError(f"expected one {name} worksheet")
    rels = ET.fromstring(book.read("xl/_rels/workbook.xml.rels"))
    targets = [r.get("Target") for r in rels if r.get("Id") == sheets[0].get(RID)
               and r.get("Type") == OFFICE_REL + "/worksheet" and r.get("TargetMode") != "External"]
    if len(targets) != 1 or not targets[0]:
        raise ValueError(f"invalid {name} worksheet relationship")
    target = targets[0]
    part = target.lstrip("/") if target.startswith("/") else "xl/" + target
    sheet = ET.fromstring(book.read(part))
    strings = []
    if "xl/sharedStrings.xml" in book.namelist():
        strings = [rich_text(s) for s in ET.fromstring(book.read("xl/sharedStrings.xml"))]
    width = 0
    for index, row in enumerate(sheet.findall(MAIN + "sheetData/" + MAIN + "row"), 1):
        cells = {}
        for cell in row.findall(MAIN + "c"):
            address = cell.get("r", "")
            match = re.fullmatch(r"([A-Z]{1,3})([1-9][0-9]*)", address)
            if not match or match[2] != str(index) or row.get("r") != str(index):
                raise ValueError(f"invalid matrix cell position at row {index}")
            col = column_number(match[1])
            if col in cells or col > 16384 or (index > 1 and col > width):
                raise ValueError(f"duplicate or out-of-bounds matrix cell {address}")
            if cell.find(MAIN + "f") is not None:
                raise ValueError(f"formula in matrix cell {address}")
            value = cell.findtext(MAIN + "v", "")
            kind = cell.get("t", "n")
            if kind == "s":
                if not value.isdecimal() or int(value) >= len(strings):
                    raise ValueError(f"invalid shared string in {address}")
                value = strings[int(value)]
            elif kind == "inlineStr":
                value = rich_text(cell)
            elif kind not in ("n", "str"):
                raise ValueError(f"unsupported value type in {address}")
            cells[col] = ESCAPE.sub(lambda m: chr(int(m[1], 16)), value)
        if index == 1:
            width = max(cells, default=0)
        yield [cells.get(c, "") for c in range(1, width + 1)]


def check_rows(fields, expected, records, as_csv, component=False):
    header = next(records, [])
    if len(header) != len(fields) or set(header) != set(fields):
        raise ValueError("matrix headers differ from the ledger schema")
    # Multiple distinct literal keys may have the same spreadsheet-safe CSV rendering.
    remaining = defaultdict(list)
    for row in expected.values():
        values = [row.get(field, "") for field in header]
        rendered = [csv_text(value) for value in values] if as_csv else values
        remaining[row_key(dict(zip(header, rendered)), component)].append(rendered)
    for line, values in enumerate(records, 2):
        if len(values) != len(header):
            raise ValueError(f"matrix row {line} has an incorrect number of cells")
        key = row_key(dict(zip(header, values)), component)
        choices = remaining.get(key)
        if not choices:
            raise ValueError(f"unknown or duplicate matrix row {key!r} at row {line}")
        if values not in choices:
            different = next(name for name, actual, wanted in zip(header, values, choices[0]) if actual != wanted)
            raise ValueError(f"{key}: {different} differs from the pinned source or ledger")
        choices.remove(values)
        if not choices:
            del remaining[key]
    if remaining:
        raise ValueError("missing matrix IDs: " + ", ".join(map(str, sorted(remaining)[:10])))


def row_key(row, component):
    if component:
        return (row["id"], *(row[name] for name in COMPONENT_KEY))
    return row["id"]


def check_catalogue(db, path):
    raw = Path(path).read_bytes()
    cat = json.loads(raw)
    meta = dict(db.execute("SELECT key,value FROM metadata"))
    if hashlib.sha256(raw).hexdigest() != meta["index_sha256"]:
        raise ValueError("catalogue digest differs from the ledger baseline")
    if any(meta[key] != cat[key] for key in ("edition", "source", "sha256")):
        raise ValueError("annex provenance differs from the ledger baseline")
    official = {r["id"]: r for r in cat["controls"]}
    if len(official) != len(cat["controls"]):
        raise ValueError("duplicate ID in pinned catalogue")
    selected = set(official) if meta["control_scope"] == "whole catalogue" else set(meta["control_scope"].split(", "))
    actual = set()
    for cid, topic, section, record in db.execute("SELECT id,topic,section,source_record FROM controls"):
        source = json.loads(record)
        if official.get(cid) != source or source["topic"] != topic or source["section"] != section:
            raise ValueError(f"{cid}: ledger source record differs from the pinned catalogue")
        actual.add(cid)
    if actual != selected:
        raise ValueError("ledger IDs differ from the selected catalogue population")


def check_csv(path, fields, rows, component=False):
    limit = csv.field_size_limit()
    longest = max((len(value) + 1 for row in rows.values() for value in row.values()), default=0)
    try:
        csv.field_size_limit(max(limit, longest))
        with path.open(encoding="utf-8-sig", newline="") as stream:
            check_rows(fields, rows, csv.reader(stream, strict=True), as_csv=True, component=component)
    finally:
        csv.field_size_limit(limit)


def reconcile(db, catalog_path, paths, component_path=None):
    """Verify catalogue population and all official, assessment and provenance cells."""
    check_catalogue(db, catalog_path)
    fields, rows = matrix_data(db)
    details = component_rows(db, rows)
    for path in map(Path, paths):
        try:
            if path.suffix.lower() == ".csv":
                check_csv(path, fields, rows)
            elif path.suffix.lower() == ".xlsx":
                with zipfile.ZipFile(path) as book:
                    check_rows(workbook_fields(fields), rows, workbook_rows(book), as_csv=False)
                    if details or any(sheet.get("name") == "Components" for sheet in
                                      ET.fromstring(book.read("xl/workbook.xml")).iter(MAIN + "sheet")):
                        check_rows(COMPONENT_FIELDS, details, workbook_rows(book, "Components"),
                                   as_csv=False, component=True)
            else:
                raise ValueError("matrix must be a CSV or XLSX file")
        except (ValueError, KeyError, csv.Error, ET.ParseError, zipfile.BadZipFile) as exc:
            raise ValueError(f"{path}: {exc}") from exc
    if component_path is not None:
        if "assessed_applicability" not in fields or component_path.suffix.lower() != ".csv":
            raise ValueError("--components requires a structured ledger and a .csv file")
        check_csv(component_path, COMPONENT_FIELDS, details, component=True)
    report = {"controls": len(rows), "verified_matrices": len(paths)}
    if details or component_path is not None:
        report["component_results"] = len(details)
    return report
