# -*- coding: utf-8 -*-
"""Report generation utilities for AI Safety Sentinel."""
from __future__ import annotations

import csv
import json
import os
from collections import Counter
from datetime import datetime, timedelta
from html import escape
from pathlib import Path

import cv2

PROJECT_NAME = os.environ.get("AI_SENTINEL_PROJECT_NAME", "AI安全哨兵施工现场智能巡检项目")
DEFAULT_RESPONSIBLE = os.environ.get("AI_SENTINEL_RESPONSIBLE", "现场安全负责人")
DEFAULT_DEADLINE_DAYS = int(os.environ.get("AI_SENTINEL_DEADLINE_DAYS", "3") or 3)

SEVERITY_LABELS = {
    "critical": "重大风险",
    "high": "高风险",
    "medium": "中风险",
    "low": "低风险",
    "minor": "一般风险",
}
STATUS_LABELS = {
    "pending": "待整改",
    "unresolved": "待整改",
    "resolved": "已整改",
    "closed": "已关闭",
}

STANDARD_MAP = {
    "helmet": ("JGJ59-2011", "进入施工现场人员必须正确佩戴安全帽，安全防护用品应符合现场安全管理要求。"),
    "安全帽": ("JGJ59-2011", "进入施工现场人员必须正确佩戴安全帽，安全防护用品应符合现场安全管理要求。"),
    "vest": ("JGJ59-2011", "现场作业人员应按要求穿戴反光背心等个人防护用品，保持作业区域可识别、可管控。"),
    "反光衣": ("JGJ59-2011", "现场作业人员应按要求穿戴反光背心等个人防护用品，保持作业区域可识别、可管控。"),
    "fire": ("JGJ59-2011", "施工现场动火、消防器材、易燃物管理应符合安全检查标准，严禁违规明火作业。"),
    "smoke": ("JGJ59-2011", "施工现场消防安全管理应落实巡查、预警和处置要求，发现烟雾等异常应立即核查。"),
    "intrusion": ("JGJ59-2011", "危险作业区域应设置隔离、防护和警示措施，非作业人员不得进入危险区域。"),
}


def now_text() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def ensure_report_dir(report_dir) -> Path:
    path = Path(report_dir)
    path.mkdir(parents=True, exist_ok=True)
    return path


def report_filename(prefix: str, ext: str) -> str:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    return f"AI智能巡检_{prefix}_{stamp}.{ext.lstrip('.')}"


def notice_filename(record: dict, ext: str = "html") -> str:
    rid = record.get("id", "unknown")
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    return f"AI智能巡检_整改通知单_{rid}_{stamp}.{ext.lstrip('.')}"


def _esc(value) -> str:
    return escape("" if value is None else str(value))


def _label_severity(value) -> str:
    return SEVERITY_LABELS.get(value, value or "未定级")


def _label_status(value) -> str:
    return STATUS_LABELS.get(value, value or "待整改")


def match_standard(record: dict, rule: dict | None = None) -> dict:
    rule = rule or {}
    if rule:
        return {
            "code": rule.get("rule_code") or record.get("rule_code") or "JGJ59-2011",
            "standard": rule.get("reference_standard") or record.get("reference_standard") or "JGJ59-2011 建筑施工安全检查标准",
            "clause": rule.get("description") or rule.get("clause") or "按建筑施工安全检查标准执行。",
            "requirement": rule.get("corrective_action") or "立即整改并完成复查闭环。",
        }
    text = f"{record.get('violation_type', '')} {record.get('rule_code', '')}".lower()
    for key, (_, clause) in STANDARD_MAP.items():
        if key.lower() in text:
            return {
                "code": record.get("rule_code") or "JGJ59-2011",
                "standard": "JGJ59-2011 建筑施工安全检查标准",
                "clause": clause,
                "requirement": "按规范补齐安全防护措施，现场复查合格后关闭隐患。",
            }
    return {
        "code": record.get("rule_code") or "JGJ59-2011",
        "standard": record.get("reference_standard") or "JGJ59-2011 建筑施工安全检查标准",
        "clause": "施工现场应落实安全生产、文明施工和隐患排查治理要求。",
        "requirement": "请现场负责人立即核查，完成整改并提交复查结果。",
    }


