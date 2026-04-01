from __future__ import annotations

import io

from docx import Document
from docx.enum.text import WD_COLOR_INDEX
from docx.oxml import OxmlElement
from docx.shared import Pt
from docx.text.paragraph import Paragraph
from docx.text.run import Run

from .models import ReviewReport, format_display_time


STATUS_LABELS = {
    "risk": "命中风险",
    "pass": "无风险",
    "na": "N/A",
    "needs_review": "待复核",
}


def build_docx_report(report: ReviewReport) -> bytes:
    document = Document()
    document.styles["Normal"].font.name = "Songti SC"
    document.styles["Normal"].font.size = Pt(10.5)

    document.add_heading("法务智能体平台审查报告", level=0)
    meta = document.add_paragraph()
    meta.add_run(f"合同名称：{report.contract.name}\n")
    meta.add_run(f"合同类型：{report.contract.contract_type}\n")
    meta.add_run(f"规则包：{report.rule_pack.name} {report.rule_pack.version}\n")
    meta.add_run(f"生成时间：{format_display_time(report.created_at)}\n")
    meta.add_run(f"引擎：{report.engine_name}")

    document.add_heading("一、审查摘要", level=1)
    for label, value in [
        ("命中风险", report.metrics.risk_count),
        ("无风险", report.metrics.pass_count),
        ("N/A", report.metrics.na_count),
        ("待复核", report.metrics.needs_review_count),
    ]:
        document.add_paragraph(f"{label}：{value}", style="List Bullet")

    if report.scorecard:
        document.add_heading("二、评分结果", level=1)
        p = document.add_paragraph()
        p.add_run(f"总分：{report.scorecard.weighted_total}\n")
        for label, score in report.scorecard.weighted_breakdown.items():
            p.add_run(f"{label}：{score}\n")
        p.add_run(
            f"Precision：{report.scorecard.precision}；Recall：{report.scorecard.recall}；F1：{report.scorecard.f1}"
        )

    document.add_heading("三、逐条审查结论", level=1)
    for finding in report.findings:
        document.add_heading(f"规则 {finding.sequence}：{finding.title}", level=2)
        document.add_paragraph(f"结论：{STATUS_LABELS.get(finding.status, finding.status)}")
        document.add_paragraph(f"严重性：{finding.severity}；置信度：{round(finding.confidence * 100)}%")
        document.add_paragraph(f"摘要：{finding.summary}")
        document.add_paragraph(f"理由：{finding.rationale}")
        if finding.evidence:
            document.add_paragraph("证据：")
            for evidence in finding.evidence:
                document.add_paragraph(
                    f"第 {evidence.paragraph_index} 段：{evidence.text}",
                    style="List Bullet",
                )
        document.add_paragraph(f"建议修订：{finding.suggested_revision or '无'}")
        document.add_paragraph(f"跟进提示：{finding.followup or '无'}")

    document.add_heading("四、审计时间线", level=1)
    for event in report.audit_log:
        document.add_paragraph(
            f"{format_display_time(event.timestamp)} | {event.step} | {event.message}",
            style="List Bullet",
        )

    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def build_revised_docx(report: ReviewReport, source_docx: bytes) -> bytes:
    document = Document(io.BytesIO(source_docx))
    paragraph_map = _indexed_non_empty_paragraphs(document)
    _prepend_revision_notice(document, report)

    unanchored_findings = []
    for finding in report.findings:
        if finding.status in {"pass", "na"}:
            continue
        target_refs = [item.paragraph_index for item in finding.evidence if item.paragraph_index in paragraph_map]
        if not target_refs:
            unanchored_findings.append(finding)
            continue
        target_paragraph = paragraph_map[target_refs[0]]
        _annotate_paragraph(target_paragraph, finding)
        if finding.status == "risk":
            _insert_revision_block(target_paragraph, finding)

    if unanchored_findings:
        _append_unanchored_findings(document, unanchored_findings)

    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def _indexed_non_empty_paragraphs(document: Document) -> dict[int, Paragraph]:
    mapping: dict[int, Paragraph] = {}
    index = 1
    for paragraph in document.paragraphs:
        if paragraph.text.strip():
            mapping[index] = paragraph
            index += 1
    return mapping


