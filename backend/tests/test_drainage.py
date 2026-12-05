# 排水设施清疏—回涌—复查接续 领域测试
from __future__ import annotations

import pytest

from app.services import SERVICES
from app.services.drainage import (
    REFERRAL_DONE,
    REFERRAL_OPEN,
    STATUS_CLOSED,
    STATUS_DRAFT,
    STATUS_REVIEW,
    SURGE_DONE,
    SURGE_OPEN,
    DrainageService,
)
from app.store import store


@pytest.fixture()
def svc() -> DrainageService:
    service: DrainageService = SERVICES["drainage"]  # type: ignore[assignment]
    return service


@pytest.fixture()
def facility(svc: DrainageService) -> str:
    code = f"Z8-{len(store.rows('drainage')):03d}-{id(object()):x}"
    entry, missing = svc.create_entry(
        {
            "设施编号": code,
            "设施类型": "雨水井",
            "堵塞程度": "重度",
            "疏通记录": "",
            "负责人": "巡查员甲",
            "附注": "Z8 现场",
        }
    )
    assert entry is not None and not missing
    return code


def _round(svc: DrainageService, facility: str) -> dict:
    row = next(r for r in svc.list_entries(size=200)[0] if r["设施编号"] == facility)
    return svc.get_entry(row["id"])  # type: ignore[return-value]


def _patrol_todos(facility: str) -> list[dict]:
    return [
        row
        for row in store.rows("patrol")
        if facility in str(row.get("巡查路线", ""))
    ]


def test_z8_scenario_full_handover(svc: DrainageService, facility: str) -> None:
    # 1. Z8 早班清疏签字。
    entry, msg = svc.run_action(
        _round(svc, facility)["id"],
        "清疏签字",
        {"清疏人": "清疏人甲", "当班班次": "早班", "清疏时间": "2026-12-05 08:40"},
    )
    assert entry is not None, msg
    assert entry["status"] == STATUS_REVIEW
    qs = entry["清疏凭据"]
    assert len(qs) == 1 and qs[0]["签字班次"] == "早班"

    # 2. 录入 12:30 午班回涌，清疏事实保留且回涌有待办。
    entry, msg = svc.run_action(
        entry["id"],
        "登记回涌",
        {"发现时间": "2026-12-05 12:30", "发现班次": "午班"},
    )
    assert entry is not None, msg
    assert len(entry["清疏凭据"]) == 1  # 回涌不能覆盖旧清疏证据
    assert entry["回涌记录"][0]["处置状态"] == SURGE_OPEN
    assert len(entry["转办单"]) == 1 and entry["转办单"][0]["单据状态"] == REFERRAL_OPEN

    # 处置结果同步到日常巡查待办。
    todos = _patrol_todos(facility)
    assert len(todos) == 1 and todos[0]["pending"] is True
    assert todos[0]["转办单号"] == entry["转办单"][0]["转办单号"]

    # 3. 连续两次登记相同回涌，巡查只见一份可办理复查（只留一条待办）。
    entry, msg = svc.run_action(
        entry["id"],
        "登记回涌",
        {"发现时间": "2026-12-05 12:30", "发现班次": "午班"},
    )
    assert entry is not None
    assert len(entry["回涌记录"]) == 1
    assert len(entry["转办单"]) == 1
    assert len(_patrol_todos(facility)) == 1

    # 不同时点的另一次回涌仍可登记。
    entry, _ = svc.run_action(
        entry["id"],
        "登记回涌",
        {"发现时间": "2026-12-05 13:10", "发现班次": "午班"},
    )
    assert entry is not None and len(entry["回涌记录"]) == 2
    assert len(_patrol_todos(facility)) == 2


def test_no_cleaning_signature_cannot_count_as_cleaned(
    svc: DrainageService, facility: str
) -> None:
    entry = _round(svc, facility)
    # 一笔没有清疏签字的复查不能被计成已清疏。
    result, msg = svc.run_action(entry["id"], "提交确认", {})
    assert result is None
    assert "清疏签字" in msg
    result, msg = svc.run_action(entry["id"], "复查结案", {"复查班次": "早班"})
    assert result is None
    assert "清疏签字" in msg


def test_renew_keeps_old_round_open_and_noon_responsibility(
    svc: DrainageService, facility: str
) -> None:
    # 早班签字 → 午班回涌（12:35 交班场景，回涌尚未处置）。
    entry, _ = svc.run_action(
        _round(svc, facility)["id"],
        "清疏签字",
        {"清疏人": "清疏人甲", "当班班次": "早班", "清疏时间": "2026-12-05 08:40"},
    )
    entry, _ = svc.run_action(
        entry["id"],
        "登记回涌",
        {"发现时间": "2026-12-05 12:35", "发现班次": "午班"},
    )
    # 对这次交班执行一次续办。
    entry, msg = svc.run_action(entry["id"], "续办复查", {})
    assert entry is not None, msg
    assert entry["status"] == STATUS_REVIEW  # 旧轮继续复查
    assert entry["回涌记录"][0]["续办状态"] == "已续办"
    assert entry["转办单"][0]["续办标记"] == "已续办"

    # 旧轮不能按完成清疏退出（回涌未处置时结案被拒）。
    result, msg = svc.run_action(entry["id"], "复查结案", {"复查班次": "午班"})
    assert result is None
    assert "尚未处置" in msg

    # 非发现班次不能抢办转办单，午班原职责保留。
    result, msg = svc.run_action(
        entry["id"], "回涌确认", {"当班班次": "早班"}
    )
    assert result is None and "可办班次为午班" in msg

    # 重复续办被拒。
    result, _ = svc.run_action(entry["id"], "续办复查", {})
    assert result is None

    # 实际取得资格的午班确认回涌。
    entry, msg = svc.run_action(entry["id"], "回涌确认", {"当班班次": "午班"})
    assert entry is not None, msg
    assert entry["回涌记录"][0]["处置状态"] == SURGE_DONE
    assert entry["转办单"][0]["单据状态"] == REFERRAL_DONE
    # 巡查待办同步处置结果。
    todo = _patrol_todos(facility)[0]
    assert todo["pending"] is False and todo["处置状态"] == SURGE_DONE
    assert todo["处置班次"] == "午班"

    # 旧清疏签字、午班发现时间、本轮派工权限分别保留。
    assert entry["清疏凭据"][0]["签字班次"] == "早班"
    assert entry["回涌记录"][0]["发现时间"] == "2026-12-05 12:35"
    assert entry["转办单"][0]["可办班次"] == "午班"