def deadline_text(record: dict, days: int = DEFAULT_DEADLINE_DAYS) -> str:
    sev = record.get("severity")
    if sev in ("critical", "high"):
        return "立即整改，原则上30分钟内完成初步处置并提交复查。"
    dt = datetime.now() + timedelta(days=days)
    return f"请于 {dt.strftime('%Y-%m-%d')} 前完成整改并提交复查。"


def _snapshot_path(record: dict) -> str:
    """返回抓拍图的本地绝对路径（供 PDF/DOCX 嵌入使用）。优先使用裁剪后的工人特写。"""
    crop_path = _crop_violator_crop_path(record)
    if crop_path and os.path.exists(crop_path):
        return crop_path
    for key in ("snapshot_path", "img_filename", "image_path"):
        value = record.get(key)
        if value and os.path.exists(str(value)):
            return str(value)
    return ""


def _snapshot_url(record: dict) -> str:
    """返回抓拍图的 HTTP URL（供 HTML 整改单在浏览器中显示）。优先使用裁剪后的工人特写。

    数据库中 image_path 存储的是绝对路径，这里转换为 Flask 路由 /results/<文件名>。
    若文件不存在或路径无法识别，返回空字符串。
    """
    crop_path = _crop_violator_crop_path(record)
    if crop_path and os.path.exists(crop_path):
        return f"/results/{os.path.basename(crop_path)}"
    for key in ("snapshot_path", "img_filename", "image_path"):
        value = record.get(key)
        if not value:
            continue
        path = str(value)
        if not os.path.exists(path):
            continue
        fname = os.path.basename(path)
        return f"/results/{fname}"
    return ""


def _parse_bbox(record: dict):
    """解析违规记录中的bbox，格式为[x,y,w,h]列表。"""
    bbox = record.get("bbox")
    if not bbox:
        return None
    if isinstance(bbox, str):
        try:
            bbox = json.loads(bbox)
        except (json.JSONDecodeError, TypeError):
            return None
    if not isinstance(bbox, (list, tuple)) or len(bbox) < 4:
        return None
    try:
        return [int(v) for v in bbox[:4]]
    except (TypeError, ValueError):
        return None


def _crop_violator_crop_path(record: dict) -> str:
    """根据违规工人的bbox从原图裁剪特写图片并保存，返回裁剪后图片路径。
    在原图基础上扩展1.2倍范围，保留完整人员和周围部分场景便于识别。
    """
    bbox = _parse_bbox(record)
    if not bbox:
        return ""
    img_path = record.get("image_path") or record.get("snapshot_path")
    if not img_path or not os.path.exists(str(img_path)):
        return ""
    img_path = str(img_path)
    base_dir = os.path.dirname(img_path)
    rid = record.get("id", "unknown")
    crop_fname = f"crop_violator_{rid}.jpg"
    crop_path = os.path.join(base_dir, crop_fname)
    if os.path.exists(crop_path):
        return crop_path
    try:
        img = cv2.imread(img_path)
        if img is None:
            return ""
        h, w = img.shape[:2]
        x, y, bw, bh = bbox
        pad_x = int(bw * 0.15)
        pad_y = int(bh * 0.10)
        x1 = max(0, x - pad_x)
        y1 = max(0, y - pad_y)
        x2 = min(w, x + bw + pad_x)
        y2 = min(h, y + bh + pad_y)
        crop = img[y1:y2, x1:x2]
        if crop.size == 0:
            return ""
        cv2.imwrite(crop_path, crop, [cv2.IMWRITE_JPEG_QUALITY, 92])
        return crop_path
    except Exception as e:
        print(f"[裁剪违规工人图失败] record={rid}: {e}")
        return ""


