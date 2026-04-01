from __future__ import annotations

import csv
import io
import json
import re
import textwrap
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Iterable
from uuid import uuid4

from docx import Document

from .models import ContractDocument, ContractParagraph, GoldStandard, GoldStandardRule, RulePack, RuleTemplate

NS = {"a": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}


def normalize(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def slugify(value: str) -> str:
    lowered = value.lower()
    lowered = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "-", lowered)
    lowered = re.sub(r"-{2,}", "-", lowered)
    return lowered.strip("-") or uuid4().hex[:8]


def split_terms(value: str) -> list[str]:
    return [item.strip() for item in re.split(r"[,\n，；;]+", value or "") if item.strip()]


def normalize_decision_policy(value: str | None, *, default: str = "contextual") -> str:
    normalized = (value or "").strip().lower()
    if normalized in {"required", "prohibited", "contextual"}:
        return normalized
    return default


def infer_decision_policy(title: str, requirement: str, note: str = "") -> str:
    joined = f"{title} {requirement} {note}"
    if any(term in joined for term in ["不应", "不得", "禁止", "避免"]):
        return "prohibited"
    if any(term in joined for term in ["应", "确保", "保证", "必须", "需", "单方面解约权", "开票"]):
        return "required"
    return "contextual"


def infer_contract_type(name: str, raw_text: str) -> str:
    combined = f"{name}\n{raw_text}".lower()
    if "dt" in combined or "得来速" in combined:
        return "DT"
    if "is" in combined:
        return "IS"
    if "车道" in raw_text and "停车位" in raw_text:
        return "DT"
    return "GENERAL"


def build_review_requirement(category: str, point: str, draft: str, alt: str) -> str:
    base = f"检查合同是否满足“{category}”要求。"
    if point:
        base += f" 重点核对：{point}"
    cues: list[str] = []
    if draft and draft != "N/A":
        cues.append("优先保留范本条款")
    if alt and alt != "N/A":
        cues.append("如已被修改，按可接受修改版本评估是否仍可接受")
    if cues:
        base += "；" + "，".join(cues) + "。"
    return normalize(base)


def build_review_note(row: dict[str, str]) -> str:
    parts: list[str] = []
    if row.get("D") and row["D"] != "N/A":
        parts.append("条款范本：" + row["D"])
    if row.get("E") and row["E"] != "N/A":
        parts.append("常见修改版本1：" + row["E"])
    if row.get("F") and row["F"] != "N/A":
        parts.append("对应说明1：" + row["F"])
    if row.get("G") and row["G"] != "N/A":
        parts.append("常见修改版本2：" + row["G"])
    if row.get("H") and row["H"] != "N/A":
        parts.append("对应说明2：" + row["H"])
    return normalize("\n\n".join(parts))


def extract_shared_strings(zf: zipfile.ZipFile) -> list[str]:
    root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
    shared: list[str] = []
    for si in root.findall("a:si", NS):
        parts = [node.text or "" for node in si.iterfind(".//a:t", NS)]
        shared.append("".join(parts))
    return shared


def load_sheet_rows(xlsx_path: Path) -> list[dict[str, str]]:
    with zipfile.ZipFile(xlsx_path) as zf:
        shared = extract_shared_strings(zf)
        sheet = ET.fromstring(zf.read("xl/worksheets/sheet1.xml"))

    rows: list[dict[str, str]] = []
    for row in sheet.findall(".//a:sheetData/a:row", NS):
        record: dict[str, str] = {}
        for cell in row.findall("a:c", NS):
            ref = cell.attrib["r"]
            col = re.match(r"[A-Z]+", ref)
            if not col:
                continue
            value_node = cell.find("a:v", NS)
            if value_node is None:
                value = ""
            elif cell.attrib.get("t") == "s":
                value = shared[int(value_node.text)]
            else:
                value = value_node.text or ""
            record[col.group(0)] = normalize(value)
        rows.append(record)
    return rows


def parse_rule_pack_from_xlsx(
    xlsx_path: Path,
    *,
    pack_id: str,
    name: str,
    version: str,
    description: str,
) -> RulePack:
    rules: list[RuleTemplate] = []
    for row in load_sheet_rows(xlsx_path):
        sequence = row.get("A", "").strip()
        title = row.get("B", "").strip()
        if not sequence.isdigit() or not title:
            continue
        requirement = build_review_requirement(
            category=title,
            point=row.get("C", ""),
            draft=row.get("D", ""),
            alt=row.get("E", "") or row.get("G", ""),
        )
        note = build_review_note(row)
        keyword_source = row.get("I", "") or title
        rules.append(
            RuleTemplate(
                id=f"{pack_id}-{int(sequence):03d}",
                sequence=int(sequence),
                title=title,
                severity=row.get("J", "").strip() or "高",
                keywords=split_terms(keyword_source),
                review_requirement=requirement,
                review_note=note,
                draft_clause=row.get("D", ""),
                alternative_clause_1=row.get("E", ""),
                alternative_clause_2=row.get("G", ""),
                followup_1=row.get("F", ""),
                followup_2=row.get("H", ""),
                applicable_contract_types=split_terms(row.get("K", "")),
                decision_policy=infer_decision_policy(title, requirement, note),
                must_include_any=split_terms(keyword_source),
            )
        )
    return RulePack(
        id=pack_id,
        name=name,
        version=version,
        source=str(xlsx_path),
        description=description,
        rules=rules,
        scope="builtin",
    )


