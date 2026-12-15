"""Render server-calculated BI selections. No client-provided result cells."""

import io
import json
import textwrap
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.utils import get_column_letter
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen.canvas import Canvas


def display(value):
    if isinstance(value, (list, dict)):
        return json.dumps(value, ensure_ascii=False, default=str)
    return "" if value is None else value


def sections(report, d):
    p = d["plan"]
    yield "Selection", [
        dict(
            dataset=report["artifact"],
            source_sha256=report["dataset_sha256"],
            objective=p.get("objective", "Overview"),
            formula=d["formula"],
            filters=p.get("filters", {}),
            period=d["period"],
            records=d["records"],
            observed=d["observed"],
            total=d["total"],
            groups=d["groups"],
            page_offset=p.get("offset", 0),
            plan=p,
        )
    ]
    yield "Query results", d["rows"]
    if d.get("preview"):
        yield "Records", d["preview"]
    yield "Dataset KPIs", report["kpis"]
    yield "Dataset profiles", [
        {
            k: c[k]
            for k in (
                "name",
                "semantic_type",
                "role",
                "non_missing",
                "missing",
                "unique",
            )
        }
        for c in report["dictionary"]
    ]
    yield "Dataset insights", report["insights"]
    if d.get("anomalies"):
        yield "Unusual periods", d["anomalies"]["periods"]
    yield "Recommendations", d["recommendations"]
    if d["total"] is not None:
        yield "Arithmetic scenarios", [
            dict(
                assumption_percent=v,
                baseline=d["total"],
                hypothetical=d["total"] * (1 + v / 100),
                formula="selected total x (1 + percentage / 100)",
            )
            for v in p.get("scenarios", [])
        ]
    pred = report["predictive"]
    if pred["status"] != "not_selected":
        yield "Run evaluation", [
            {
                k: pred.get(k)
                for k in (
                    "model",
                    "decision",
                    "status",
                    "target",
                    "frequency",
                    "horizon",
                    "reasons",
                    "validation",
                    "usage",
                )
            }
        ]
        yield "Run forecast", pred["points"]
        yield "Independent groups", pred.get("groups", [])
    xai = report["xai"]
    if xai["status"] == "selected":
        yield "Run explanations", [
            {
                k: xai.get(k)
                for k in (
                    "model",
                    "construction",
                    "quality",
                    "component_reconstruction_error",
                    "limitations",
                )
            }
        ]
    yield "Limitations", [
        dict(note=x)
        for x in d["limitations"]
        + report["limitations"]
        + [
            "Dataset and run sections retain their original scope. Query results cover the displayed page."
        ]
    ]


def workbook(report, d):
    book = Workbook()
    book.remove(book.active)
    for title, items in sections(report, d):
        if not items:
            continue
        ws = book.create_sheet(title)
        fields = list(dict.fromkeys(k for row in items for k in row))
        ws.append(fields)
        for row in items:
            ws.append([display(row.get(k)) for k in fields])
        for row in ws:
            for cell in row:
                if isinstance(cell.value, str):
                    cell.data_type = "s"
                cell.alignment = Alignment(wrap_text=True, vertical="top")
                if cell.row == 1:
                    cell.font = Font(color="FFFFFF", bold=True)
                    cell.fill = PatternFill("solid", fgColor="173563")
                elif cell.row % 2 == 0:
                    cell.fill = PatternFill("solid", fgColor="EEF6FC")
        for i, name in enumerate(fields, 1):
            ws.column_dimensions[get_column_letter(i)].width = min(
                56,
                max(
                    16,
                    len(name) + 3,
                    max(len(str(display(r.get(name)))) for r in items) + 1,
                ),
            )
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions
    output = io.BytesIO()
    book.save(output)
    return output.getvalue()


def pdf(report, d):
    output = io.BytesIO()
    c = Canvas(output, pagesize=A4)
    c.setTitle("GlassBox BI | Selection")

    def header():
        c.setFillColorRGB(0.06, 0.12, 0.24)
        c.rect(0, 764, 596, 80, fill=1, stroke=0)
        c.setFillColorRGB(1, 1, 1)
        c.setFont("Helvetica-Bold", 18)
        c.drawString(36, 793, "GlassBox BI   /   Analysis report")
        c.setFont("Helvetica", 9)
        c.drawRightString(552, 793, "PAGE " + str(c.getPageNumber()))
        return 738

    y = header()

    def line(value, bold=False):
        nonlocal y
        for chunk in textwrap.wrap(str(value), 72 if bold else 94):
            if y < 45:
                c.showPage()
                y = header()
            (
                c.setFillColorRGB(0.06, 0.25, 0.5)
                if bold
                else c.setFillColorRGB(0.1, 0.17, 0.27)
            )
            c.setFont("Helvetica-Bold" if bold else "Helvetica", 12 if bold else 10)
            c.drawString(36, y, chunk)
            y -= 18 if bold else 14

    for title, items in sections(report, d):
        if not items or title in ("Records", "Dataset profiles"):
            continue
        y -= 8
        line(title, True)
        if title == "Query results":
            line(d["formula"] + " | first 10 groups on this page in source units")
            visible = items[:10]
            values = [r["value"] for r in visible]
            lo, hi = min(0, *values), max(0, *values)
            scale = 230 / (hi - lo or 1)
            for row in visible:
                if y < 50:
                    c.showPage()
                    y = header()
                x = 200 - lo * scale
                v = row["value"]
                (
                    c.setFillColorRGB(0.13, 0.39, 0.78)
                    if v >= 0
                    else c.setFillColorRGB(0.73, 0.13, 0.19)
                )
                c.rect(
                    min(x, x + scale * v),
                    y,
                    max(0.0, scale * abs(v)),
                    9,
                    fill=1,
                    stroke=0,
                )
                c.setFont("Helvetica", 9)
                c.drawRightString(550, y, format(v, ",.4f"))
                line(row["group"][:23])
        for item in items:
            line(
                "   |   ".join(
                    f"{k} = {display(v)}"
                    for k, v in item.items()
                    if v is not None
                    and k not in ("keys", "evidence_class", "plan", "columns")
                )[:1000]
            )
    c.save()
    return output.getvalue()
