"""Excel data template generated from a plan (long format, one row per
measurement) with an instructions sheet and drop-down validation."""

from __future__ import annotations

from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation

COLUMNS = [
    ("group", "Group name, chosen from the drop-down (exactly as in the plan)."),
    ("value", "Response value (a number, in the plan's units). Never edit, clip or replace values."),
    ("block", "Block / session (day, batch, plate, culture...). Required if the plan declares a block variable."),
    ("date", "Recording date (YYYY-MM-DD)."),
    ("measurement_id", "Unique ID of the measurement (e.g. file name of the recording). Must be unique."),
    ("excluded", "Y only if a pre-specified TECHNICAL criterion is met; otherwise N (or empty)."),
    ("exclusion_reason", "Criterion code from the drop-down when excluded = Y. Statistical outliers are never a reason."),
]


def write_template(plan, path, n_rows: int = 300):
    P = plan.data
    fam_var = P["families"]["variable"]
    cols = list(COLUMNS)
    if fam_var:
        cols.insert(0, ("family", f"Family ('{fam_var}'), from the drop-down. Each family is analysed separately."))
    wb = Workbook()
    ws = wb.active
    ws.title = "data"
    head_fill = PatternFill("solid", fgColor="DDE6EE")
    for j, (c, _) in enumerate(cols, 1):
        cell = ws.cell(row=1, column=j, value=c)
        cell.font = Font(bold=True)
        cell.fill = head_fill
        ws.column_dimensions[cell.column_letter].width = max(14, len(c) + 4)
    ws.freeze_panes = "A2"

    lists = wb.create_sheet("lists")
    lists.cell(row=1, column=1, value="groups")
    for i, g in enumerate(plan.groups, 2):
        lists.cell(row=i, column=1, value=g)
    lists.cell(row=1, column=2, value="exclusion codes")
    codes = plan.exclusion_codes
    for i, c in enumerate(codes, 2):
        lists.cell(row=i, column=2, value=c)
    lists.cell(row=1, column=3, value="families")
    levels = P["families"]["levels"] or []
    for i, f in enumerate(levels, 2):
        lists.cell(row=i, column=3, value=f)
    lists.sheet_state = "hidden"

    col_of = {c: ws.cell(row=1, column=j).column_letter for j, (c, _) in enumerate(cols, 1)}
    last = n_rows + 1

    def add_list(col, ref, prompt):
        dv = DataValidation(type="list", formula1=ref, allow_blank=True, showErrorMessage=True,
                            errorTitle="Not allowed", error=prompt)
        ws.add_data_validation(dv)
        dv.add(f"{col_of[col]}2:{col_of[col]}{last}")

    add_list("group", f"=lists!$A$2:$A${len(plan.groups) + 1}", "Choose a group name from the list (plan).")
    add_list("excluded", '"Y,N"', "Use Y or N.")
    if codes:
        add_list("exclusion_reason", f"=lists!$B$2:$B${len(codes) + 1}", "Choose a pre-specified criterion code.")
    if fam_var and levels:
        add_list("family", f"=lists!$C$2:$C${len(levels) + 1}", "Choose a family from the list (plan).")
    dv = DataValidation(type="decimal", operator="between", formula1="-1E+307", formula2="1E+307",
                        allow_blank=True, showErrorMessage=True, error="value must be a number")
    ws.add_data_validation(dv)
    dv.add(f"{col_of['value']}2:{col_of['value']}{last}")

    ins = wb.create_sheet("instructions", 0)
    ins.column_dimensions["A"].width = 22
    ins.column_dimensions["B"].width = 110
    lines = [
        ("Study", P["study"]["title"]),
        ("Plan written", str(P["study"]["date_written"])),
        ("Response", f"{P['response']['name']} ({P['response']['units']})"),
        ("Experimental unit", P["experimental_unit"]),
        ("Control", plan.control),
        ("Treatments", ", ".join(plan.groups[1:])),
        ("Block variable", P["block"]["variable"] or "none declared (independence will be assumed)"),
        ("", ""),
        ("HOW TO FILL IN", "One row per measurement in the 'data' sheet. Do not rename, add or reorder columns."),
        ("", "Keep this file as the raw record: never edit values by hand afterwards; corrections go in a new "
             "version with a note."),
        ("", "Then run:  vsctrl validate plan.yaml --data this_file.xlsx   and fix every error before analysis."),
        ("", ""),
        ("COLUMN", "MEANING"),
    ] + cols + [("", ""), ("EXCLUSION CRITERIA", "")] + \
        [(e["code"], e["rule"]) for e in P["exclusion_criteria"] or []]
    for i, (a, b) in enumerate(lines, 1):
        ins.cell(row=i, column=1, value=a).font = Font(bold=bool(a) and a.isupper())
        c = ins.cell(row=i, column=2, value=b)
        c.alignment = Alignment(wrap_text=True, vertical="top")
    wb.save(Path(path))
    return Path(path)