def _format_location(record: dict) -> str:
    """格式化违规位置显示，不再显示原始坐标，而是描述性位置。"""
    cam_loc = record.get("camera_location") or record.get("location")
    if cam_loc:
        return str(cam_loc)
    img_path = record.get("image_path") or ""
    if "video" in str(img_path).lower():
        return "视频监控区域"
    if "camera" in str(img_path).lower():
        return "摄像头抓拍区域"
    return "图像识别区域"


def notice_rows(record: dict, rule: dict | None = None, deadline_days: int = DEFAULT_DEADLINE_DAYS) -> list[tuple[str, str]]:
    standard = match_standard(record, rule)
    return [
        ("项目名称", PROJECT_NAME),
        ("通知单编号", f"ZG-{record.get('id', '')}"),
        ("生成时间", now_text()),
        ("违规位置", _format_location(record)),
        ("违规类型", str(record.get("violation_type") or "未知违规")),
        ("违反规范条款", f"{standard['standard']} / {standard['code']}：{standard['clause']}"),
        ("风险等级", _label_severity(record.get("severity"))),
        ("整改责任人", str(record.get("responsible_person") or DEFAULT_RESPONSIBLE)),
        ("整改期限", deadline_text(record, deadline_days)),
        ("整改要求", standard["requirement"]),
        ("复查标准", "复查抓拍画面与现场核验均满足规范要求，无同类隐患后关闭记录。"),
        ("整改状态", _label_status(record.get("status"))),
        ("发现时间", str(record.get("created_at") or "")),
    ]


def write_html_report(report_dir, filename, html_text):
    report_dir = ensure_report_dir(report_dir)
    path = report_dir / filename
    path.write_text(html_text, encoding="utf-8")
    return path


def build_rectification_notice(record, rule=None):
    rows = "".join(f"<tr><th>{_esc(k)}</th><td>{_esc(v)}</td></tr>" for k, v in notice_rows(record, rule))
    img_url = _snapshot_url(record)
    img_html = f'<img class="shot" src="{_esc(img_url)}" />' if img_url else '<div class="shot empty">暂无抓拍图</div>'
    return f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><title>整改违规通知单</title>
