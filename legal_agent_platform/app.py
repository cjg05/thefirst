from __future__ import annotations

import hashlib
import hmac
import json
import os
from pathlib import Path
from urllib.parse import quote, unquote
from uuid import uuid4

from fastapi import BackgroundTasks, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from .detectors import GenericRuleLLMReviewer
from .digest import DigestEnhancer
from .exports import build_docx_report, build_revised_docx
from .llm import LLMSettingsStore
from .models import ContractDocument, GoldStandard, ReviewReport, RulePack, format_display_time, to_dict
from .parsers import (
    load_json,
    parse_contract_bytes,
    parse_rule_pack_from_csv_text,
    parse_rule_pack_from_json_text,
    slugify,
    write_json,
)
from .skills import ReviewSkillCatalog
from .storage import PlatformStore
from .workflow import ReviewWorkflowRunner

BASE_DIR = Path(__file__).resolve().parents[1]
TEMPLATE_DIR = BASE_DIR / "legal_agent_platform" / "templates"
STATIC_DIR = BASE_DIR / "legal_agent_platform" / "static"
SEED_DIR = BASE_DIR / "data" / "seed"
USER_DIR = BASE_DIR / "data" / "user"
DB_PATH = BASE_DIR / "data" / "runtime" / "platform.db"
LLM_SETTINGS_PATH = BASE_DIR / "data" / "runtime" / "llm_settings.json"
SOURCE_DOCS_DIR = BASE_DIR / "data" / "runtime" / "source_docs"
ACCESS_PASSWORD_ENV = "LEXFLOW_ACCESS_PASSWORD"
ACCESS_COOKIE_NAME = "lexflow_access"


class SeedCatalog:
    def __init__(self, seed_dir: Path, *, user_dir: Path | None = None) -> None:
        self.seed_dir = seed_dir
        self.user_dir = user_dir or (seed_dir.parent / "user")

    def _load_collection(self, folder: str, *, include_user: bool = False) -> list[dict[str, object]]:
        paths: list[Path] = []
        directory = self.seed_dir / folder
        if directory.exists():
            paths.extend(sorted(directory.glob("*.json")))
        if include_user:
            user_directory = self.user_dir / folder
            if user_directory.exists():
                paths.extend(sorted(user_directory.glob("*.json")))
        return [load_json(path) for path in paths]

    def rule_packs(self) -> list[RulePack]:
        packs = [RulePack.from_dict(item) for item in self._load_collection("rule_packs", include_user=True)]
        return sorted(packs, key=lambda item: (item.scope != "builtin", item.name, item.version))

    def contracts(self) -> list[ContractDocument]:
        return [ContractDocument.from_dict(item) for item in self._load_collection("contracts")]

    def gold_standards(self) -> list[GoldStandard]:
        return [GoldStandard.from_dict(item) for item in self._load_collection("gold_standards")]

    def get_rule_pack(self, pack_id: str) -> RulePack:
        for item in self.rule_packs():
            if item.id == pack_id:
                return item
        raise KeyError(pack_id)

    def get_contract(self, contract_id: str) -> ContractDocument:
        for item in self.contracts():
            if item.id == contract_id:
                return item
        raise KeyError(contract_id)

    def get_gold_standard(self, gold_id: str) -> GoldStandard:
        for item in self.gold_standards():
            if item.id == gold_id:
                return item
        raise KeyError(gold_id)

    def save_rule_pack(self, rule_pack: RulePack) -> Path:
        path = self.user_dir / "rule_packs" / f"{rule_pack.id}.json"
        write_json(path, to_dict(rule_pack))
        return path


def _source_doc_path(task_id: str, filename: str) -> Path:
    suffix = Path(filename).suffix.lower() or ".bin"
    return SOURCE_DOCS_DIR / f"{task_id}{suffix}"


def _has_revisable_source(task_id: str, report: ReviewReport) -> bool:
    return report.contract.source_type == "docx" and _source_doc_path(task_id, report.contract.filename).exists()


def _sample_contracts(contracts: list[ContractDocument]) -> list[ContractDocument]:
    procurement = [item for item in contracts if item.id.startswith("procurement-") or "采购合同" in item.name]
    return procurement or contracts


def _sample_rule_packs(rule_packs: list[RulePack]) -> list[RulePack]:
    procurement = [
        item
        for item in rule_packs
        if (item.id.startswith("procurement-") or "采购合同" in item.name) and item.scope == "builtin"
    ]
    return procurement or rule_packs


def _sample_gold_standards(gold_standards: list[GoldStandard], sample_contracts: list[ContractDocument]) -> list[GoldStandard]:
    contract_names = {item.name for item in sample_contracts}
    matched = [item for item in gold_standards if item.contract_name in contract_names]
    return matched


