from __future__ import annotations

from uuid import uuid4

from .digest import DigestEnhancer
from .detectors import DetectorRegistry, GenericRuleLLMReviewer
from .models import AuditEvent, ContractDocument, GoldStandard, ReviewMetrics, ReviewReport, RulePack, TaskState, utc_now_iso
from .scoring import score_report
from .storage import PlatformStore


class ReviewWorkflowRunner:
    def __init__(
        self,
        store: PlatformStore,
        *,
        engine_name: str = "workflow_rule_engine_v1",
        digest_enhancer: DigestEnhancer | None = None,
        generic_rule_reviewer: GenericRuleLLMReviewer | None = None,
    ) -> None:
        self.store = store
        self.engine_name = engine_name
        self.detectors = DetectorRegistry(generic_rule_reviewer=generic_rule_reviewer)
        self.digest_enhancer = digest_enhancer

    def start_task(
        self,
        *,
        contract: ContractDocument,
        rule_pack: RulePack,
    ) -> str:
        task_id = uuid4().hex
        self.store.create_task(
            task_id,
            contract_name=contract.name,
            contract_type=contract.contract_type,
            rule_pack_id=rule_pack.id,
        )
        return task_id

    def run_task(
        self,
        task_id: str,
        *,
        contract: ContractDocument,
        rule_pack: RulePack,
        gold_standard: GoldStandard | None = None,
    ) -> ReviewReport:
        return self._run_with_task_id(
            task_id,
            contract=contract,
            rule_pack=rule_pack,
            gold_standard=gold_standard,
        )

    def run(
        self,
        *,
        contract: ContractDocument,
        rule_pack: RulePack,
        gold_standard: GoldStandard | None = None,
    ) -> ReviewReport:
        task_id = self.start_task(contract=contract, rule_pack=rule_pack)
        return self._run_with_task_id(
            task_id,
            contract=contract,
            rule_pack=rule_pack,
            gold_standard=gold_standard,
        )

    def _run_with_task_id(
        self,
        task_id: str,
        *,
        contract: ContractDocument,
        rule_pack: RulePack,
        gold_standard: GoldStandard | None = None,
    ) -> ReviewReport:
        audit_log: list[AuditEvent] = []

        def log(state: TaskState, step: str, message: str, payload: dict[str, object] | None = None) -> None:
            event = AuditEvent(
                timestamp=utc_now_iso(),
                state=state,
                step=step,
                message=message,
                payload=payload or {},
            )
            audit_log.append(event)
            self.store.add_event(task_id, state=state, step=step, message=message, payload=payload)

        try:
            log(
                "initialized",
                "bootstrap",
                "任务已创建，准备执行法务审查工作流。",
                {"contract": contract.name, "rule_pack": rule_pack.id},
            )
            log(
                "contract_parsed",
                "parse_contract",
                "合同内容已解析。",
                {"paragraph_count": len(contract.paragraphs), "contract_type": contract.contract_type},
            )
            log(
                "rules_loaded",
                "load_rules",
                "规则包已加载。",
                {"rule_count": len(rule_pack.rules)},
            )
            log(
                "reviewing",
                "detect_rules",
                "开始逐条执行规则检测器。",
                {"engine": self.engine_name},
            )

            findings = [self.detectors.detect(contract, rule) for rule in rule_pack.rules]
            metrics = ReviewMetrics.from_findings(findings)
            log(
                "report_ready",
                "build_report",
                "结构化审查报告已生成。",
                {
                    "risk_count": metrics.risk_count,
                    "pass_count": metrics.pass_count,
                    "na_count": metrics.na_count,
                    "needs_review_count": metrics.needs_review_count,
                },
            )

            report = ReviewReport(
                id=task_id,
                created_at=utc_now_iso(),
                engine_name=self.engine_name,
                task_state="report_ready",
                contract=contract,
                rule_pack=rule_pack,
                findings=findings,
                metrics=metrics,
                audit_log=audit_log,
                digest=None,
                scorecard=None,
            )
            if self.digest_enhancer:
                report.digest = self.digest_enhancer.build_digest(
                    contract_name=contract.name,
                    metrics=metrics,
                    findings=findings,
                )
                log(
                    "report_ready",
                    "summarize_report",
                    "审查摘要已生成。",
                    {
                        "generated_by": report.digest.generated_by if report.digest else "rules",
                        "model_name": report.digest.model_name if report.digest else "",
                    },
                )

            if gold_standard:
                report.scorecard = score_report(report, gold_standard)
                report.task_state = "evaluated"
                log(
                    "evaluated",
                    "score_report",
                    "已按金标准完成评分。",
                    {
                        "weighted_total": report.scorecard.weighted_total,
                        "precision": report.scorecard.precision,
                        "recall": report.scorecard.recall,
                    },
                )

            report.task_state = "completed"
            log(
                "completed",
                "complete",
                "任务完成。",
                {"task_id": report.id},
            )
            self.store.save_report(report)
            return report
        except Exception as exc:
            log(
                "failed",
                "abort",
                "任务执行失败。",
                {"error": str(exc)},
            )
            raise
