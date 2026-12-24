"""Markdown / PDF / CSV / XML exports of the tracker state."""
from __future__ import annotations

import csv
import io
from datetime import datetime
from pathlib import Path
from xml.sax.saxutils import escape

from .config import STATUS_CLASS
from .i18n import category_display, nation_display, status_label
from .store import category_key, nation_key

def _report_rows(store):
    rows = store.vehicles()
    rows.sort(key=lambda v: (category_key(v["category"]), nation_key(v["nation"]), v["name"].casefold()))
    return rows


def _report_cells(v, labels):
    return [v["name"], nation_display(v["nation"]), category_display(v["category"]),
            labels.get(v["status"], v["status"]), v.get("release_version") or "—",
            (v.get("status_changed_at") or "")[:10] or "—"]


def export_status_markdown(store, dest: Path) -> int:
    """Export a dated snapshot of the current tracker state as Markdown."""
    rows = _report_rows(store)
    stamp = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M %Z").strip()
    labels = {key: status_label(key) for key in STATUS_CLASS}
    counts = {key: sum(v["status"] == key for v in rows) for key in labels}
    lines = ["# WT Leaks Tracker — leak report", "", f"Generated: {stamp}", "",
             f"**Total: {len(rows)}** · " + " · ".join(f"**{labels[k]}: {counts[k]}**" for k in labels),
             "", "| Vehicle | Nation | Category | Status | Game version | Last change |",
             "|---|---|---|---|---|---|"]
    for v in rows:
        cells = [str(x).replace("|", r"\|").replace("\n", " ") for x in _report_cells(v, labels)]
        lines.append("| " + " | ".join(cells) + " |")
        if v.get("note"):
            lines.append("  - Note: " + str(v["note"]).replace("\n", " "))
    Path(dest).write_text("\n".join(lines) + "\n", encoding="utf-8")
    return len(rows)


def export_status_csv(store, dest: Path) -> int:
    """Export a dated snapshot of the current tracker state as CSV."""
    rows = _report_rows(store)
    labels = {key: status_label(key) for key in STATUS_CLASS}
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["Vehicle", "Nation", "Category", "Status", "Game version", "Last change", "Note"])
    for v in rows:
        writer.writerow(_report_cells(v, labels) + [v.get("note", "")])
    Path(dest).write_text(buf.getvalue(), encoding="utf-8")
    return len(rows)


def export_status_xml(store, dest: Path) -> int:
    """Export a dated snapshot of the current tracker state as XML."""
    rows = _report_rows(store)
    labels = {key: status_label(key) for key in STATUS_CLASS}
    stamp = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M %Z").strip()
    lines = ['<?xml version="1.0" encoding="UTF-8"?>',
             f'<report generated="{escape(stamp)}" total="{len(rows)}">']
    for v in rows:
        cells = _report_cells(v, labels)
        lines.append('  <vehicle>')
        for tag, val in zip(("name", "nation", "category", "status", "version", "last_change"), cells):
            lines.append(f'    <{tag}>{escape(str(val))}</{tag}>')
        if v.get("note"):
            lines.append(f'    <note>{escape(str(v["note"]))}</note>')
        lines.append('  </vehicle>')
    lines.append('</report>')
    Path(dest).write_text("\n".join(lines) + "\n", encoding="utf-8")
    return len(rows)


def export_status_pdf(store, dest: Path) -> int:
    """Export a printable PDF snapshot using ReportLab."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle

    rows = _report_rows(store)
    labels = {key: status_label(key) for key in STATUS_CLASS}
    counts = {key: sum(v["status"] == key for v in rows) for key in labels}
    regular = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
    bold = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
    font_name, bold_name = "Helvetica", "Helvetica-Bold"
    if Path(regular).is_file() and Path(bold).is_file():
        pdfmetrics.registerFont(TTFont("WTReport", regular))
        pdfmetrics.registerFont(TTFont("WTReportBold", bold))
        font_name, bold_name = "WTReport", "WTReportBold"
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(name="WTReportCell", parent=styles["BodyText"], fontName=font_name,
                              fontSize=7, leading=9, wordWrap="CJK"))
    styles.add(ParagraphStyle(name="WTReportHead", parent=styles["BodyText"], fontName=bold_name,
                              fontSize=7, leading=9, textColor=colors.white))
    stamp = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M %Z").strip()
    story = [Paragraph("WT Leaks Tracker — leak report", styles["Title"]), Spacer(1, 3*mm),
             Paragraph(escape(f"Generated: {stamp} · Total: {len(rows)} · " +
                              " · ".join(f"{labels[k]}: {counts[k]}" for k in labels)),
                       styles["BodyText"]), Spacer(1, 4*mm)]
    headings = ["Vehicle", "Nation", "Category", "Status", "Game version", "Last change"]
    data = [[Paragraph(escape(x), styles["WTReportHead"]) for x in headings]]
    for v in rows:
        vals = [v["name"], nation_display(v["nation"]), category_display(v["category"]),
                labels.get(v["status"], v["status"]), v.get("release_version") or "—",
                (v.get("status_changed_at") or "")[:10] or "—"]
        data.append([Paragraph(escape(str(x)), styles["WTReportCell"]) for x in vals])
    table = Table(data, repeatRows=1, colWidths=[72*mm, 34*mm, 32*mm, 43*mm, 35*mm, 30*mm])
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#34495e")),
        ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#bdc3c7")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f2f4f5")]),
        ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    story.append(table)
    SimpleDocTemplate(str(dest), pagesize=landscape(A4), rightMargin=12*mm,
                      leftMargin=12*mm, topMargin=12*mm, bottomMargin=12*mm).build(story)
    return len(rows)

