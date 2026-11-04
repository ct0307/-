"""管理速读与专业复核分层的中文Word报告。"""
import io
from docx import Document
from docx.shared import Cm, Pt, RGBColor
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from .decision_brief import decision_brief, contract_facts, excerpt, value_text, validation_text, human_review_text, coverage_text
from .rectification_details import rectification_details, rectification_source
from .operations import operational_summary
from .word_layout import bookmark, internal_link, reading_item
from .source_metadata import source_identity, source_metadata_rows


def export_decision_docx(snapshot, mode="full"):
    """从同一授权快照导出完整证据报告或管理摘要，不改写快照事实。"""
    if mode not in {"full", "summary"}:
        raise ValueError("mode 必须为 full 或 summary")
    from .renderers import clean, location, sources, STATUS, AGENT
    doc = Document()
    section = doc.sections[0]
    section.page_width, section.page_height = Cm(21), Cm(29.7)
    section.top_margin = section.bottom_margin = Cm(1.7)
    section.left_margin = section.right_margin = Cm(1.8)
    section.header_distance = section.footer_distance = Cm(.8)
    for name in ["Normal", "Title", "Subtitle", "Heading 1", "Heading 2", "Heading 3"]:
        style = doc.styles[name]
        style.font.name = "微软雅黑"
        style.element.get_or_add_rPr().rFonts.set(qn("w:eastAsia"), "微软雅黑")
        style.font.color.rgb = RGBColor.from_string("202622")
    normal = doc.styles["Normal"]
    normal.font.size = Pt(10)
    normal.paragraph_format.space_after = Pt(4)
    normal.paragraph_format.line_spacing = 1.1
    for name, size in [("Title", 23), ("Heading 1", 16), ("Heading 2", 12), ("Heading 3", 11)]:
        doc.styles[name].font.size = Pt(size)
        doc.styles[name].paragraph_format.keep_with_next = True
    doc.styles["Heading 1"].font.color.rgb = RGBColor.from_string("AD321B")
    # 清除本机默认模板的标题线和斜体，确保不同Office环境保持一致。
    for name in ["Title", "Subtitle"]:
        style = doc.styles[name]
        style.font.italic = False
        props = style.element.find(qn("w:pPr"))
        if props is not None:
            for border in list(props.findall(qn("w:pBdr"))):
                props.remove(border)
    section.header.paragraphs[0].text = "契鉴  |  合同审查与审批支持"
    section.header.paragraphs[0].runs[0].font.size = Pt(9)
    footer = section.footer.paragraphs[0]
    footer.add_run("固定快照 · 供授权人员复核与决策    ")
    field = OxmlElement("w:fldSimple")
    field.set(qn("w:instr"), "PAGE")
    footer._p.append(field)
    footer.add_run(" / ")
    total = OxmlElement("w:fldSimple")
    total.set(qn("w:instr"), "NUMPAGES")
    footer._p.append(total)

    def paragraph(label, value):
        p = doc.add_paragraph()
        p.add_run(label + "：").bold = True
        p.add_run(clean(value))
        return p

    def heading(text, level, anchor):
        p = doc.add_heading(text, level)
        bookmark(p, anchor)
        return p

    def links(items):
        p = doc.add_paragraph()
        p.paragraph_format.keep_together = True
        for index, (label, anchor) in enumerate(items):
            if index:
                p.add_run("  |  ")
            internal_link(p, label, anchor)
        return p

    def display_excerpt(value, limit=100):
        text = excerpt(value, limit)
        if mode == "summary":
            text = text.replace("完整内容见后续明细", "完整内容见完整报告")
        return text

    def table(headers, rows, widths=None, keep_rows_together=False):
        t = doc.add_table(rows=1, cols=len(headers))
        t.autofit = False
        widths = widths or [17.4/len(headers)]*len(headers)
        for col, width in zip(t.columns, widths):
            col.width = Cm(width)
        repeat = OxmlElement("w:tblHeader")
        t.rows[0]._tr.get_or_add_trPr().append(repeat)
        for index, vals in enumerate([headers, *rows]):
            row = t.rows[0] if index == 0 else t.add_row()
            if keep_rows_together:
                row._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
            for cell, value, width in zip(row.cells, vals, widths):
                cell.width = Cm(width)
                cell.text = clean(value)
                shade = OxmlElement("w:shd")
                shade.set(qn("w:fill"), "202622" if index == 0 else "F7F4EC" if index % 2 else "FFFFFF")
                cell._tc.get_or_add_tcPr().append(shade)
                for p in cell.paragraphs:
                    p.paragraph_format.space_after = Pt(4)
                    p.paragraph_format.space_before = Pt(4)
                    if keep_rows_together:
                        p.paragraph_format.keep_together = True
                        p.paragraph_format.keep_with_next = index < len(rows)
                    for run in p.runs:
                        run.font.size = Pt(9)
                        if index == 0:
                            run.bold = True
                            run.font.color.rgb = RGBColor(255,255,255)
        spacer = doc.add_paragraph()
        spacer.paragraph_format.space_after = Pt(1)
        if keep_rows_together:
            spacer.paragraph_format.keep_with_next = False
        return t

    def unassigned_links():
        paragraph("待分派", f"{brief['unassigned']}条未忽略风险尚无完整责任分派。下列编号可在本报告内查看风险归属与处理记录。" if unassigned else "当前没有待分派的未忽略风险记录；具体执行状态仍需按实际任务核对。")
        for start in range(0, len(unassigned), 6):
            links([(f"{item['ref']} · C{item['risk'].get('contract_id', '未记录')} · {value_text(item['risk'].get('filename'))} · {value_text(item['risk'].get('category'))}",
                    f"risk_{item['risk']['id']}") for item in unassigned[start:start+6]])

    def signoff():
        doc.add_heading("授权人员填写", 2)
        notice = doc.add_paragraph("以下为空白签批栏，不代表已审批。离线填写内容不会自动回写系统，请按企业审批流程留档。")
        notice.paragraph_format.keep_together = True
        notice.paragraph_format.keep_with_next = True
        # 短签批区保持同页；最后一行结束约束，避免连带后续口径章节。
        table(["角色", "意见 / 待满足条件", "签名 / 日期"], [
            ["经办", "", ""], ["法务复核", "", ""], ["财务复核", "", ""], ["授权审批人", "", ""]
        ], [3.0,10.0,4.4], keep_rows_together=True)

    def trace_notes():
        heading("五、范围、口径与追溯", 1, "report_trace")
        for note in snapshot["notes"]:
            doc.add_paragraph(clean(note))
        doc.add_paragraph("‘材料状态’仅提示现有记录中的待补充与核对事项，不代表公司审批制度检查已完成。金额按原文列示，责任人及期限只引用已有关联任务，不自动生成。")
        paragraph("完整校验编号", snapshot["report_id"])

    def save():
        out = io.BytesIO()
        doc.save(out)
        return out.getvalue()

    s = snapshot["summary"]
    brief = decision_brief(snapshot)
    operations = snapshot.get("operations") or operational_summary(snapshot)
    unassigned = [item for item in brief["issues"] if item["risk"].get("review_status") != "ignored"
                  and (not item["tasks"] or any(not task.get("owner") or task.get("owner") == "—" for task in item["tasks"]))]
    doc.add_paragraph("合同审查证据报告", "Title")
    doc.add_paragraph("管理摘要 · 同一授权快照" if mode == "summary" else "审批摘要与专业核对附件", "Subtitle")
    paragraph("生成", brief["generated"] + "（北京时间）  |  报告 " + snapshot["report_id"][:12])
    heading("一、管理速读", 1, "report_overview")
    paragraph("材料状态", brief["status"])
    doc.add_paragraph(brief["note"])
    if len(snapshot["contracts"]) == 1:
        facts = dict(contract_facts(snapshot["contracts"][0]))
        table(["业务信息", "本次合同"], [
            ("合同", display_excerpt(facts["合同名称"], 100)),
            ("交易双方", display_excerpt(facts["甲方"], 55) + " / " + display_excerpt(facts["乙方"], 55)),
            ("金额 / 期限", display_excerpt(facts["金额（原文）"], 55) + " / " + display_excerpt(facts["履行期限"], 55)),
            ("标的 / 付款", display_excerpt(facts["合同标的"], 80) + "\n" + display_excerpt(facts["付款安排"], 100)),
        ], [3.0,14.4])
    else:
        scope_note = "逐份双方、金额、期限与付款安排见完整报告" if mode == "summary" else "逐份双方、金额、期限与付款安排见第二部分"
        paragraph("范围", f"{s['total']}份合同。{scope_note}；未经统一币种和基数确认，不汇总为风险敞口。")
    paragraph("风险与核验", f"{s['risks']}条风险记录（高{s['high']} / 中{s['medium']} / 低{s['low']}）；原文与依据同时核验{s['supported']}条；人工确认风险{brief['human_confirmed']}条。")
    doc.add_heading("优先关注事项", 2)
    for item in brief["focus"][:2]:
        r = item["risk"]
        paragraph(f"{item['ref']} · {item['level']} · {display_excerpt(r['category'],30)}", display_excerpt(r.get("risk_reason"), 75))
        paragraph("需处理", display_excerpt(r.get("suggestion"), 75))
    if not brief["focus"]:
        doc.add_paragraph("暂无未忽略的风险记录；请结合审查状态、覆盖信息和缺失要素判断，不能视为合规确认。")
    doc.add_paragraph(("本摘要省略合同原文、逐项风险证据、来源全文、整改全文和核验原值附件；完整内容请查阅同一报告校验编号的完整报告。" if mode == "summary" else "本节为节选，全部风险及完整建议见第三部分。")
                      + "系统不代替法务复核，也不自动作出签署决定。")

    if mode == "summary":
        heading("阅读目录", 2, "report_contents")
        links([("管理速读", "report_overview"), ("部门与范围", "report_contracts"),
               ("风险概况", "report_risks"), ("整改与签批", "report_actions"), ("口径与追溯", "report_trace")])
        heading("二、部门与合同范围概况", 1, "report_contracts")
        if operations["departments"]:
            table(["部门", "合同数", "高风险合同数", "高风险合同占比"], [
                [department["department"], department["contract_count"], department["high_risk_contracts"], f"{department['high_risk_rate']:.0%}"]
                for department in operations["departments"]
            ], [5.4,3.0,4.2,4.8])
        else:
            doc.add_paragraph("当前范围没有合同，请确认筛选条件与访问权限。")
        doc.add_paragraph("按当前授权范围的合同数统计。合同金额尚未经统一币种和基数核对，不汇总为风险敞口。")
        heading("三、风险与责任概况", 1, "report_risks")
        paragraph("风险口径", f"当前审查风险记录{s['risks']}条：高{s['high']} / 中{s['medium']} / 低{s['low']}；跨Agent重复项未自动归并，不等于主风险数。")
        paragraph("复核与核验", f"待复核或修改{brief['pending']}条，证据尚未核验完整{brief['unverified']}条，人工确认风险{brief['human_confirmed']}条；人工确认不等于审批。")
        # 只为管理重点与待分派项保留简短归属记录，供摘要内跳转。
        compact_issues = {item["risk"]["id"]: item for item in [*brief["focus"][:2], *unassigned]}
        for item in compact_issues.values():
            risk = item["risk"]
            heading(f"{item['ref']} · C{risk.get('contract_id', '未记录')} · {value_text(risk.get('filename'))} · {value_text(risk.get('category'))}", 3, f"risk_{risk['id']}")
            paragraph("处理概况", f"{item['level']} / {item['review']} / 责任：{item['owner']} / 期限：{item['due']} / 整改：{item['action_status']}")
        if not brief["issues"]:
            doc.add_paragraph("当前范围暂无风险记录；请结合材料状态和覆盖信息判断。")
        heading("四、整改概况与人工签批", 1, "report_actions")
        historical_count = sum(task.get("source_scope") == "historical" for task in snapshot["rectifications"])
        paragraph("整改概况", f"已关联{len(snapshot['rectifications'])}项整改，其中历史审查整改{historical_count}项（不计入当前风险发现）；已闭环{operations['closed_rectification_count']}项，已接受风险{operations['accepted_risk_count']}项，逾期未结{operations['overdue_count']}项，期限待确认{operations['unknown_due_count']}项。")
        doc.add_paragraph("风险接受属于授权处置，剩余风险仍保留，不等于风险消除；整改详情及材料见完整报告。")
        unassigned_links()
        signoff()
        trace_notes()
        links([("返回管理速读", "report_overview"), ("返回阅读目录", "report_contents")])
        return save()

    if snapshot["contracts"]:
        doc.add_page_break()
    heading("阅读目录", 2, "report_contents")
    links([("管理速读", "report_overview"), ("合同概况", "report_contracts"),
           ("风险与建议", "report_risks"), ("整改与签批", "report_actions"), ("口径与追溯", "report_trace")])
    heading("二、合同概况与材料完备度", 1, "report_contracts")
    if operations["departments"]:
        table(["部门", "合同数", "高风险合同数", "高风险合同占比"], [
            [d["department"], d["contract_count"], d["high_risk_contracts"], f"{d['high_risk_rate']:.0%}"]
            for d in operations["departments"]
        ], [5.4, 3.0, 4.2, 4.8])
        paragraph("组合口径", f"按当前授权范围的合同数统计；风险记录高{s['high']} / 中{s['medium']} / 低{s['low']}。整改已闭环{operations['closed_rectification_count']}项，已接受风险{operations['accepted_risk_count']}项；风险接受不等于风险消除。")
    if not snapshot["contracts"]:
        doc.add_paragraph("当前范围没有合同，请确认筛选条件与访问权限。")
    for c in snapshot["contracts"]:
        heading(f"C{c['id']} · {clean(c['filename'])}", 2, f"contract_{c['id']}")
        # 长付款条款用段落排版，避免表格跨页截断。
        facts = contract_facts(c)
        table(["要素", "记录（原文口径）"], [(k, v) for k,v in facts if k not in {"付款安排", "合同标的"}], [3.2,14.2])
        for k,v in facts:
            if k in {"合同标的", "付款安排"}:
                reading_item(doc, f"C{c['id']}", k, value_text(v))
        paragraph("处理状态", STATUS.get(c.get("job_status"), "未审查"))
        paragraph("任务与范围", f"任务{c.get('job_id') or '未建立'} / 代次{c.get('audit_generation') or '未记录'}；覆盖信息：{coverage_text(c.get('coverage'))}。")
        paragraph("材料待核对", c.get("review_reason") or "系统未提供额外说明；不代表所有材料已经齐备。")
        analysis = c.get("payment_analysis") or {}
        if analysis.get("events"):
            doc.add_heading("付款节点核对", 3)
            doc.add_paragraph(clean(analysis.get("calculation")))
            for e in analysis["events"]:
                percentage = f"{e['percentage']}%" if e.get("percentage") is not None else "比例待确认"
                reading_item(doc, f"C{c['id']}", "付款节点 · " + value_text(e.get("condition")), f"{percentage} / 基数：{value_text(e.get('base'))}\n{value_text(e.get('quote'))}")

    heading("三、逐项风险与处理要求", 1, "report_risks")
    doc.add_paragraph("以下保留审查输出的完整原文、原因和建议。条数按风险记录统计，跨Agent重复项未自动归并；法律适用及建议比例须由专业人员核验。")
    if not brief["issues"]:
        doc.add_paragraph("当前范围暂无风险记录，请先检查任务状态和覆盖信息。")
    for start in range(0, len(brief["issues"]), 8):
        links([(i["ref"] + " · " + excerpt(i["risk"]["category"], 15), f"risk_{i['risk']['id']}")
               for i in brief["issues"][start:start+8]])
    source_catalog = {}
    for i in brief["issues"]:
        r = i["risk"]
        heading(f"{i['ref']} · {clean(r['category'])} · {i['level']}", 2, f"risk_{r['id']}")
        paragraph("合同 / 发现方", f"{r['filename']} / {AGENT.get(r.get('agent'),r.get('agent') or '未记录')}")
        paragraph("核验 / 人工复核", i["verification"] + " / " + i["review"])
        source_refs = []
        for source in r.get("rag_sources", []):
            if not isinstance(source, dict):
                continue
            key = source_identity(source)
            if key not in source_catalog:
                source_catalog[key] = {"ref": f"S{len(source_catalog)+1:03}", "source": source,
                                       "content": sources({"rag_sources": [source]})}
            ref = source_catalog[key]["ref"]
            if ref not in source_refs:
                source_refs.append(ref)
        identity = f"{i['ref']} · C{r.get('contract_id', '未记录')}"
        for label, value in [("原文定位", location(r)), ("原文", r.get("original_text")),
                             ("业务影响（审查原文）", r.get("risk_reason")), ("处理建议（待专业复核）", r.get("suggestion")),
                             ("依据（适用性待核验）", r.get("basis")), ("检索来源", "、".join(source_refs) + "（完整来源见文末索引）" if source_refs else "尚无可回读的检索来源"),
                             ("依据支持说明", r.get("support_validation_reason")),
                             ("证据核验记录", validation_text(r)), ("人工复核记录", human_review_text(r)),
                             ("责任 / 期限 / 整改", i["owner"] + " / " + i["due"] + " / " + i["action_status"])]:
            if label == "责任 / 期限 / 整改":
                doc.paragraphs[-1].paragraph_format.keep_with_next = True
            reading_item(doc, identity, label, value_text(value))
        if source_refs:
            links([(ref + " 来源全文", f"source_{ref}") for ref in source_refs])

    heading("四、整改与人工签批记录", 1, "report_actions")

    def action_attribution(task):
        current_risk = next((risk for risk in snapshot["risks"] if risk["id"] == task["risk_id"]), {})
        contract_id = task.get("contract_id") or current_risk.get("contract_id")
        contract = next((item for item in snapshot["contracts"] if item["id"] == contract_id), {})
        return (f"C{value_text(contract_id, '未记录')} · "
                + value_text(task.get("contract") or contract.get("filename") or current_risk.get("filename"), "合同名称未记录")
                + " · " + value_text(task.get("risk") or current_risk.get("category"), "风险事项未记录")
                + " · " + rectification_source(task))

    if snapshot["rectifications"]:
        table(["风险 / 任务", "责任人", "截止日", "实际状态"], [
            [f"R{t['risk_id']} / 整改 {t['id']}\n{action_attribution(t)}", value_text(t.get("owner"),"待分派"), value_text(t.get("due"),"待约定"), value_text(t.get("status"))] for t in snapshot["rectifications"]
        ],[5.2,4,4,4.2])
        for task in snapshot["rectifications"]:
            attribution = action_attribution(task)
            heading(f"整改 {task['id']} · R{task['risk_id']} · {attribution} · {value_text(task.get('status'))}", 2, f"action_{task['id']}")
            rows = rectification_details(task)
            for index, (label, content) in enumerate(rows):
                if index == len(rows) - 1:
                    doc.paragraphs[-1].paragraph_format.keep_with_next = True
                reading_item(doc, f"整改 {task['id']} · R{task['risk_id']}", label + " · " + attribution, value_text(content))
    else:
        doc.add_paragraph("尚未建立关联整改任务。请专业人员确认风险后，在系统分派责任人、约定期限并留存复核记录。")
    unassigned_links()
    signoff()
    trace_notes()
    if source_catalog:
        doc.add_heading("附录：检索来源索引", 1)
        doc.add_paragraph("仅完整来源元数据相同的记录合并，通过来源编号回查；正文相同但编号、版本、效力日期或其他元数据不同的记录分别保留。以下为快照已有记录，检索到来源及其可靠性标记不代表其权威性、现行效力、适用性或支持关系已经核验。")
        for entry in source_catalog.values():
            ref, source, content = entry["ref"], entry["source"], entry["content"]
            heading(ref, 2, f"source_{ref}")
            for label, value in source_metadata_rows(source):
                reading_item(doc, ref, label, clean(value))
            reading_item(doc, ref, "来源全文", clean(content))
    technical_rows = []
    for contract in snapshot["contracts"]:
        if contract.get("coverage") is not None:
            technical_rows.append((f"C{contract['id']}", "覆盖原记录", clean(contract["coverage"])))
    for risk in snapshot["risks"]:
        identity = f"R{risk['id']} · C{risk.get('contract_id', '未记录')}"
        fields = [(label, risk.get(key)) for key, label in [
            ("support_validation_mode", "方式"), ("support_validator_version", "版本"),
            ("support_validation_failed_stage", "阶段"), ("support_validation_reason_code", "原因码")]
            if risk.get(key)]
        if fields:
            technical_rows.append((identity, "核验原记录", " / ".join(label + "：" + clean(value) for label, value in fields)))
        review = (risk.get("decision_trace") or {}).get("human_review")
        if isinstance(review, dict) and review:
            technical_rows.append((identity, "人工复核原记录", clean(review)))
    if technical_rows:
        heading("附录：核验追溯原值", 1, "report_technical")
        doc.add_paragraph("以下原始字段用于复核核验版本与记录，不作为业务结论；正文状态与时间已按中文和北京时间展示。")
        for identity, label, content in technical_rows:
            reading_item(doc, identity, label, content)
    links([("返回管理速读", "report_overview"), ("返回阅读目录", "report_contents")])
    return save()
