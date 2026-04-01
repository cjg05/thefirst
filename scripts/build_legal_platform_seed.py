#!/usr/bin/env python3
from __future__ import annotations

import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from legal_agent_platform.models import to_dict
from legal_agent_platform.parsers import parse_contract_bytes, parse_rule_pack_from_csv_text, write_json

SEED_DIR = BASE_DIR / "data" / "seed"

DEMO_CONTRACT_TEXT = """示例服务合同
甲方：星桥科技有限公司
乙方：云衡数字服务有限公司
双方就数据治理平台建设与运维服务事项，经协商一致订立本合同。
乙方应在合同生效后 120 日内完成系统部署、联调测试和上线准备，并提交交付物清单。
甲方应在收到符合约定的增值税专用发票且初步验收通过后 15 个工作日内支付对应阶段款项。
若乙方交付内容存在缺陷，甲方有权要求乙方在 10 个工作日内完成整改；整改后仍不符合约定的，甲方有权拒绝验收并要求乙方承担违约责任。
双方确认，验收标准应与甲方上游客户确认的项目验收标准保持一致；如标准发生变更，双方应以书面补充协议明确调整内容。
任一方违反保密义务或未按约履行核心义务并给对方造成损失的，应承担赔偿责任；甲方承担的违约赔偿总额以合同总价的 20% 为上限。
因本合同引起的争议，双方应先协商解决；协商不成的，提交甲方所在地有管辖权的人民法院处理。
本合同自双方签字盖章之日起生效。
"""

DEMO_RULE_CSV = """规则项id,是否启用,风险程度,关键词,检查项,审查要求,审查说明,规则模式,适用合同类型,必备词,禁用词
procurement-service-rules-001,启用,高,交付 验收 整改,交付验收,到货、安装或交付不合格时应赋予甲方拒收、整改或解除救济,重点关注交付失败时是否给了甲方充分救济,contextual,,,
procurement-service-rules-002,启用,高,验收标准 上游,验收标准,验收标准应与上游客户或最终客户标准保持一致,避免上下游验收标准冲突导致风险倒挂,contextual,,,
procurement-service-rules-003,启用,高,违约责任 上限 20%,违约责任,甲方违约责任应设置明确上限,建议将甲方违约责任控制在合同总价一定比例以内,contextual,,,
procurement-service-rules-004,启用,高,争议解决 法院 管辖,争议解决,争议解决应优先选择甲方所在地,不接受乙方所在地法院或不明确连接点,contextual,,,
"""


def main() -> None:
    contract = parse_contract_bytes("demo-service-contract.txt", DEMO_CONTRACT_TEXT.encode("utf-8"), contract_id="procurement-service-demo")
    contract.name = "示例服务合同"
    rule_pack = parse_rule_pack_from_csv_text(
        DEMO_RULE_CSV,
        pack_id="procurement-service-rules",
        name="示例服务审查规则",
        version="2026.04.01",
        description="用于开源版演示的脱敏规则包。",
        source="seed://demo-service-rules.csv",
        scope="builtin",
    )

    write_json(SEED_DIR / "contracts" / f"{contract.id}.json", to_dict(contract))
    write_json(SEED_DIR / "rule_packs" / f"{rule_pack.id}.json", to_dict(rule_pack))

    print("Seed data generated:")
    print(f"- {rule_pack.id}: embedded demo rules")
    print(f"- {contract.id}: embedded demo contract")


if __name__ == "__main__":
    main()
