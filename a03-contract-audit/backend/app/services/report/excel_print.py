"""电子台账与打印阅读区分离，按显示宽度控制连续文本的行高。"""
import json
import re
import unicodedata
from collections import Counter
from datetime import date, datetime

from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.page import PageMargins

from .decision_brief import excerpt, local_time
from .operations import operational_summary

READING_WIDTHS = (12, 22, 62)
INK, PAPER = "202622", "F7F4EC"


def excel_due(value):
    """仅Excel可安全回读的ISO日期转为日期值，其余原文保持不变。"""
    if isinstance(value, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        try:
            parsed = date.fromisoformat(value)
            if parsed >= date(1900, 1, 1):
                return parsed
        except ValueError:
            pass
    return value


def display_value(value):
    if isinstance(value, (date, datetime)):
        return value.strftime("%Y-%m-%d")
    return str(value if value is not None else "—")


def _units(char):
    if unicodedata.combining(char):
        return 0
    return 4 if char == "\t" else 2 if unicodedata.east_asian_width(char) in {"W", "F"} else 1


def wrapped_lines(text, width):
    """留出字体与Excel列宽换算余量，显式换行也计入预算。"""
    capacity = max(4, width * .85)
    lines, used = 1, 0
    for char in str(text):
        if char == "\n":
            lines, used = lines + 1, 0
        elif char != "\r":
            units = _units(char)
            if used + units > capacity:
                lines, used = lines + 1, 0
            used += units
    return lines


def reading_parts(text, width=62, max_lines=4):
    """按显示行分片，保持所有原字符和换行，可直接拼接还原。"""
    text = display_value(text)
    if not text:
        return [""]
    capacity = max(4, width * .85)
    parts, current, lines, used = [], [], 1, 0
    for char in text:
        next_lines, next_used = lines, used
        if char == "\n":
            next_lines, next_used = lines + 1, 0
        elif char != "\r":
            units = _units(char)
            if used + units > capacity:
                next_lines, next_used = lines + 1, 0
            next_used += units
        if next_lines > max_lines and current:
            parts.append("".join(current))
            current, lines, used = [], 1, 0
            next_lines = 2 if char == "\n" else 1
            next_used = 0 if char in {"\n", "\r"} else _units(char)
        current.append(char)
        lines, used = next_lines, next_used
    if current:
        parts.append("".join(current))
    balanced = []
    for part in parts:
        while balanced and part and part[0] in "。，、；！？：,.!?;:" and wrapped_lines(balanced[-1] + part[0], width) <= max_lines + 1:
            balanced[-1] += part[0]
            part = part[1:]
        if part:
            balanced.append(part)
    return balanced


def write_reading_row(ws, row, start_col, values, *, header=False):
    widths = READING_WIDTHS if len(values) == 3 else (94,)
    heights = []
    for index, value in enumerate(values):
        cell = ws.cell(row, start_col + index, value)
        if isinstance(value, str):
            cell.data_type = "s"
        elif isinstance(value, date):
            cell.number_format = "yyyy-mm-dd"
        cell.font = Font(name="微软雅黑", size=11, color="FFFFFF" if header else INK, bold=header)
        cell.fill = PatternFill("solid", fgColor=INK if header else PAPER if row % 2 == 0 else "FFFFFF")
        cell.alignment = Alignment(vertical="top", wrap_text=True)
        heights.append(wrapped_lines(str(value or ""), widths[index]))
    ws.row_dimensions[row].height = max(28, max(heights) * 17 + 8)


def setup_reading_page(ws):
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.orientation = "portrait"
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.page_margins = PageMargins(left=.3, right=.3, top=.4, bottom=.4, header=.15, footer=.2)
    ws.oddFooter.center.text = f"契鉴 · {ws.title} | &P / &N"
    ws.oddFooter.center.size = 9


def _brief(value, limit=40):
    text = display_value(value)
    return text if len(text) <= limit else text[:limit] + "…（节选）"


def _compact_profile(title, headers, rows):
    """摘要清单仅保留比较和行动所需字段，全文仍在电子台账及详情页。"""
    if title == "合同清单":
        return (["合同", "部门 / 类型", "交易双方", "金额 / 期限", "付款安排（节选）", "状态 / 风险记录"],
                [24, 16, 24, 20, 28, 18],
                [[f"C{r[0]}\n{_brief(r[1], 35)}", f"{r[3]}\n{r[2]}", f"{_brief(r[4], 28)}\n{_brief(r[15], 28)}",
                  f"{r[7]}\n{_brief(r[16], 22)}", _brief(r[6], 55), f"{r[9]}\n高{r[10]} / 中{r[11]} / 低{r[12]}"] for r in rows])
    if title == "审批重点":
        return (["风险 / 等级", "合同 / 事项", "业务影响（节选）", "处理建议（节选）", "责任 / 截止日", "复核 / 整改"],
                [14, 28, 28, 28, 18, 22],
                [[f"{r[0]}\n{r[2]}", f"{_brief(r[1], 24)}\n{r[3]}", _brief(r[4], 45), _brief(r[5], 45),
                  f"{r[8]}\n{display_value(r[9])}", f"{r[6]}\n{r[10]}"] for r in rows])
    if title == "风险台账":
        return (["风险 / 等级", "合同 / 类别", "原文（节选）", "处理建议（节选）", "证据 / 复核", "全文入口"],
                [14, 28, 32, 32, 24, 18],
                [[f"R{r[1]}\n{r[4]}", f"{_brief(r[0], 24)}\n{r[3]}", _brief(r[5], 45), _brief(r[8], 45),
                  f"{r[10]}\n{r[9]}", f"风险详情\nR{r[1]}"] for r in rows])
    if title == "整改跟踪":
        return (["整改 / 风险", "合同 / 问题", "责任人", "状态", "截止日", "措施（节选）"],
                [16, 32, 22, 18, 20, 34],
                [[f"整改{r[0]} / R{r[1]}", f"{_brief(r[2], 28)}\n{r[3]}", r[4], r[5], r[6], _brief(r[7], 55)] for r in rows])
    if title == "风险矩阵" and len(headers) <= 7:
        return (["合同", *headers[2:]], [32, *([18] * (len(headers) - 2))],
                [[f"C{r[0]}\n{_brief(r[1], 35)}", *r[2:]] for r in rows])
    return None


def _add_compact_view(ws, original_headers, profile, note=None):
    headers, widths, rows = profile
    first_col, first_row = len(original_headers) + 2, ws.max_row + 4
    last_col = first_col + len(headers) - 1
    for offset, width in enumerate(widths):
        ws.column_dimensions[get_column_letter(first_col + offset)].width = width
    for row_no, text, size in [
        (first_row, f"{ws.title} · 打印摘要", 15),
        (first_row + 1, note or "摘要有节选。完整字段在本表左上方电子台账；风险全文见风险详情，整改材料与历史见整改验收记录。", 10),
    ]:
        ws.merge_cells(start_row=row_no, start_column=first_col, end_row=row_no, end_column=last_col)
        cell = ws.cell(row_no, first_col, text)
        cell.font = Font(name="微软雅黑", size=size, bold=size == 15, color=INK)
        cell.alignment = Alignment(wrap_text=True, vertical="center")
        ws.row_dimensions[row_no].height = 32
    for offset, values in enumerate([headers, *rows]):
        row_no = first_row + 2 + offset
        bounded = []
        for index, value in enumerate(values):
            text = display_value(value)
            if not offset:
                text = re.sub(r"\s+", " ", text).strip()
            parts = reading_parts(text, widths[index], max_lines=5 if offset else 3)
            bounded.append(parts[0] + ("…（节选）" if len(parts) > 1 else ""))
        values = bounded
        for index, value in enumerate(values):
            cell = ws.cell(row_no, first_col + index, value)
            if isinstance(value, str):
                cell.data_type = "s"
            cell.font = Font(name="微软雅黑", size=11, bold=offset == 0, color="FFFFFF" if offset == 0 else INK)
            cell.fill = PatternFill("solid", fgColor=INK if offset == 0 else PAPER if offset % 2 else "FFFFFF")
            cell.alignment = Alignment(wrap_text=True, vertical="top")
        lines = max(wrapped_lines(str(value or ""), widths[index]) for index, value in enumerate(values))
        ws.row_dimensions[row_no].height = max(28, lines * 17 + 8)
    left, right = get_column_letter(first_col), get_column_letter(last_col)
    ws.print_area = f"{left}{first_row}:{right}{first_row + 2 + len(rows)}"
    ws.print_title_rows = f"{first_row + 2}:{first_row + 2}"
    setup_reading_page(ws)
    ws.page_setup.orientation = "landscape"
    navigation = ws.cell(1, len(original_headers) + 1, "打印摘要 →")
    navigation.hyperlink = f"#'{ws.title}'!{left}{first_row}"
    navigation.font = Font(name="微软雅黑", size=11, color="AD321B", underline="single")
    ws.column_dimensions[navigation.column_letter].width = 19


def add_print_view(ws, headers, rows, *, note=None):
    """在原台账之外设置打印区，不改变原列位置、筛选范围或全文。"""
    if not rows:
        ws.sheet_state = "hidden"
        return
    profile = _compact_profile(ws.title, headers, rows)
    if profile is not None:
        _add_compact_view(ws, headers, profile, note=note)
        return
    first_col, first_row = len(headers) + 2, ws.max_row + 4
    for offset, width in enumerate(READING_WIDTHS):
        ws.column_dimensions[get_column_letter(first_col + offset)].width = width
    letters = [get_column_letter(first_col + offset) for offset in range(3)]
    ws.merge_cells(start_row=first_row, start_column=first_col, end_row=first_row, end_column=first_col + 2)
    title = ws.cell(first_row, first_col, f"{ws.title} · 打印阅读版")
    title.font = Font(name="微软雅黑", size=15, bold=True, color=INK)
    ws.row_dimensions[first_row].height = 32
    write_reading_row(ws, first_row + 1, first_col, ["记录编号", "阅读项", "内容"], header=True)
    row_no = first_row + 2
    for index, values in enumerate(rows, 1):
        if ws.title in {"风险台账", "证据索引"}:
            ref = f"R{values[1] if ws.title == '风险台账' else values[0]}"
        elif ws.title == "审批重点":
            ref = str(values[0])
        elif ws.title.startswith("整改"):
            ref = f"整改{values[0]}"
        elif ws.title in {"合同清单", "风险矩阵"}:
            ref = f"C{values[0]}"
        else:
            ref = f"节点{index}"
        for label, value in zip(headers, values):
            if ws.title == "风险台账" and label in {"原文", "风险原因", "依据", "修改建议"}:
                value = excerpt(value, 90)
                label += "（全文见风险详情）"
            label_parts = reading_parts(re.sub(r"\s+", " ", str(label)).strip(), READING_WIDTHS[1], max_lines=3)
            print_label = label_parts[0] + ("…（节选）" if len(label_parts) > 1 else "")
            for part_index, part in enumerate(reading_parts(value if value is not None else "—")):
                suffix = f"（续{part_index + 1}）" if part_index else ""
                write_reading_row(ws, row_no, first_col, [ref, print_label + suffix, part])
                row_no += 1
    ws.print_area = f"{letters[0]}{first_row}:{letters[2]}{row_no - 1}"
    ws.print_title_rows = f"{first_row + 1}:{first_row + 1}"
    setup_reading_page(ws)
    navigation = ws.cell(1, len(headers) + 1, "打印阅读区 →")
    navigation.hyperlink = f"#'{ws.title}'!{letters[0]}{first_row}"
    navigation.font = Font(name="微软雅黑", size=11, color="AD321B", underline="single")
    ws.column_dimensions[navigation.column_letter].width = 19


def add_analysis(wb, snapshot, sheet):
    operations = snapshot.get("operations")
    if not operations:
        # 兼容未携带运营指标的旧快照；已有快照口径不得在渲染时重算。
        try:
            as_of = date.fromisoformat(local_time(snapshot["generated_at"])[:10])
        except (ValueError, TypeError, KeyError):
            as_of = date.today()
        operations = operational_summary(snapshot, today=as_of)
    rows = [("统计口径", "合同数与风险记录分别统计", f"{len(snapshot['contracts'])}份合同 / {len(snapshot['risks'])}条风险记录")]
    for department in operations["departments"]:
        name = department["department"]
        rows.extend([(name, "合同数 / 风险记录数", f"{department['contract_count']}份 / {department['risk_count']}条"),
                     (name, "高风险合同占比", f"{department['high_risk_contracts']}/{department['contract_count']}（{department['high_risk_rate']:.1%}）")])
    levels = Counter(r.get("level") for r in snapshot["risks"])
    for key, label in [("high", "高风险"), ("medium", "中风险"), ("low", "低风险")]:
        rows.append(("风险等级", label + "记录数", levels[key]))
    reviews = Counter(r.get("review_status") for r in snapshot["risks"])
    for key, label in [("pending", "待复核"), ("to_modify", "待修改"), ("confirmed", "已确认"), ("ignored", "已忽略")]:
        rows.append(("人工复核", label + "风险记录数", reviews[key]))
    for status, count in sorted(Counter(t.get("status") or "待确认" for t in snapshot["rectifications"]).items()):
        rows.append(("整改状态", status + "（项）", count))
    rows.extend([("整改待办", "逾期 / 期限未明确", f"{operations['overdue_count']} / {operations['unknown_due_count']}项"),
                 ("统计边界", "风险接受", "已接受风险不等于整改消除，剩余风险继续保留。"),
                 ("统计边界", "历史与金额", "没有可比历史快照，不生成同比环比；未核验金额不汇总为风险敞口。")])
    ws = sheet(wb, "管理分析", ["维度", "指标", "数量 / 占比与说明"], rows, list(READING_WIDTHS))
    wb.move_sheet(ws, offset=1 - wb.index(ws))


def add_raw_trace(wb, snapshot):
    """原始值保留在电子附件，避免技术JSON进入打印正文。"""
    ws = wb.create_sheet("追溯原值")
    ws.append(["对象", "字段", "原始值（连续分段可拼接）"])
    entries = [("报告", "report_id", snapshot["report_id"]), ("报告", "generated_at", snapshot["generated_at"])]
    entries.extend((f"C{c['id']}", "coverage", c.get("coverage")) for c in snapshot["contracts"])
    for risk in snapshot["risks"]:
        entries.extend((f"R{risk['id']}", key, value) for key, value in risk.items()
                       if key.startswith("support_validation") or key == "support_validator_version")
        entries.append((f"R{risk['id']}", "decision_trace", risk.get("decision_trace")))
    for task in snapshot["rectifications"]:
        entries.append((f"整改{task['id']}", "events", task.get("events") or []))
        for key in ["submitted_at", "reviewed_at", "escalated_at"]:
            entries.append((f"整改{task['id']}", key, task.get(key)))
    for ref, key, value in entries:
        text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, sort_keys=True)
        text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]", "", text)
        parts = [text[i:i + 30000] for i in range(0, len(text), 30000)] or [""]
        for index, part in enumerate(parts, 1):
            ws.append([ref, key + (f"（{index}/{len(parts)}）" if len(parts) > 1 else ""), part])
            ws.cell(ws.max_row, 3).data_type = "s"
    ws.sheet_state = "hidden"
    ws.freeze_panes = "C2"
    ws.auto_filter.ref = ws.dimensions