def test_close_then_next_shift_only_can_open_new_round(
    svc: DrainageService, facility: str
) -> None:
    entry, _ = svc.run_action(
        _round(svc, facility)["id"],
        "清疏签字",
        {"清疏人": "清疏人甲", "当班班次": "早班", "清疏时间": "2026-12-05 08:40"},
    )
    entry, _ = svc.run_action(
        entry["id"],
        "登记回涌",
        {"发现时间": "2026-12-05 12:35", "发现班次": "午班"},
    )
    entry, _ = svc.run_action(entry["id"], "续办复查", {})
    entry, _ = svc.run_action(entry["id"], "回涌确认", {"当班班次": "午班"})

    # 结案班次须与转办单处置班次一致。
    result, msg = svc.run_action(entry["id"], "复查结案", {"复查班次": "早班"})
    assert result is None and "签字资格不符" in msg

    # 午班按实地清疏事实结案。
    entry, msg = svc.run_action(entry["id"], "复查结案", {"复查班次": "午班"})
    assert entry is not None, msg
    assert entry["status"] == STATUS_CLOSED
    assert entry["可入场班次"] == "晚班"

    # 旧轮已结案，不能再续办；午班不能再开新轮，只有晚班可从工作台发起。
    result, _ = svc.run_action(entry["id"], "续办复查", {})
    assert result is None
    result, msg = svc.run_action(entry["id"], "新开轮次", {"当班班次": "午班"})
    assert result is None and "派工权限" in msg

    result, msg = svc.run_action(entry["id"], "新开轮次", {"当班班次": "晚班"})
    assert result is not None, msg
    assert result["设施编号"] == facility
    assert result["轮次号"] == 2 and result["status"] == STATUS_DRAFT
    assert result["上一轮编号"] == entry["id"]
    assert result["清疏凭据"] == []  # 新一轮从上一次有效清疏之后重新办理


def test_surge_on_closed_round_requires_new_round(
    svc: DrainageService, facility: str
) -> None:
    entry, _ = svc.run_action(
        _round(svc, facility)["id"],
        "清疏签字",
        {"清疏人": "清疏人甲", "当班班次": "早班", "清疏时间": "2026-12-05 08:40"},
    )
    entry, _ = svc.run_action(entry["id"], "复查结案", {"复查班次": "早班"})
    assert entry["status"] == STATUS_CLOSED

    # 已结案轮次上直接登记回涌被拒。
    result, msg = svc.run_action(
        entry["id"],
        "登记回涌",
        {"发现时间": "2026-12-06 12:30", "发现班次": "午班"},
    )
    assert result is None and "新开轮次" in msg

    # 下一班（午班）另领新轮后可继续登记回涌并接续办理。
    new_round, msg = svc.run_action(entry["id"], "新开轮次", {"当班班次": "午班"})
    assert new_round is not None, msg
    new_round, msg = svc.run_action(
        new_round["id"],
        "清疏签字",
        {"清疏人": "清疏人乙", "当班班次": "午班", "清疏时间": "2026-12-06 13:00"},
    )
    assert new_round is not None, msg
    # 旧轮证据不受影响。
    old = svc.get_entry(entry["id"])
    assert old is not None and old["清疏凭据"][0]["签字班次"] == "早班"
    assert new_round["清疏凭据"][0]["签字班次"] == "午班"


def test_duplicate_facility_registration_rejected(svc: DrainageService, facility: str) -> None:
    entry, missing = svc.create_entry(
        {
            "设施编号": facility,
            "设施类型": "雨水井",
            "堵塞程度": "轻度",
            "疏通记录": "",
            "负责人": "巡查员乙",
            "附注": "",
        }
    )
    assert entry is None and missing
    assert "已存在轮次记录" in missing[0]


def test_withdrawn_round_is_terminal(svc: DrainageService, facility: str) -> None:
    entry, _ = svc.run_action(
        _round(svc, facility)["id"],
        "清疏签字",
        {"清疏人": "清疏人甲", "当班班次": "早班", "清疏时间": "2026-12-05 08:40"},
    )
    entry, _ = svc.run_action(
        entry["id"],
        "登记回涌",
        {"发现时间": "2026-12-05 12:35", "发现班次": "午班"},
    )
    entry, msg = svc.run_action(entry["id"], "撤回记录", {})
    assert entry is not None and entry["status"] == "已撤回"
    # 撤回后所有业务动作（含续办、回涌确认、结案、再撤回）都不再受理。
    for action, values in [
        ("续办复查", {}),
        ("回涌确认", {"当班班次": "午班"}),
        ("复查结案", {"复查班次": "午班"}),
        ("登记回涌", {"发现时间": "2026-12-05 13:00", "发现班次": "午班"}),
        ("撤回记录", {}),
    ]:
        result, _ = svc.run_action(entry["id"], action, values)
        assert result is None, f"撤回轮次不应受理动作 {action}"