<style>body{{font-family:'Microsoft YaHei',Arial,sans-serif;margin:32px;color:#111}}h1{{text-align:center}}table{{width:100%;border-collapse:collapse}}th,td{{border:1px solid #777;padding:10px;text-align:left;vertical-align:top}}th{{width:160px;background:#f1f5f9}}.shot{{max-width:680px;max-height:360px;border:1px solid #888;display:block;margin:16px auto}}.empty{{height:160px;display:flex;align-items:center;justify-content:center;background:#f8fafc}}.watermark{{position:fixed;right:24px;bottom:18px;color:#888;font-size:12px}}</style></head><body>
<h1>施工现场安全隐患整改通知单</h1>{img_html}<table>{rows}</table><p>签发人：__________　整改责任人：__________　复查人：__________</p><div class="watermark">{_esc(PROJECT_NAME)} / {_esc(now_text())}</div></body></html>"""


def _pdf_doc(path, pagesize=None, landscape_mode=False):
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.platypus import SimpleDocTemplate
    size = pagesize or (landscape(A4) if landscape_mode else A4)
    return SimpleDocTemplate(str(path), pagesize=size, rightMargin=32, leftMargin=32, topMargin=40, bottomMargin=36)


def _pdf_styles():
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.cidfonts import UnicodeCIDFont
    pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
    styles = getSampleStyleSheet()
    for key in styles.byName:
        styles[key].fontName = "STSong-Light"
    return styles


def _watermark(canvas, doc):
    canvas.saveState()
    canvas.setFont("STSong-Light", 9)
    canvas.setFillGray(0.55)
    canvas.drawRightString(doc.pagesize[0] - 32, 18, f"{PROJECT_NAME} / {now_text()}")
    canvas.setFillGray(0.9)
    canvas.setFont("STSong-Light", 24)
    canvas.translate(doc.pagesize[0] / 2, doc.pagesize[1] / 2)
    canvas.rotate(30)
    canvas.drawCentredString(0, 0, PROJECT_NAME)
    canvas.restoreState()


def _safe_paragraph(value, style):
    from reportlab.platypus import Paragraph
    return Paragraph(_esc(value).replace("\n", "<br/>"), style)


def write_notice_pdf(report_dir, record, rule=None):
    try:
        from reportlab.lib import colors
        from reportlab.lib.units import mm
        from reportlab.platypus import Image, Paragraph, Spacer, Table, TableStyle
        report_dir = ensure_report_dir(report_dir)
        path = report_dir / notice_filename(record, "pdf")
        styles = _pdf_styles()
        story = [Paragraph("施工现场安全隐患整改通知单", styles["Title"]), Spacer(1, 10)]
        img = _snapshot_path(record)
        if img:
            try:
                story += [Image(img, width=120*mm, height=70*mm, kind="proportional"), Spacer(1, 8)]
            except Exception:
                pass
        data = [[_safe_paragraph(k, styles["Normal"]), _safe_paragraph(v, styles["Normal"])] for k, v in notice_rows(record, rule)]
        table = Table(data, colWidths=[95, 405])
        table.setStyle(TableStyle([("FONTNAME", (0,0), (-1,-1), "STSong-Light"), ("GRID", (0,0), (-1,-1), 0.5, colors.grey), ("BACKGROUND", (0,0), (0,-1), colors.whitesmoke), ("VALIGN", (0,0), (-1,-1), "TOP"), ("PADDING", (0,0), (-1,-1), 6)]))
        story += [table, Spacer(1, 14), Paragraph("签发人：__________　整改责任人：__________　复查人：__________", styles["Normal"])]
        doc = _pdf_doc(path)
        doc.build(story, onFirstPage=_watermark, onLaterPages=_watermark)
        return path
    except ImportError:
        html = build_rectification_notice(record, rule)
        report_dir = ensure_report_dir(report_dir)
        html_path = report_dir / notice_filename(record, "html")
        html_path.write_text(html, encoding="utf-8")
        import subprocess
        try:
            subprocess.run(["wkhtmltopdf", str(html_path), str(html_path).replace(".html", ".pdf")], check=True, capture_output=True)
            return html_path.parent / (html_path.stem + ".pdf")
        except (subprocess.CalledProcessError, FileNotFoundError):
            raise RuntimeError("PDF导出失败：未安装reportlab库，请运行 'pip install reportlab' 安装依赖")


def write_notice_docx(report_dir, record, rule=None):
    from docx import Document
    from docx.shared import Inches
    report_dir = ensure_report_dir(report_dir)
    path = report_dir / notice_filename(record, "docx")
    doc = Document()
    doc.sections[0].header.paragraphs[0].text = f"{PROJECT_NAME} / {now_text()}"
    doc.add_heading("施工现场安全隐患整改通知单", level=0)
    img = _snapshot_path(record)
    if img:
        try:
            doc.add_picture(img, width=Inches(4.0))
        except Exception:
            pass
    table = doc.add_table(rows=0, cols=2)
    table.style = "Table Grid"
    for key, value in notice_rows(record, rule):
        cells = table.add_row().cells
        cells[0].text = str(key)
        cells[1].text = str(value)
    doc.add_paragraph("签发人：__________    整改责任人：__________    复查人：__________")
    doc.save(path)
    return path


def write_batch_notice_docx(report_dir, records, rule_lookup=None):
    from docx import Document
    from docx.shared import Inches
    report_dir = ensure_report_dir(report_dir)
    path = report_dir / report_filename("batch_rectification_notice", "docx")
    doc = Document()
    doc.sections[0].header.paragraphs[0].text = f"{PROJECT_NAME} / {now_text()}"
    doc.add_heading("施工现场安全隐患批量整改通知单", level=0)
    for idx, record in enumerate(records, start=1):
        if idx > 1:
            doc.add_page_break()
        doc.add_heading(f"隐患 {idx}：{record.get('violation_type', '未知违规')}", level=1)
        img = _snapshot_path(record)
        if img:
            try:
                doc.add_picture(img, width=Inches(3.8))
            except Exception:
                pass
        table = doc.add_table(rows=0, cols=2)
        table.style = "Table Grid"
        rule = rule_lookup(record) if rule_lookup else None
        for key, value in notice_rows(record, rule):
            cells = table.add_row().cells
            cells[0].text = str(key)
            cells[1].text = str(value)
    doc.save(path)
    return path


def write_batch_notice_pdf(report_dir, records, rule_lookup=None):
    try:
        from reportlab.lib import colors
        from reportlab.platypus import PageBreak, Paragraph, Spacer, Table, TableStyle
        report_dir = ensure_report_dir(report_dir)
        path = report_dir / report_filename("batch_rectification_notice", "pdf")
        styles = _pdf_styles()
        story = [Paragraph("施工现场安全隐患批量整改通知单", styles["Title"]), Spacer(1, 12)]
        for idx, record in enumerate(records, start=1):
            if idx > 1:
                story.append(PageBreak())
            story += [Paragraph(f"隐患 {idx}：{_esc(record.get('violation_type', '未知违规'))}", styles["Heading2"]), Spacer(1, 8)]
            rule = rule_lookup(record) if rule_lookup else None
            data = [[_safe_paragraph(k, styles["Normal"]), _safe_paragraph(v, styles["Normal"])] for k, v in notice_rows(record, rule)]
            table = Table(data, colWidths=[95, 405])
            table.setStyle(TableStyle([("FONTNAME", (0,0), (-1,-1), "STSong-Light"), ("GRID", (0,0), (-1,-1), 0.5, colors.grey), ("BACKGROUND", (0,0), (0,-1), colors.whitesmoke), ("VALIGN", (0,0), (-1,-1), "TOP"), ("PADDING", (0,0), (-1,-1), 6)]))
            story.append(table)
        doc = _pdf_doc(path)
        doc.build(story, onFirstPage=_watermark, onLaterPages=_watermark)
        return path
    except ImportError:
        raise RuntimeError("PDF导出失败：未安装reportlab库，请运行 'pip install reportlab' 安装依赖")


def _stats(records, sessions, stats):
    total_records = len(records)
    pending = len([r for r in records if r.get("status") not in ("resolved", "已整改", "closed")])
    resolved = total_records - pending
    rate = 100 if total_records == 0 else round(resolved / total_records * 100, 1)
    top = Counter([r.get("violation_type") or "未知违规" for r in records]).most_common(10)
    severity = Counter([_label_severity(r.get("severity")) for r in records])
    return {
        "total_sessions": stats.get("total_sessions", len(sessions)),
        "total_detections": stats.get("total_detections", 0),
        "total_alerts": stats.get("total_alerts", total_records),
        "total_records": total_records,
        "pending": pending,
        "resolved": resolved,
        "completion_rate": rate,
        "top": top,
        "severity": severity,
    }


def build_safety_check_report(stats, records, sessions):
    s = _stats(records, sessions, stats)
    rows = "".join(f"<tr><td>{_esc(r.get('id'))}</td><td>{_esc(r.get('violation_type'))}</td><td>{_esc(_label_severity(r.get('severity')))}</td><td>{_esc(_label_status(r.get('status')))}</td><td>{_esc(r.get('created_at'))}</td><td>{_esc(match_standard(r)['clause'])}</td></tr>" for r in records[:200]) or '<tr><td colspan="6">暂无隐患记录</td></tr>'
    top_rows = "".join(f"<li>{_esc(k)}：{v} 次</li>" for k, v in s["top"]) or "<li>暂无</li>"
    pending_rows = "".join(f"<li>#{_esc(r.get('id'))} {_esc(r.get('violation_type'))} / {_esc(_label_severity(r.get('severity')))} / {_esc(r.get('created_at'))}</li>" for r in records if r.get('status') not in ('resolved','已整改','closed')) or "<li>暂无未整改隐患</li>"
    return f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><title>施工现场安全检查报告</title><style>body{{font-family:'Microsoft YaHei',Arial,sans-serif;margin:32px;color:#111;line-height:1.6}}h1{{text-align:center}}.grid{{display:grid;grid-template-columns:repeat(4,1fr);gap:12px}}.card{{border:1px solid #aaa;background:#f8fafc;padding:12px}}.card b{{font-size:24px;color:#0369a1}}table{{width:100%;border-collapse:collapse}}th,td{{border:1px solid #888;padding:8px;font-size:13px;vertical-align:top}}th{{background:#f1f5f9}}.watermark{{position:fixed;right:24px;bottom:18px;color:#888;font-size:12px}}</style></head><body><h1>施工现场安全检查报告</h1><p>项目名称：{_esc(PROJECT_NAME)}　生成时间：{_esc(now_text())}</p><div class="grid"><div class="card">巡检批次<br><b>{s['total_sessions']}</b></div><div class="card">隐患总数<br><b>{s['total_records']}</b></div><div class="card">待整改<br><b>{s['pending']}</b></div><div class="card">整改完成率<br><b>{s['completion_rate']}%</b></div></div><h2>项目巡检概况</h2><p>系统基于视觉识别、规范知识库和整改跟踪数据生成本报告，覆盖现场违规识别、隐患闭环和监管留痕。</p><h2>高频违规TOP排行</h2><ol>{top_rows}</ol><h2>全部隐患明细</h2><table><thead><tr><th>ID</th><th>违规类型</th><th>风险等级</th><th>整改状态</th><th>发现时间</th><th>规范依据</th></tr></thead><tbody>{rows}</tbody></table><h2>未整改风险清单</h2><ul>{pending_rows}</ul><h2>整改建议</h2><p>优先处理高风险和重大风险隐患；对高频违规区域加密巡检；整改后保留复查图片和责任人确认记录。</p><div class="watermark">{_esc(PROJECT_NAME)} / {_esc(now_text())}</div></body></html>"""


def write_safety_report_docx(report_dir, stats, records, sessions):
    from docx import Document
    report_dir = ensure_report_dir(report_dir)
    path = report_dir / report_filename("safety_check_report", "docx")
    s = _stats(records, sessions, stats)
    doc = Document()
    doc.sections[0].header.paragraphs[0].text = f"{PROJECT_NAME} / {now_text()}"
    doc.add_heading("施工现场安全检查报告", level=0)
    doc.add_paragraph(f"项目名称：{PROJECT_NAME}")
    doc.add_paragraph(f"生成时间：{now_text()}")
    doc.add_heading("一、项目巡检概况", level=1)
    for k, v in [("巡检批次", s['total_sessions']), ("隐患总数", s['total_records']), ("待整改", s['pending']), ("已整改", s['resolved']), ("整改完成率", f"{s['completion_rate']}%")]:
        doc.add_paragraph(f"{k}：{v}")
    doc.add_heading("二、高频违规TOP排行", level=1)
    for name, count in s['top'] or [("暂无", 0)]:
        doc.add_paragraph(f"{name}：{count} 次")
    doc.add_heading("三、全部隐患明细", level=1)
    table = doc.add_table(rows=1, cols=6)
    table.style = "Table Grid"
    for i, h in enumerate(["ID", "违规类型", "风险等级", "整改状态", "发现时间", "规范依据"]):
        table.rows[0].cells[i].text = h
    for r in records[:200]:
        cells = table.add_row().cells
        values = [r.get('id'), r.get('violation_type'), _label_severity(r.get('severity')), _label_status(r.get('status')), r.get('created_at'), match_standard(r)['clause']]
        for i, value in enumerate(values):
            cells[i].text = str(value or "")
    doc.add_heading("四、整改建议", level=1)
    doc.add_paragraph("优先处理高风险和重大风险隐患；对高频违规区域加密巡检；整改后保留复查图片和责任人确认记录。")
    doc.save(path)
    return path


def write_safety_report_pdf(report_dir, stats, records, sessions):
    try:
        from reportlab.lib import colors
        from reportlab.platypus import Paragraph, Spacer, Table, TableStyle
        report_dir = ensure_report_dir(report_dir)
        path = report_dir / report_filename("safety_check_report", "pdf")
        styles = _pdf_styles()
        s = _stats(records, sessions, stats)
        story = [Paragraph("施工现场安全检查报告", styles["Title"]), Paragraph(f"项目名称：{PROJECT_NAME}　生成时间：{now_text()}", styles["Normal"]), Spacer(1, 10)]
        story.append(Paragraph(f"巡检批次：{s['total_sessions']}　隐患总数：{s['total_records']}　待整改：{s['pending']}　整改完成率：{s['completion_rate']}%", styles["Normal"]))
        story += [Spacer(1, 10), Paragraph("高频违规TOP排行", styles["Heading2"])]
        for name, count in s['top'] or [("暂无", 0)]:
            story.append(Paragraph(f"{name}：{count} 次", styles["Normal"]))
        story += [Spacer(1, 10), Paragraph("全部隐患明细", styles["Heading2"])]
        cell_style = styles["Normal"].clone("CellStyle")
        cell_style.fontSize = 8
        cell_style.leading = 11
        header_style = styles["Normal"].clone("HeaderStyle")
        header_style.fontSize = 8
        header_style.fontName = "STSong-Light"
        data = [[Paragraph("ID", header_style), Paragraph("违规类型", header_style), Paragraph("等级", header_style), Paragraph("状态", header_style), Paragraph("发现时间", header_style), Paragraph("规范依据", header_style)]]
        for r in records[:120]:
            data.append([
                Paragraph(str(r.get('id','')), cell_style),
                Paragraph(str(r.get('violation_type','')), cell_style),
                Paragraph(_label_severity(r.get('severity')), cell_style),
                Paragraph(_label_status(r.get('status')), cell_style),
                Paragraph(str(r.get('created_at','')), cell_style),
                Paragraph(match_standard(r)['clause'][:100], cell_style),
            ])
        table = Table(data, repeatRows=1, colWidths=[35, 120, 45, 50, 110, 380])
        table.setStyle(TableStyle([("FONTNAME", (0,0), (-1,-1), "STSong-Light"), ("GRID", (0,0), (-1,-1), 0.5, colors.grey), ("BACKGROUND", (0,0), (-1,0), colors.whitesmoke), ("VALIGN", (0,0), (-1,-1), "TOP"), ("FONTSIZE", (0,0), (-1,-1), 8)]))
        story.append(table)
        doc = _pdf_doc(path, landscape_mode=True)
        doc.build(story, onFirstPage=_watermark, onLaterPages=_watermark)
        return path
    except ImportError:
        html = build_safety_check_report(stats, records, sessions)
        report_dir = ensure_report_dir(report_dir)
        html_path = report_dir / report_filename("safety_check_report", "html")
        html_path.write_text(html, encoding="utf-8")
        import subprocess
        try:
            subprocess.run(["wkhtmltopdf", str(html_path), str(html_path).replace(".html", ".pdf")], check=True, capture_output=True)
            return html_path.parent / (html_path.stem + ".pdf")
        except (subprocess.CalledProcessError, FileNotFoundError):
            raise RuntimeError("PDF导出失败：未安装reportlab库，请运行 'pip install reportlab' 安装依赖")


def write_safety_report_xlsx(report_dir, stats, records, sessions):
    from openpyxl import Workbook
    from openpyxl.chart import BarChart, PieChart, Reference
    from openpyxl.styles import Alignment, Font, PatternFill
    report_dir = ensure_report_dir(report_dir)
    path = report_dir / report_filename("safety_check_report", "xlsx")
    s = _stats(records, sessions, stats)
    wb = Workbook()
    ws = wb.active
    ws.title = "巡检概况"
    ws["A1"] = "施工现场安全检查报告"
    ws["A1"].font = Font(size=18, bold=True, color="0F172A")
    ws["A2"] = f"水印：{PROJECT_NAME} / {now_text()}"
    overview = [("项目名称", PROJECT_NAME), ("生成时间", now_text()), ("巡检批次", s['total_sessions']), ("隐患总数", s['total_records']), ("待整改", s['pending']), ("已整改", s['resolved']), ("整改完成率", s['completion_rate'] / 100)]
    for row, (k, v) in enumerate(overview, start=4):
        ws.cell(row=row, column=1, value=k)
        ws.cell(row=row, column=2, value=v)
    ws["B10"].number_format = "0.0%"
    detail = wb.create_sheet("隐患明细")
    headers = ["ID", "违规类型", "风险等级", "整改状态", "发现时间", "规范依据", "整改建议"]
    detail.append(headers)
    for r in records:
        std = match_standard(r)
        detail.append([r.get('id'), r.get('violation_type'), _label_severity(r.get('severity')), _label_status(r.get('status')), r.get('created_at'), std['clause'], std['requirement']])
    top = wb.create_sheet("统计排行")
    top.append(["违规类型", "次数"])
    for name, count in s['top']:
        top.append([name, count])
    if len(s['top']) > 0:
        chart = BarChart()
        chart.title = "高频违规TOP排行"
        chart.y_axis.title = "次数"
        chart.x_axis.title = "违规类型"
        data = Reference(top, min_col=2, min_row=1, max_row=len(s['top']) + 1)
        cats = Reference(top, min_col=1, min_row=2, max_row=len(s['top']) + 1)
        chart.add_data(data, titles_from_data=True)
        chart.set_categories(cats)
        top.add_chart(chart, "D2")
    pending = wb.create_sheet("未整改风险清单")
    pending.append(headers)
    for r in records:
        if r.get('status') not in ('resolved', '已整改', 'closed'):
            std = match_standard(r)
            pending.append([r.get('id'), r.get('violation_type'), _label_severity(r.get('severity')), _label_status(r.get('status')), r.get('created_at'), std['clause'], std['requirement']])
    for sheet in wb.worksheets:
        sheet.freeze_panes = "A2"
        for cell in sheet[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="0369A1")
            cell.alignment = Alignment(horizontal="center")
        for col in range(1, min(sheet.max_column, 8) + 1):
            sheet.column_dimensions[chr(64 + col)].width = 20 if col < 6 else 48
        for row in sheet.iter_rows():
            for cell in row:
                cell.alignment = Alignment(vertical="top", wrap_text=True)
    wb.save(path)
    return path


def write_analysis_csv(report_dir, records, sessions):
    report_dir = ensure_report_dir(report_dir)
    path = report_dir / report_filename("inspection_analysis", "csv")
    with path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(["水印", f"{PROJECT_NAME} / {now_text()}"])
        writer.writerow(["类型", "ID", "名称/文件", "违规/检测数量", "告警数量", "状态", "等级", "时间"])
        for item in sessions:
            writer.writerow(["检测记录", item.get("id"), item.get("img_filename"), item.get("total_detections"), item.get("total_alerts"), "", "", item.get("created_at")])
        for item in records:
            writer.writerow(["违规记录", item.get("id"), item.get("violation_type"), "", "", _label_status(item.get("status")), _label_severity(item.get("severity")), item.get("created_at")])
    return path


def list_generated_files(report_dir):
    report_dir = ensure_report_dir(report_dir)
    files = []
    for p in sorted(report_dir.glob("*"), key=lambda x: x.stat().st_mtime, reverse=True):
        if p.is_file():
            files.append({"name": p.name, "size": p.stat().st_size, "mtime": datetime.fromtimestamp(p.stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S"), "url": f"/reports/{p.name}"})
    return files
