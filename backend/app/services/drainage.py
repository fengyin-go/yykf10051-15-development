"""排水设施领域服务。

同一设施按「轮次」管理从待清疏到复查结案的完整状态流转，并保留回涌后的
重新办理（续办/新开轮次），便于巡查人员从上一次有效清疏接手。

关键业务约束：
- 清疏签字形成不可覆盖的现场凭据，回涌、续办、结案都只能追加记录，不能改写旧证据；
- 同一设施同一时点的回涌重复登记只保留一条待办、一份可办排水复查转办单；
- 回涌处置结果同步到日常巡查待办；
- 旧轮未结案时只能续办，不能按完成清疏退出；只有复查结案后下一班才能另领新轮；
- 一笔没有清疏签字的复查不能被计成已清疏。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.services.base import BaseModuleService
from app.store import store

# 当班签字资格按班次顺序交接。
SHIFTS = ["早班", "午班", "晚班"]

# 同一设施一轮作业的状态流转；已撤回沿用通用模块约定。
STATUS_DRAFT = "待清疏"
STATUS_REVIEW = "待复查"
STATUS_CLOSED = "复查结案"
STATUS_WITHDRAWN = "已撤回"

SURGE_OPEN = "待处置"
SURGE_DONE = "已处置"
REFERRAL_OPEN = "待办理"
REFERRAL_DONE = "已办理"


def _now_text() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _today_text() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def _pick(values: dict[str, Any], key: str) -> str:
    return str(values.get(key) or "").strip()


class DrainageService(BaseModuleService):
    MODULE = "drainage"
    ENTITY = "排水设施"
    OPERATION_TERM = "设施确认"
    ACTION_HOLD = None
    LIST_FIELDS = ["设施编号", "设施类型", "堵塞程度", "疏通记录", "负责人", "附注"]
    REQUIRED_FIELDS = ["设施编号", "设施类型", "堵塞程度"]
    STATUS_ORDER = [STATUS_DRAFT, STATUS_REVIEW, STATUS_CLOSED, STATUS_WITHDRAWN]
    ACTION_RULES = {
        "提交确认": STATUS_REVIEW,
        "撤回记录": STATUS_WITHDRAWN,
    }
    NEGATIVE_ACTIONS = ["撤回记录"]

    # ------------------------------------------------------------------ 登记
    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        with store.edit(self.MODULE):
            return self._create_entry(values)

    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        missing = [
            field for field in self.REQUIRED_FIELDS
            if not str(values.get(field) or "").strip()
        ]
        if missing:
            return None, missing
        facility = _pick(values, "设施编号")
        rows = store.rows(self.MODULE)
        if any(row.get("设施编号") == facility for row in rows):
            return None, [f"设施 {facility} 已存在轮次记录，回涌后请用续办或新开轮次接续"]
        entry = self._new_round(
            rows,
            {field: values.get(field) for field in self.LIST_FIELDS},
            previous=None,
        )
        rows.append(entry)
        return entry, []

    def _new_round(
        self,
        rows: list[dict[str, Any]],
        fields: dict[str, Any],
        previous: dict[str, Any] | None,
    ) -> dict[str, Any]:
        entry: dict[str, Any] = {
            "id": max((int(row.get("id", 0)) for row in rows), default=0) + 1,
            **fields,
            "status": STATUS_DRAFT,
            "pending": True,
            "abnormal": False,
            "轮次号": (int(previous["轮次号"]) + 1) if previous else 1,
            "上一轮编号": previous["id"] if previous else None,
            # 新一轮入场时的班次资格限制；None 表示不限制（首轮或已由开轮动作校验）。
            "可入场班次": None,
            "清疏凭据": [],
            "回涌记录": [],
            "转办单": [],
            "轮次轨迹": [],
            "复查信息": None,
        }
        entry["轮次轨迹"].append(
            {
                "动作": "新开轮次" if previous else "登记设施",
                "时间": _now_text(),
                "班次": previous.get("可入场班次") if previous else "",
                "说明": (
                    f"承接第 {previous['轮次号']} 轮复查结案"
                    if previous
                    else "设施进入待清疏"
                ),
            }
        )
        return entry

    # ------------------------------------------------------------------ 动作
    def run_action(
        self,
        entry_id: int,
        action: str,
        values: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        values = values or {}
        with store.edit(self.MODULE):
            entry, message, events = self._dispatch(entry_id, action, values)
        # 巡查待办属于 patrol 模块，须在排水事务提交后用 patrol 自己的事务写入。
        if entry is not None:
            self._apply_patrol_events(events)
        return entry, message

    def _dispatch(
        self, entry_id: int, action: str, values: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, str, list[dict[str, Any]]]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档", []
        if action == "撤回记录":
            if entry["status"] == STATUS_WITHDRAWN:
                return None, "轮次已撤回，不能重复撤回", []
            entry["status"] = STATUS_WITHDRAWN
            entry["pending"] = False
            entry["abnormal"] = True
            self._trace(entry, "撤回记录", "", "轮次记录撤回")
            return entry, "排水设施已撤回记录", []

        # 已撤回是终态，其余动作一律不再受理，避免撤回轮次继续被续办或处置。
        if entry["status"] == STATUS_WITHDRAWN:
            return None, "轮次已撤回，不能再执行动作", []

        handler = {
            "提交确认": self._submit_review,
            "清疏签字": self._sign_cleaning,
            "登记回涌": self._register_surge,
            "续办复查": self._renew_round,
            "回涌确认": self._confirm_surge,
            "复查结案": self._close_review,
            "新开轮次": self._open_next_round,
        }.get(action)
        if handler is None:
            return None, f"动作「{action}」不属于排水设施可执行范围", []
        return handler(entry, values)

    # -- 提交确认：没有清疏签字的复查不能被计成已清疏 ----------------------
    def _submit_review(
        self, entry: dict[str, Any], values: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, str, list[dict[str, Any]]]:
        if entry["status"] != STATUS_DRAFT:
            return self._fail(entry, f"当前状态为{entry['status']}，不能重复提交")
        if not entry.get("清疏凭据"):
            return self._fail(entry, "一笔没有清疏签字的复查不能被计成已清疏，请先办理清疏签字")
        entry["status"] = STATUS_REVIEW
        self._trace(entry, "提交确认", "", "清疏凭据齐备，进入待复查")
        return entry, "已提交复查", []

    # -- 清疏签字：旧证据只追加、不改写 -----------------------------------
    def _sign_cleaning(
        self, entry: dict[str, Any], values: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, str, list[dict[str, Any]]]:
        if entry["status"] != STATUS_DRAFT:
            return self._fail(entry, f"当前状态为{entry['status']}，不能补签清疏")
        cleaner = _pick(values, "清疏人")
        shift = _pick(values, "当班班次")
        cleaning_time = _pick(values, "清疏时间")
        if not cleaner:
            return self._fail(entry, "缺少清疏人，无法签字")
        if shift not in SHIFTS:
            return self._fail(entry, "当班班次缺失或不合法，不能签字")
        if not cleaning_time:
            return self._fail(entry, "缺少清疏时间，无法签字")
        allowed = entry.get("可入场班次")
        if allowed and shift != allowed:
            return self._fail(entry, f"该轮次仅{allowed}可入场签字，{shift}无当班资格")
        evidence = {
            "凭据号": self._next_doc_no("QS"),
            "清疏时间": cleaning_time,
            "签字班次": shift,
            "清疏人": cleaner,
            "签字时间": _now_text(),
        }
        # 只追加：回涌与续办都不允许触碰已签字的旧清疏证据。
        entry["清疏凭据"].append(evidence)
        entry["疏通记录"] = (
            f"{cleaning_time} {shift} {cleaner} 清疏（凭据 {evidence['凭据号']}）"
        )
        entry["status"] = STATUS_REVIEW
        self._trace(entry, "清疏签字", shift, f"清疏人 {cleaner} 签字，凭据 {evidence['凭据号']}")
        return entry, f"清疏签字完成（{evidence['凭据号']}），轮次进入待复查", []

    # -- 登记回涌：同点重投合并，只留一条待办、一份可办转办单 --------------
    def _register_surge(
        self, entry: dict[str, Any], values: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, str, list[dict[str, Any]]]:
        if entry["status"] == STATUS_CLOSED:
            return self._fail(
                entry,
                f"该轮次已复查结案，请由{entry.get('可入场班次') or '下一班'}新开轮次后再登记回涌",
            )
        if entry["status"] == STATUS_WITHDRAWN:
            return self._fail(entry, "轮次已撤回，不能登记回涌")
        found_time = _pick(values, "发现时间")
        found_shift = _pick(values, "发现班次")
        if not found_time:
            return self._fail(entry, "缺少回涌发现时间，无法登记")
        if found_shift not in SHIFTS:
            return self._fail(entry, "回涌发现班次缺失或不合法")
        duplicate = next(
            (
                surge
                for surge in entry["回涌记录"]
                if surge.get("发现时间") == found_time
                and surge.get("处置状态") == SURGE_OPEN
            ),
            None,
        )
        if duplicate is not None:
            # 重复提交 12:30 回涌：合并到原待办，不再生成第二份转办单/巡查待办。
            self._trace(
                entry,
                "登记回涌",
                found_shift,
                f"重复回涌已合并至 {duplicate['回涌单号']}，不新增待办",
            )
            return (
                entry,
                f"重复回涌已合并，仅保留一条待办（转办单 {duplicate['关联转办单']}）",
                [],
            )
        surge_no = self._next_doc_no("HY")
        referral_no = self._next_doc_no("ZBD")
        surge = {
            "回涌单号": surge_no,
            "发现时间": found_time,
            "发现班次": found_shift,
            "登记时间": _now_text(),
            "处置状态": SURGE_OPEN,
            "处置时间": None,
            "处置班次": None,
            "关联转办单": referral_no,
            "续办状态": None,
        }
        referral = {
            "转办单号": referral_no,
            "回涌单号": surge_no,
            "设施编号": entry["设施编号"],
            "轮次号": entry["轮次号"],
            "发现时间": found_time,
            "发现班次": found_shift,
            # 转办单的可办资格留给发现回涌的当班。
            "可办班次": found_shift,
            "单据状态": REFERRAL_OPEN,
            "处置时间": None,
            "续办标记": None,
        }
        entry["回涌记录"].append(surge)
        entry["转办单"].append(referral)
        entry["abnormal"] = True
        self._trace(
            entry,
            "登记回涌",
            found_shift,
            f"{found_time} 回涌，转办单 {referral_no} 待{found_shift}办理",
        )
        event = {
            "type": "open",
            "order_no": referral_no,
            "surge_no": surge_no,
            "facility": entry["设施编号"],
            "round": entry["轮次号"],
            "shift": found_shift,
            "time": found_time,
        }
        return entry, f"回涌 {surge_no} 已登记，转办单 {referral_no} 待办理", [event]

    # -- 续办复查：旧轮继续复查，不能按完成清疏退出，午班职责保留 ----------
    def _renew_round(
        self, entry: dict[str, Any], values: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, str, list[dict[str, Any]]]:
        surge = self._open_surge(entry)
        if surge is None:
            return self._fail(entry, "没有待处置回涌，无需续办")
        if entry["status"] == STATUS_CLOSED:
            return self._fail(
                entry,
                f"旧轮已按实地清疏事实结案，应由{entry.get('可入场班次') or '下一班'}另领新轮入场",
            )
        referral = self._referral(entry, surge["关联转办单"])
        if referral is not None and referral.get("续办标记") == "已续办":
            return self._fail(entry, f"转办单 {referral['转办单号']} 已办理续办，请勿重复续办")
        incoming = _pick(values, "接班班次") or surge["发现班次"]
        if incoming not in SHIFTS:
            return self._fail(entry, "接班班次缺失或不合法")
        if incoming != surge["发现班次"]:
            return self._fail(
                entry,
                f"回涌由{surge['发现班次']}发现，须由{surge['发现班次']}接班续办",
            )
        surge["续办状态"] = "已续办"
        if referral is not None:
            # 同一份转办单继续可办，不另开新单。
            referral["续办标记"] = "已续办"
        self._trace(
            entry,
            "续办复查",
            incoming,
            f"交班续办：旧轮继续复查，{incoming}保留回涌处置职责（转办单 {surge['关联转办单']}）",
        )
        return (
            entry,
            f"续办成功：旧轮继续复查且不能按完成清疏退出，{incoming}原职责保留",
            [],
        )

    # -- 回涌确认：按转办单核对当班签字资格，处置结果同步巡查待办 ----------
    def _confirm_surge(
        self, entry: dict[str, Any], values: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, str, list[dict[str, Any]]]:
        surge = self._open_surge(entry)
        if surge is None:
            return self._fail(entry, "没有待处置回涌，无法确认")
        shift = _pick(values, "当班班次")
        if shift not in SHIFTS:
            return self._fail(entry, "当班班次缺失或不合法，不能确认回涌")
        referral = self._referral(entry, surge["关联转办单"])
        qualified = referral["可办班次"] if referral else surge["发现班次"]
        if shift != qualified:
            return self._fail(
                entry,
                f"{shift}无该转办单办理资格，可办班次为{qualified}",
            )
        surge["处置状态"] = SURGE_DONE
        surge["处置时间"] = _now_text()
        surge["处置班次"] = shift
        if referral is not None:
            referral["单据状态"] = REFERRAL_DONE
            referral["处置时间"] = surge["处置时间"]
        if not self._open_surge(entry):
            entry["abnormal"] = False
        self._trace(
            entry,
            "回涌确认",
            shift,
            f"{shift}确认处置 {surge['回涌单号']}，结果同步日常巡查待办",
        )
        event = {
            "type": "close",
            "order_no": surge["关联转办单"],
            "shift": shift,
            "time": surge["处置时间"],
        }
        return entry, f"回涌 {surge['回涌单号']} 已由{shift}确认处置", [event]

    # -- 复查结案：凭据齐全且回涌清零才允许结案 ----------------------------
    def _close_review(
        self, entry: dict[str, Any], values: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, str, list[dict[str, Any]]]:
        if entry["status"] == STATUS_CLOSED:
            return self._fail(entry, "该轮次已复查结案，请勿重复结案")
        if entry["status"] == STATUS_DRAFT:
            return self._fail(entry, "一笔没有清疏签字的复查不能被计成已清疏")
        if not entry.get("清疏凭据"):
            return self._fail(entry, "一笔没有清疏签字的复查不能被计成已清疏")
        open_surge = self._open_surge(entry)
        if open_surge is not None:
            return self._fail(
                entry,
                f"回涌 {open_surge['回涌单号']} 尚未处置，旧轮不能按完成清疏退出",
            )
        shift = _pick(values, "复查班次")
        if shift not in SHIFTS:
            return self._fail(entry, "复查班次缺失或不合法，不能结案")
        last_referral = entry["转办单"][-1] if entry.get("转办单") else None
        if last_referral is not None:
            last_surge = next(
                (
                    surge
                    for surge in entry["回涌记录"]
                    if surge.get("关联转办单") == last_referral["转办单号"]
                ),
                None,
            )
            closing_shift = (
                last_surge["处置班次"] if last_surge is not None else None
            )
            if closing_shift and closing_shift != shift:
                return self._fail(
                    entry,
                    f"本班签字资格不符：最近转办单由{closing_shift}处置，"
                    f"应由{closing_shift}复查结案",
                )
        entry["status"] = STATUS_CLOSED
        entry["pending"] = False
        entry["abnormal"] = False
        entry["复查信息"] = {"复查时间": _now_text(), "复查班次": shift}
        next_shift = SHIFTS[(SHIFTS.index(shift) + 1) % len(SHIFTS)]
        entry["可入场班次"] = next_shift
        self._trace(entry, "复查结案", shift, f"实地清疏事实结案，下一次入场资格：{next_shift}")
        # 兜底：把仍挂在该轮的巡查待办全部同步为已处置。
        events = [
            {"type": "close", "order_no": referral["转办单号"], "shift": shift,
             "time": entry["复查信息"]["复查时间"]}
            for referral in entry.get("转办单", [])
        ]
        return entry, f"复查结案，{next_shift}可从工作台另领新轮入场", events

    # -- 新开轮次：只有结案后的下一班能领 ---------------------------------
    def _open_next_round(
        self, entry: dict[str, Any], values: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, str, list[dict[str, Any]]]:
        if entry["status"] != STATUS_CLOSED:
            return self._fail(entry, "旧轮尚未复查结案，不能另领新轮入场")
        shift = _pick(values, "当班班次")
        if shift not in SHIFTS:
            return self._fail(entry, "当班班次缺失或不合法，不能新开轮次")
        if shift != entry.get("可入场班次"):
            return self._fail(
                entry,
                f"{shift}无下一轮派工权限，可入场班次为{entry.get('可入场班次')}",
            )
        rows = store.rows(self.MODULE)
        latest = max(
            (row for row in rows if row.get("设施编号") == entry["设施编号"]),
            key=lambda row: int(row.get("轮次号", 1)),
        )
        if latest["id"] != entry["id"]:
            return self._fail(entry, "该设施已有更新轮次，请在最新轮次上接续")
        new_entry = self._new_round(
            rows,
            {field: entry.get(field) for field in self.LIST_FIELDS},
            previous=entry,
        )
        rows.append(new_entry)
        return (
            new_entry,
            f"{shift}已另领第 {new_entry['轮次号']} 轮入场，状态为待清疏",
            [],
        )

    # ------------------------------------------------------------------ 辅助
    def _fail(
        self, entry: dict[str, Any], message: str
    ) -> tuple[dict[str, Any] | None, str, list[dict[str, Any]]]:
        return None, message, []

    def _trace(self, entry: dict[str, Any], action: str, shift: str, note: str) -> None:
        entry.setdefault("轮次轨迹", []).append(
            {"动作": action, "时间": _now_text(), "班次": shift, "说明": note}
        )

    def _open_surge(self, entry: dict[str, Any]) -> dict[str, Any] | None:
        return next(
            (
                surge
                for surge in entry.get("回涌记录", [])
                if surge.get("处置状态") == SURGE_OPEN
            ),
            None,
        )

    def _referral(self, entry: dict[str, Any], order_no: str) -> dict[str, Any] | None:
        return next(
            (
                referral
                for referral in entry.get("转办单", [])
                if referral.get("转办单号") == order_no
            ),
            None,
        )

    def _next_doc_no(self, prefix: str) -> str:
        seq = 0
        for row in store.rows(self.MODULE):
            for surge in row.get("回涌记录", []):
                seq = max(seq, self._doc_seq(surge.get("回涌单号", ""), "HY"))
            for referral in row.get("转办单", []):
                seq = max(seq, self._doc_seq(referral.get("转办单号", ""), "ZBD"))
            for evidence in row.get("清疏凭据", []):
                seq = max(seq, self._doc_seq(evidence.get("凭据号", ""), "QS"))
        return f"{prefix}-{seq + 1:04d}"

    @staticmethod
    def _doc_seq(code: str, prefix: str) -> int:
        try:
            return int(code.split("-", 1)[1]) if code.startswith(f"{prefix}-") else 0
        except (IndexError, ValueError):
            return 0

    # ------------------------------------------------------------------ 巡查同步
    def _apply_patrol_events(self, events: list[dict[str, Any]]) -> None:
        for event in events:
            if event["type"] == "open":
                with store.edit("patrol"):
                    patrol_rows = store.rows("patrol")
                    if any(row.get("转办单号") == event["order_no"] for row in patrol_rows):
                        continue
                    pid = max((int(row.get("id", 0)) for row in patrol_rows), default=0) + 1
                    patrol_rows.append(
                        {
                            "id": pid,
                            "巡查编号": f"PATR-DRG-{pid:04d}",
                            "巡查路线": f"排水设施 {event['facility']}（第 {event['round']} 轮）",
                            "巡查日期": _today_text(),
                            "发现异常": (
                                f"设施 {event['facility']} {event['time']} 回涌"
                                f"（{event['shift']}发现），转办单 {event['order_no']}"
                            ),
                            "负责人": event["shift"],
                            "附注": f"来源：排水回涌 {event['surge_no']}",
                            "status": "待确认",
                            "pending": True,
                            "abnormal": True,
                            "来源": "排水回涌",
                            "转办单号": event["order_no"],
                            "处置状态": SURGE_OPEN,
                        }
                    )
            elif event["type"] == "close":
                with store.edit("patrol"):
                    for row in store.rows("patrol"):
                        if (
                            row.get("转办单号") == event["order_no"]
                            and row.get("处置状态") == SURGE_OPEN
                        ):
                            row["处置状态"] = SURGE_DONE
                            row["status"] = "已确认"
                            row["pending"] = False
                            row["abnormal"] = False
                            row["处置时间"] = event["time"]
                            row["处置班次"] = event["shift"]
                            row["附注"] = (
                                f"{row.get('附注', '')}；{event['shift']}确认处置并同步结案"
                            ).strip("；")