def parse_rule_pack_from_csv_text(
    text: str,
    *,
    pack_id: str,
    name: str,
    version: str,
    description: str,
    source: str,
    scope: str = "custom",
) -> RulePack:
    reader = csv.DictReader(io.StringIO(text.lstrip("\ufeff")))
    rules: list[RuleTemplate] = []
    for fallback_index, row in enumerate(reader, start=1):
        enabled = (row.get("是否启用") or "启用").strip().lower()
        if enabled not in {"启用", "true", "1", "yes", "y"}:
            continue
        title = (row.get("检查项") or row.get("规则名称") or "").strip()
        if not title:
            continue
        sequence = fallback_index
        identifier = (row.get("规则项id") or f"{pack_id}-{sequence:03d}").strip()
        requirement = (row.get("审查要求") or "").strip()
        note = (row.get("审查说明") or "").strip()
        keywords = split_terms(row.get("关键词", ""))
        explicit_policy = normalize_decision_policy(row.get("规则模式"), default="")
        rules.append(
            RuleTemplate(
                id=identifier,
                sequence=sequence,
                title=title,
                severity=(row.get("风险程度") or "中").strip() or "中",
                keywords=keywords,
                review_requirement=requirement,
                review_note=note,
                draft_clause=(row.get("建议条款") or row.get("条款范本") or "").strip(),
                alternative_clause_1=(row.get("可选条款1") or row.get("常见修改版本（1）") or "").strip(),
                alternative_clause_2=(row.get("可选条款2") or row.get("常见修改版本（2）") or "").strip(),
                followup_1=(row.get("跟进提示") or row.get("内部相应跟进措施1") or "").strip(),
                followup_2=(row.get("内部相应跟进措施2") or "").strip(),
                applicable_contract_types=split_terms(row.get("适用合同类型", "")),
                decision_policy=explicit_policy or "contextual",
                must_include_any=split_terms(row.get("必备词", "")),
                must_exclude_any=split_terms(row.get("禁用词", "")),
            )
        )
    return RulePack(
        id=pack_id,
        name=name,
        version=version,
        source=source,
        description=description,
        rules=rules,
        scope=scope,
    )


def parse_rule_pack_from_json_text(text: str) -> RulePack:
    return RulePack.from_dict(json.loads(text))


def _paragraphs_from_docx(document: Document) -> list[ContractParagraph]:
    paragraphs: list[ContractParagraph] = []
    index = 1
    for paragraph in document.paragraphs:
        text = normalize(paragraph.text)
        if not text:
            continue
        paragraphs.append(ContractParagraph(index=index, text=text))
        index += 1
    return paragraphs


def parse_contract_bytes(filename: str, payload: bytes, *, contract_id: str | None = None) -> ContractDocument:
    extension = Path(filename).suffix.lower()
    if extension == ".docx":
        document = Document(io.BytesIO(payload))
        paragraphs = _paragraphs_from_docx(document)
        source_type = "docx"
    else:
        decoded = payload.decode("utf-8", errors="ignore")
        paragraphs = [
            ContractParagraph(index=index, text=line)
            for index, line in enumerate((normalize(item) for item in decoded.splitlines()), start=1)
            if line
        ]
        source_type = "text"

    raw_text = "\n".join(item.text for item in paragraphs)
    name = Path(filename).stem
    return ContractDocument(
        id=contract_id or slugify(name),
        name=name,
        filename=filename,
        source_type=source_type,
        contract_type=infer_contract_type(name, raw_text),
        paragraphs=paragraphs,
        raw_text=raw_text,
    )


def parse_contract_file(path: Path, *, contract_id: str | None = None) -> ContractDocument:
    return parse_contract_bytes(path.name, path.read_bytes(), contract_id=contract_id)


def _split_table_row(row: str) -> list[str]:
    return [cell.strip() for cell in row.strip().strip("|").split("|")]


def parse_paragraph_refs(text: str) -> list[int]:
    refs: list[int] = []
    for start, end in re.findall(r"第(\d+)(?:-(\d+))?段", text):
        start_value = int(start)
        end_value = int(end) if end else start_value
        refs.extend(range(start_value, end_value + 1))
    return sorted(set(refs))


def parse_gold_standard_markdown(
    markdown_path: Path,
    *,
    gold_id: str,
    name: str,
    contract_name: str,
) -> GoldStandard:
    lines = markdown_path.read_text(encoding="utf-8").splitlines()
    inside_table = False
    rules: list[GoldStandardRule] = []
    for line in lines:
        if line.startswith("| 规则ID |"):
            inside_table = True
            continue
        if inside_table and line.startswith("|---"):
            continue
        if inside_table and line.startswith("|"):
            cells = _split_table_row(line)
            if len(cells) < 6:
                continue
            if not cells[0].isdigit():
                continue
            rules.append(
                GoldStandardRule(
                    rule_id=int(cells[0]),
                    title=cells[1],
                    expected_status=cells[2],
                    severity=cells[3],
                    evidence_text=cells[4],
                    evidence_refs=parse_paragraph_refs(cells[4]),
                    note=cells[5],
                )
            )
            continue
        if inside_table and line.strip() == "":
            break
    return GoldStandard(
        id=gold_id,
        name=name,
        source=str(markdown_path),
        contract_name=contract_name,
        rules=rules,
    )


def shorten_clause(text: str, width: int = 220) -> str:
    return textwrap.shorten(normalize(text), width=width, placeholder="...")


def preview_rule_pack(rule_pack: RulePack, limit: int = 5) -> list[str]:
    return [
        shorten_clause(
            f"{item.sequence}. {item.title} | {item.severity} | {','.join(item.keywords[:4])}"
        )
        for item in rule_pack.rules[:limit]
    ]


def write_json(path: Path, data: dict[str, object]) -> None:
    import json

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def load_json(path: Path) -> dict[str, object]:
    import json

    return json.loads(path.read_text(encoding="utf-8"))


def find_first_existing(paths: Iterable[Path]) -> Path:
    for path in paths:
        if path.exists():
            return path
    raise FileNotFoundError("No candidate path exists.")