def _safe_next_path(value: str) -> str:
    candidate = unquote((value or "").strip()) or "/"
    if not candidate.startswith("/") or candidate.startswith("//"):
        return "/"
    return candidate


def create_app() -> FastAPI:
    app = FastAPI(title="法务智能体平台")
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
    templates = Jinja2Templates(directory=str(TEMPLATE_DIR))
    templates.env.filters["display_time"] = format_display_time
    access_password = os.environ.get(ACCESS_PASSWORD_ENV, "").strip()
    auth_enabled = bool(access_password)
    templates.env.globals["auth_enabled"] = auth_enabled
    access_cookie_value = hashlib.sha256(f"lexflow-access::{access_password}".encode("utf-8")).hexdigest()
    store = PlatformStore(DB_PATH)
    llm_settings_store = LLMSettingsStore(LLM_SETTINGS_PATH)
    workflow = ReviewWorkflowRunner(
        store,
        digest_enhancer=DigestEnhancer(llm_settings_store),
        generic_rule_reviewer=GenericRuleLLMReviewer(llm_settings_store),
    )
    catalog = SeedCatalog(SEED_DIR, user_dir=USER_DIR)
    skill_catalog = ReviewSkillCatalog()

    def _report_from_task(task_id: str) -> ReviewReport:
        task = store.get_task(task_id)
        if not task or not task.get("report_json"):
            raise HTTPException(status_code=404, detail="Report not found.")
        return ReviewReport.from_dict(json.loads(task["report_json"]))

    def _resolve_review_pack(*, contract: ContractDocument, rule_pack_id: str, skill_id: str) -> RulePack:
        selected_rule_pack = rule_pack_id.strip()
        if selected_rule_pack:
            return catalog.get_rule_pack(selected_rule_pack)
        settings = llm_settings_store.load()
        if not settings.is_configured():
            raise HTTPException(status_code=400, detail="未配置模型时，不能使用“无规则包”审查。请先在模型设置里配置 Kimi 或其他兼容模型。")
        selected_skill = skill_id.strip() or "general-contract-review"
        try:
            return skill_catalog.get(selected_skill).as_rule_pack()
        except KeyError as exc:
            raise HTTPException(status_code=400, detail="所选审查技能不存在。") from exc

    def _run_review_task(
        *,
        task_id: str,
        contract: ContractDocument,
        rule_pack: RulePack,
        gold: GoldStandard | None,
    ) -> None:
        try:
            workflow.run_task(task_id, contract=contract, rule_pack=rule_pack, gold_standard=gold)
        except Exception:
            return

    if auth_enabled:
        @app.middleware("http")
        async def password_gate(request: Request, call_next):  # type: ignore[no-untyped-def]
            path = request.url.path
            if path.startswith("/static") or path in {"/login"}:
                return await call_next(request)
            if request.cookies.get(ACCESS_COOKIE_NAME) == access_cookie_value:
                return await call_next(request)
            next_path = request.url.path
            if request.url.query:
                next_path += f"?{request.url.query}"
            encoded_next = quote(next_path, safe="")
            return RedirectResponse(url=f"/login?next={encoded_next}", status_code=303)

    @app.get("/login", response_class=HTMLResponse)
    async def login_page(request: Request, next: str = "/") -> HTMLResponse:
        if not auth_enabled:
            return RedirectResponse(url="/", status_code=303)
        if request.cookies.get(ACCESS_COOKIE_NAME) == access_cookie_value:
            return RedirectResponse(url=_safe_next_path(next), status_code=303)
        return templates.TemplateResponse(
            request,
            "login.html",
            {
                "error": "",
                "next": _safe_next_path(next),
            },
        )

    @app.post("/login", response_class=HTMLResponse)
    async def login_submit(
        request: Request,
        password: str = Form(""),
        next: str = Form("/"),
    ) -> HTMLResponse:
        if not auth_enabled:
            return RedirectResponse(url="/", status_code=303)
        target = _safe_next_path(next)
        if hmac.compare_digest(password, access_password):
            response = RedirectResponse(url=target, status_code=303)
            response.set_cookie(
                key=ACCESS_COOKIE_NAME,
                value=access_cookie_value,
                httponly=True,
                samesite="lax",
                max_age=60 * 60 * 12,
            )
            return response
        return templates.TemplateResponse(
            request,
            "login.html",
            {
                "error": "访问密码不正确，请重试。",
                "next": target,
            },
            status_code=401,
        )

    @app.post("/logout")
    async def logout() -> RedirectResponse:
        response = RedirectResponse(url="/login", status_code=303)
        response.delete_cookie(ACCESS_COOKIE_NAME)
        return response

    @app.get("/", response_class=HTMLResponse)
    async def index(request: Request) -> HTMLResponse:
        contracts = catalog.contracts()
        rule_packs = catalog.rule_packs()
        gold_standards = catalog.gold_standards()
        sample_contracts = _sample_contracts(contracts)
        sample_rule_packs = _sample_rule_packs(rule_packs)
        llm_settings = llm_settings_store.load()
        return templates.TemplateResponse(
            request,
            "index.html",
            {
                "rule_packs": rule_packs,
                "contracts": contracts,
                "gold_standards": gold_standards,
                "sample_contracts": sample_contracts,
                "sample_rule_packs": sample_rule_packs,
                "sample_gold_standards": _sample_gold_standards(gold_standards, sample_contracts),
                "tasks": store.list_tasks(10),
                "llm_settings": llm_settings,
                "review_skills": skill_catalog.list(),
            },
        )

    @app.get("/history", response_class=HTMLResponse)
    async def history(request: Request) -> HTMLResponse:
        return templates.TemplateResponse(
            request,
            "history.html",
            {
                "tasks": store.list_tasks(50),
            },
        )

    @app.get("/settings", response_class=HTMLResponse)
    async def settings(request: Request) -> HTMLResponse:
        return templates.TemplateResponse(
            request,
            "settings.html",
            {
                "llm_settings": llm_settings_store.load(),
                "saved": request.query_params.get("saved") == "1",
            },
        )

    @app.post("/settings/llm")
    async def update_llm_settings(
        enabled: str = Form("off"),
        provider: str = Form("openai_compatible"),
        provider_label: str = Form("OpenAI Compatible"),
        base_url: str = Form(""),
        model: str = Form(""),
        api_key: str = Form(""),
        temperature: float = Form(0.2),
        timeout_seconds: int = Form(60),
    ) -> RedirectResponse:
        llm_settings_store.update(
            enabled=enabled == "on",
            provider=provider,
            provider_label=provider_label,
            base_url=base_url,
            model=model,
            api_key=api_key,
            temperature=temperature,
            timeout_seconds=timeout_seconds,
        )
        return RedirectResponse(url="/settings?saved=1", status_code=303)

    @app.get("/rule-packs", response_class=HTMLResponse)
    async def rule_packs(request: Request) -> HTMLResponse:
        return templates.TemplateResponse(
            request,
            "rule_packs.html",
            {
                "rule_packs": catalog.rule_packs(),
                "imported": request.query_params.get("imported") == "1",
            },
        )

    @app.post("/rule-packs/import")
    async def import_rule_pack(
        pack_name: str = Form(...),
        pack_version: str = Form(...),
        description: str = Form(""),
        pasted_text: str = Form(""),
        file: UploadFile | None = File(default=None),
    ) -> RedirectResponse:
        payload: str
        source_name: str
        if file and file.filename:
            payload = (await file.read()).decode("utf-8", errors="ignore")
            source_name = file.filename
        elif pasted_text.strip():
            payload = pasted_text
            source_name = "pasted-rule-pack.csv"
        else:
            raise HTTPException(status_code=400, detail="请上传规则包文件或粘贴规则文本。")

        pack_id = f"custom-{slugify(pack_name)}-{slugify(pack_version) or uuid4().hex[:6]}"
        if source_name.lower().endswith(".json"):
            rule_pack = parse_rule_pack_from_json_text(payload)
            rule_pack.id = pack_id
            rule_pack.name = pack_name
            rule_pack.version = pack_version
            rule_pack.description = description or rule_pack.description
            rule_pack.source = source_name
            rule_pack.scope = "custom"
        else:
            rule_pack = parse_rule_pack_from_csv_text(
                payload,
                pack_id=pack_id,
                name=pack_name,
                version=pack_version,
                description=description or "用户导入规则包",
                source=source_name,
                scope="custom",
            )
        if not rule_pack.rules:
            raise HTTPException(status_code=400, detail="规则包为空或字段不符合模板。")
        catalog.save_rule_pack(rule_pack)
        return RedirectResponse(url="/rule-packs?imported=1", status_code=303)

    @app.post("/reviews/from-sample")
    async def review_from_sample(
        background_tasks: BackgroundTasks,
        contract_id: str = Form(...),
        rule_pack_id: str = Form(...),
        gold_standard_id: str = Form(""),
    ) -> RedirectResponse:
        contract = catalog.get_contract(contract_id)
        rule_pack = catalog.get_rule_pack(rule_pack_id)
        gold = catalog.get_gold_standard(gold_standard_id) if gold_standard_id else None
        task_id = workflow.start_task(contract=contract, rule_pack=rule_pack)
        background_tasks.add_task(
            _run_review_task,
            task_id=task_id,
            contract=contract,
            rule_pack=rule_pack,
            gold=gold,
        )
        return RedirectResponse(url=f"/tasks/{task_id}", status_code=303)

    @app.post("/reviews/upload")
    async def review_upload(
        background_tasks: BackgroundTasks,
        rule_pack_id: str = Form(""),
        skill_id: str = Form("general-contract-review"),
        gold_standard_id: str = Form(""),
        pasted_text: str = Form(""),
        file: UploadFile | None = File(default=None),
    ) -> RedirectResponse:
        payload: bytes
        filename: str
        if file and file.filename:
            payload = await file.read()
            filename = file.filename
        elif pasted_text.strip():
            payload = pasted_text.encode("utf-8")
            filename = "粘贴合同内容.txt"
        else:
            raise HTTPException(status_code=400, detail="请上传文件或粘贴合同内容。")
        contract = parse_contract_bytes(filename, payload)
        rule_pack = _resolve_review_pack(contract=contract, rule_pack_id=rule_pack_id, skill_id=skill_id)
        gold = catalog.get_gold_standard(gold_standard_id) if gold_standard_id and rule_pack.scope != "skill" else None
        task_id = workflow.start_task(contract=contract, rule_pack=rule_pack)
        if file and file.filename:
            source_path = _source_doc_path(task_id, file.filename)
            source_path.parent.mkdir(parents=True, exist_ok=True)
            source_path.write_bytes(payload)
        background_tasks.add_task(
            _run_review_task,
            task_id=task_id,
            contract=contract,
            rule_pack=rule_pack,
            gold=gold,
        )
        return RedirectResponse(url=f"/tasks/{task_id}", status_code=303)

    @app.get("/tasks/{task_id}", response_class=HTMLResponse)
    async def task_status(request: Request, task_id: str) -> HTMLResponse:
        task = store.get_task(task_id)
        if not task:
            raise HTTPException(status_code=404, detail="Task not found.")
        if task.get("report_json"):
            return RedirectResponse(url=f"/reports/{task_id}", status_code=303)
        return templates.TemplateResponse(
            request,
            "task_status.html",
            {
                "task": task,
                "events": store.list_events(task_id),
                "refresh": task["state"] not in {"completed", "failed"},
            },
        )

    @app.get("/reports/{task_id}", response_class=HTMLResponse)
    async def report_view(request: Request, task_id: str) -> HTMLResponse:
        task = store.get_task(task_id)
        if task and not task.get("report_json"):
            return RedirectResponse(url=f"/tasks/{task_id}", status_code=303)
        report = _report_from_task(task_id)
        return templates.TemplateResponse(
            request,
            "report.html",
            {
                "report": report,
                "task": task,
                "llm_settings": llm_settings_store.load(),
                "has_revisable_source": _has_revisable_source(task_id, report),
            },
        )

    @app.get("/reports/{task_id}/docx")
    async def report_docx(task_id: str) -> StreamingResponse:
        report = _report_from_task(task_id)
        content = build_docx_report(report)
        filename = f"{report.contract.name}-审查报告.docx"
        encoded_filename = quote(filename)
        return StreamingResponse(
            iter([content]),
            media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            headers={
                "Content-Disposition": f"attachment; filename=\"review-report.docx\"; filename*=UTF-8''{encoded_filename}"
            },
        )

    @app.get("/reports/{task_id}/revised-docx")
    async def report_revised_docx(task_id: str) -> StreamingResponse:
        report = _report_from_task(task_id)
        source_path = _source_doc_path(task_id, report.contract.filename)
        if report.contract.source_type != "docx" or not source_path.exists():
            raise HTTPException(status_code=404, detail="Revised contract export is only available for uploaded DOCX contracts.")
        content = build_revised_docx(report, source_path.read_bytes())
        filename = f"{report.contract.name}-修订版.docx"
        encoded_filename = quote(filename)
        return StreamingResponse(
            iter([content]),
            media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            headers={
                "Content-Disposition": f"attachment; filename=\"review-revision.docx\"; filename*=UTF-8''{encoded_filename}"
            },
        )

    @app.get("/api/reports/{task_id}.json")
    async def report_json(task_id: str) -> dict[str, object]:
        report = _report_from_task(task_id)
        return to_dict(report)

    @app.get("/api/rule-packs/{pack_id}.json")
    async def rule_pack_json(pack_id: str) -> dict[str, object]:
        rule_pack = catalog.get_rule_pack(pack_id)
        return to_dict(rule_pack)

    return app