def _prepend_revision_notice(document: Document, report: ReviewReport) -> None:
    anchor = document.paragraphs[0] if document.paragraphs else document.add_paragraph("")
    notice = anchor.insert_paragraph_before()
    notice.style = document.styles["Normal"]
    title_run = notice.add_run("LexFlow 修订说明")
    title_run.bold = True
    title_run.font.highlight_color = WD_COLOR_INDEX.YELLOW

    detail = anchor.insert_paragraph_before()
    detail.style = document.styles["Normal"]
    detail.add_run(
        f"本文件基于《{report.contract.name}》原始合同自动生成。"
        "LexFlow 已在相关条款上添加批注；命中风险的条款后紧跟“建议替换文本”或“修订建议”。"
    )


def _annotate_paragraph(paragraph: Paragraph, finding) -> None:
    if not paragraph.runs:
        paragraph.add_run(paragraph.text)
    highlight = WD_COLOR_INDEX.YELLOW if finding.status == "risk" else WD_COLOR_INDEX.GRAY_25
    for run in paragraph.runs:
        run.font.highlight_color = highlight
    comment_lines = [
        f"审查结论：{STATUS_LABELS.get(finding.status, finding.status)}",
        f"摘要：{finding.summary}",
        f"理由：{finding.rationale}",
    ]
    if finding.suggested_revision:
        comment_lines.append(f"建议修订：{finding.suggested_revision}")
    if finding.followup:
        comment_lines.append(f"跟进提示：{finding.followup}")
    paragraph.part.document.add_comment(
        paragraph.runs,
        "\n".join(comment_lines),
        author="LexFlow",
        initials="LF",
    )


def _insert_revision_block(paragraph: Paragraph, finding) -> None:
    block = _insert_paragraph_after(paragraph)
    prefix = block.add_run("【LexFlow 建议替换文本】")
    prefix.bold = True
    prefix.font.color.rgb = _rgb("B42318")
    prefix.font.highlight_color = WD_COLOR_INDEX.YELLOW

    suggestion = (finding.suggested_revision or "").strip()
    if suggestion:
        block.add_run("\n")
        suggestion_run = block.add_run(suggestion)
        suggestion_run.font.color.rgb = _rgb("B42318")
        suggestion_run.underline = True

    rationale = _insert_paragraph_after(block)
    reason_prefix = rationale.add_run("【修订说明】")
    reason_prefix.bold = True
    reason_prefix.font.color.rgb = _rgb("92400E")
    reason_text = rationale.add_run(f" {finding.summary}。{finding.rationale}")
    reason_text.font.color.rgb = _rgb("92400E")


def _append_unanchored_findings(document: Document, findings) -> None:
    document.add_page_break()
    document.add_heading("LexFlow 未定位到原文的审查点", level=1)
    for finding in findings:
        p = document.add_paragraph(style="List Bullet")
        p.add_run(f"规则 {finding.sequence}：{finding.title} | {STATUS_LABELS.get(finding.status, finding.status)}\n").bold = True
        p.add_run(f"摘要：{finding.summary}\n")
        p.add_run(f"理由：{finding.rationale}\n")
        if finding.suggested_revision:
            p.add_run(f"建议修订：{finding.suggested_revision}")


def _insert_paragraph_after(paragraph: Paragraph) -> Paragraph:
    new_p = OxmlElement("w:p")
    paragraph._p.addnext(new_p)
    return Paragraph(new_p, paragraph._parent)


def _rgb(value: str):
    from docx.shared import RGBColor

    return RGBColor.from_string(value)
