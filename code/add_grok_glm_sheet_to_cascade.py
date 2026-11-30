# -*- coding: utf-8 -*-
"""Lisab lehe 'GrokGLM134_labivaatus' kaskaad-Excelisse (käivitada, kui Excel faili ei hoia)."""
import json
from openpyxl import load_workbook
from openpyxl.styles import PatternFill

CASC = "out_verify/llm_cascade_grok420nr_vs_sonnet46_vs_glm53flash_evidence_bold.xlsx"
FILL = {"kaetud": PatternFill("solid", fgColor="C6EFCE"),
        "ebaselge": PatternFill("solid", fgColor="FFEB9C"),
        "hallutsioon": PatternFill("solid", fgColor="FFC7CE")}
rows = json.load(open("out_verify/grok_glm134_minu_labivaatus_20260926.json", encoding="utf-8"))
order = {"hallutsioon": 0, "ebaselge": 1, "kaetud": 2}

wb = load_workbook(CASC)
if "GrokGLM134_labivaatus" in wb.sheetnames:
    del wb["GrokGLM134_labivaatus"]
ws = wb.create_sheet("GrokGLM134_labivaatus")
ws.append(["rule_id", "claude_verdikt", "põhjendus", "muster", "grok_issues", "glm_issues", "erika", "rule"])
for row in sorted(rows, key=lambda x: (order[x["verdict"]], x["rule_id"])):
    ws.append([row["rule_id"], row["verdict"], row["pohjendus"], row["muster"],
               row["grok_issues"], row["glm_issues"], row["erika"], row["rule"]])
    ws.cell(ws.max_row, 2).fill = FILL[row["verdict"]]
for col, w in zip("ABCDEFGH", (26, 15, 100, 8, 32, 32, 22, 70)):
    ws.column_dimensions[col].width = w
wb.save(CASC)
print("OK, lehed:", load_workbook(CASC, read_only=True).sheetnames)
