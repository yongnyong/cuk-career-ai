"""Preserve HTML table cells before attempting conservative role assignment.

Cell quotes are normalized rendered text, not character offsets into HTML.
Unknown layouts remain reviewable tables; they never become inferred roles.
"""
import hashlib
import re

PARSER_VERSION = "role-table-v2"
HEADERS = {
    "모집부문": "role", "모집분야": "role", "직무": "role", "분야": "role",
    "담당업무": "duties", "주요업무": "duties", "업무내용": "duties",
    "자격요건": "required", "지원자격": "required", "필수요건": "required",
    "우대사항": "preferred", "우대조건": "preferred", "근무지": "location",
    "경력": "career",
    "자격및우대사항": "conditions", "자격요건및우대사항": "conditions",
}


def extract_role_tables(html, *, id_prefix="", source_url=""):
    from bs4 import BeautifulSoup
    if len(html) > 2_000_000:
        raise ValueError("HTML exceeds offline extraction size limit")
    soup = BeautifulSoup(html, "html.parser")
    output = []
    for ti, table in enumerate(soup.find_all("table")):
        cells, grid, invalid = [], {}, False
        rows = [r for r in table.find_all("tr") if r.find_parent("table") is table]
        if len(rows) > 500:
            output.append(dict(tableIndex=ti, status="review", reason="table_too_large", cells=[], roles=[]))
            continue
        for ri, row in enumerate(rows):
            ci = 0
            for cell in row.find_all(["th", "td"], recursive=False):
                while (ri, ci) in grid:
                    ci += 1
                try:
                    rs, cs = int(cell.get("rowspan", 1)), int(cell.get("colspan", 1))
                    if not (1 <= rs <= 500 and 1 <= cs <= 50 and ci + cs <= 50 and ri + rs <= len(rows)):
                        raise ValueError()
                except (ValueError, TypeError):
                    invalid = True
                    continue
                record = dict(id=f"{id_prefix}t{ti}r{ri}c{ci}", row=ri, column=ci, rowspan=rs, colspan=cs,
                              text=cell.get_text("\n", strip=True))
                cells.append(record)
                if cell.find("table"):
                    invalid = True
                for r in range(ri, ri + rs):
                    for c in range(ci, ci + cs):
                        if (r, c) in grid:
                            invalid = True
                        grid[r, c] = record
                ci += cs
        # Only one unambiguous header row is supported in v1.
        headers = {}
        for (r, c), cell in grid.items():
            if r == 0:
                label = re.sub(r"\s+", "", cell["text"])
                headers[c] = HEADERS.get(label)
        known = [v for v in headers.values() if v]
        if known.count("role") != 1 or len(known) != len(set(known)) or not any(
                v in known for v in ("required", "preferred", "duties", "conditions")):
            invalid = True
        roles = []
        if len(rows) < 2:
            invalid = True
        if not invalid:
            rc = next(c for c, value in headers.items() if value == "role")
            for ri in range(1, len(rows)):
                role = grid.get((ri, rc))
                if not role or not role["text"] or role["colspan"] != 1:
                    invalid = True
                    break
                fields = {}
                for ci, kind in headers.items():
                    if not kind or kind == "role":
                        continue
                    cell = grid.get((ri, ci))
                    if cell is None or cell["colspan"] != 1:
                        invalid = True
                        break
                    fields[kind] = dict(quote=cell["text"], cellId=cell["id"],
                                        shared=cell["rowspan"] > 1)
                roles.append(dict(roleId=role["id"], roleTitle=role["text"], row=ri, fields=fields))
        # Common single-position panel: left cell explicitly gives a role and
        # headcount, right cell contains that role's complete qualification text.
        # Preserve it as mixed conditions rather than guessing heading boundaries.
        if invalid and len(rows) == 1 and len(cells) == 2:
            left, right = cells
            count = re.fullmatch(r'(.{1,60}?)\s*\(\s*[0-9○ＯO]+\s*명\s*\)', left['text'], re.S)
            if (count and all(c['rowspan'] == c['colspan'] == 1 for c in cells)
                    and '담당업무' in right['text'] and '자격요건' in right['text']
                    and not re.search(r'\(\s*[0-9○ＯO]+\s*명\s*\)', right['text'])):
                roles = [dict(roleId=left['id'], roleTitle=count[1].strip(), row=0,
                    fields=dict(conditions=dict(quote=right['text'], cellId=right['id'], shared=False)))]
                invalid = False
        output.append(dict(parserVersion=PARSER_VERSION, sourceHash=hashlib.sha256(html.encode()).hexdigest(),
                           tableIndex=ti, sourceUrl=source_url, status="review" if invalid else "structured",
                           reason="ambiguous_layout" if invalid else None,
                           cells=cells, roles=[] if invalid else roles))
    return output


def role_chunks(tables):
    """Preview only: one complete condition cell per role, no cross-role overlap."""
    chunks = []
    seen = set()
    for table in tables:
        if table["status"] != "structured":
            continue
        for role in table["roles"]:
            for kind, field in role["fields"].items():
                if kind not in {"duties", "required", "preferred", "conditions"} or not field["quote"]:
                    continue
                key = (role['roleId'], kind, field['cellId'])
                if key in seen:
                    continue
                seen.add(key)
                chunks.append(dict(roleId=role["roleId"], roleTitle=role["roleTitle"],
                    conditionType=kind, quote=field["quote"], cellId=field["cellId"],
                    shared=field["shared"], parserVersion=PARSER_VERSION,
                    spanStart=0, spanEnd=len(field['quote']), spanBasis="normalized_cell",
                    sourceHash=table["sourceHash"], sourceUrl=table.get('sourceUrl', ''), indexNamespace="role-cell-v1"))
    return chunks


def main():
    import argparse
    import json
    from pathlib import Path
    parser = argparse.ArgumentParser(description="Offline table/role extraction preview; does not update DB or vectors")
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if args.input.resolve() == args.output.resolve():
        parser.error("Output must differ from source HTML")
    tables = extract_role_tables(args.input.read_text(encoding="utf-8"))
    report = dict(parserVersion=PARSER_VERSION, tables=tables, chunks=role_chunks(tables),
                  scope="offline_preview", reviewTables=sum(t["status"] == "review" for t in tables))
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(dict(tables=len(tables), chunks=len(report["chunks"]), reviewTables=report["reviewTables"])))


if __name__ == "__main__":
    main()
