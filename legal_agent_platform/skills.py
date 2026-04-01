from __future__ import annotations

from dataclasses import dataclass

from .models import RulePack, RuleTemplate


@dataclass(slots=True)
class ReviewSkill:
    id: str
    name: str
    description: str
    rule_pack_name: str
    rule_pack_version: str
    rules: list[RuleTemplate]

    def as_rule_pack(self) -> RulePack:
        return RulePack(
            id=f"skill-{self.id}",
            name=self.rule_pack_name,
            version=self.rule_pack_version,
            source=f"skill://{self.id}",
            description=self.description,
            rules=self.rules,
            scope="skill",
        )


class ReviewSkillCatalog:
    def __init__(self) -> None:
        self._skills = {skill.id: skill for skill in _builtin_skills()}

    def list(self) -> list[ReviewSkill]:
        return list(self._skills.values())

    def get(self, skill_id: str) -> ReviewSkill:
        return self._skills[skill_id]


def _builtin_skills() -> list[ReviewSkill]:
    return [
        ReviewSkill(
            id="general-contract-review",
            name="通用合同审查",
            description="不依赖用户规则包，直接由模型按通用法务审查维度识别主要风险。",
            rule_pack_name="通用合同审查技能",
            rule_pack_version="2026.04",
            rules=[
                _skill_rule(
                    1,
                    "合同主体与授权",
                    "核查签约主体、授权代表、资质文件和签署权限是否清晰完整。",
                    "重点关注主体名称、统一社会信用代码、授权文件、法定代表人或授权代理人、签字盖章链路是否完整。",
                    "补齐主体识别信息、授权文件和签署页。",
                    "必要时要求对方补交授权委托书或签署依据。",
                    "主体,授权,营业执照,法定代表人,签字,盖章,授权委托书",
                ),
                _skill_rule(
                    2,
                    "服务范围与交付边界",
                    "核查服务内容、交付物、工作范围、排除事项和里程碑是否明确可执行。",
                    "重点关注服务范围是否过于笼统，是否缺少交付物清单、时间节点、验收前置条件或变更机制。",
                    "补齐服务清单、交付物定义、时间节点和变更流程。",
                    "必要时要求业务部门确认实际交付边界与责任分工。",
                    "服务范围,工作内容,交付物,里程碑,变更,排除事项,工作说明书",
                ),
                _skill_rule(
                    3,
                    "价款、发票与付款条件",
                    "核查合同价款、付款节点、发票要求、税费承担和付款前置条件是否平衡清晰。",
                    "重点关注预付款、付款触发条件、发票类型、开票时点、税费承担和付款是否与验收挂钩。",
                    "补齐付款触发条件、开票要求和逾期开票/付款的处理机制。",
                    "必要时同步核对财务和税务口径。",
                    "价款,付款,发票,税费,结算,对账,付款条件",
                ),
                _skill_rule(
                    4,
                    "验收、质量与整改机制",
                    "核查验收标准、验收流程、不合格处理、整改期限和拒收/解除救济是否充分。",
                    "重点关注验收标准是否客观、是否约定初验终验、不合格时是否有整改、拒收、赔偿或解除权。",
                    "补齐验收标准、验收节点和不合格救济。",
                    "必要时要求业务方确认技术标准和验收口径。",
                    "验收,交付,质量,整改,拒收,解除,测试,终验",
                ),
                _skill_rule(
                    5,
                    "违约责任与赔偿安排",
                    "核查违约责任、赔偿范围、违约金、责任上限和免责条款是否失衡。",
                    "重点关注单方责任过重、赔偿上限过高或过低、间接损失约定、违约金比例和免责范围。",
                    "调整违约责任为对等、可执行、与业务风险相匹配的安排。",
                    "必要时与业务负责人确认可接受的责任上限。",
                    "违约责任,赔偿,违约金,责任上限,免责,损失,赔付",
                ),
                _skill_rule(
                    6,
                    "期限、解除与终止后安排",
                    "核查合同期限、续期、单方解除、违约解除、便利解除和终止交接安排是否清晰。",
                    "重点关注解除触发条件、通知期限、退费、数据/资料返还、未结事项处理和过渡义务。",
                    "补齐解除触发条件、通知机制和终止后的清算交接。",
                    "必要时明确便利解除是否需要补偿。",
                    "期限,续期,解除,终止,通知,退费,交接,清算",
                ),
                _skill_rule(
                    7,
                    "保密、数据与知识产权",
                    "核查保密义务、个人信息/数据处理、成果归属、授权范围和侵权责任是否清晰。",
                    "重点关注数据出境、个人信息处理、保密例外、知识产权归属、使用授权范围和第三方侵权担保。",
                    "补齐保密例外、数据处理边界和成果归属条款。",
                    "必要时按数据合规要求补充附件或 DPA。",
                    "保密,数据,个人信息,知识产权,成果,授权,侵权",
                ),
                _skill_rule(
                    8,
                    "争议解决与适用法律",
                    "核查适用法律、争议解决方式、管辖连接点、送达条款和语言版本效力是否清晰。",
                    "重点关注仲裁/诉讼条款是否明确，管辖法院或仲裁机构是否可识别，送达地址是否完整。",
                    "补齐明确的争议解决机构、连接点和送达机制。",
                    "必要时按公司诉讼策略统一争议解决口径。",
                    "争议解决,适用法律,仲裁,法院,管辖,送达,法律适用",
                ),
            ],
        )
    ]


def _skill_rule(
    sequence: int,
    title: str,
    requirement: str,
    note: str,
    draft_clause: str,
    followup: str,
    keywords: str,
) -> RuleTemplate:
    return RuleTemplate(
        id=f"SKILL-GENERAL-{sequence:03d}",
        sequence=sequence,
        title=title,
        severity="中",
        keywords=[item.strip() for item in keywords.split(",") if item.strip()],
        review_requirement=requirement,
        review_note=note,
        draft_clause=draft_clause,
        alternative_clause_1="",
        alternative_clause_2="",
        followup_1=followup,
        followup_2="",
        applicable_contract_types=[],
        decision_policy="contextual",
        must_include_any=[],
        must_exclude_any=[],
    )
