/* Authenticated print previews. All clinical text is inserted as plain DOM text. */
(() => {
  if (window.rehab_nursing_print) return;
  const statuses = {
    Draft: "草稿",
    "Pending Review": "待临床确认",
    "Awaiting Signature": "待 CA 签章",
    Authorized: "已授权记录",
    Rejected: "已退回",
    Cancelled: "已取消",
    Scheduled: "已排程",
    Accepted: "已接单",
    Completed: "已完成",
    "Not Completed": "未完成",
  };
  const el = (doc, tag, text) => {
    const node = doc.createElement(tag);
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  };
  function setup(win, title) {
    const doc = win.document;
    doc.title = title;
    const style = el(doc, "style");
    style.textContent =
      "body{font:14px/1.6 sans-serif;color:#17241c;padding:22px}h2{margin:0 0 12px}dl{display:grid;grid-template-columns:140px 1fr;gap:8px}dt{font-weight:bold}dd{margin:0;white-space:pre-wrap;overflow-wrap:anywhere}.warning{border:2px solid #a53527;padding:10px;background:#fff5f2;color:#802719}table{border-collapse:collapse;width:100%;font-size:12px}th,td{border:1px solid #b7c9bd;padding:7px;text-align:left;vertical-align:top;white-space:pre-wrap;overflow-wrap:anywhere}th{background:#f2f6f3}thead{display:table-header-group}tr{break-inside:avoid}svg{width:100%;max-width:620px;height:auto}.actions{display:flex;gap:8px;margin:16px 0}@page{size:A4;margin:15mm}@media print{body{padding:0}.actions{display:none}}";
    doc.head.append(style);
    doc.body.append(el(doc, "h2", title));
    return doc;
  }
  function pairs(doc, values) {
    const list = el(doc, "dl");
    for (const [key, value] of values) {
      list.append(el(doc, "dt", key), el(doc, "dd", value || "—"));
    }
    return list;
  }
  function admissionPairs(context) {
    return [
      ["住院号（系统）", context.admission],
      ["床号／床位", context.bed_name || context.bed],
      ["住院床位核对", context.message],
      ["核对时间", context.occupancy_checked_at],
    ];
  }
  function actions(doc, win) {
    const row = el(doc, "div");
    row.className = "actions";
    const print = el(doc, "button", "打印"),
      close = el(doc, "button", "关闭");
    print.onclick = () => win.print();
    close.onclick = () => win.close();
    row.append(print, close);
    doc.body.append(row);
    win.focus();
  }
  async function preview(method, args, render) {
    const win = window.open("", "_blank");
    if (!win) {
      frappe.msgprint("请允许本站打开打印预览窗口。");
      return;
    }
    try {
      const result = await frappe.call({
        method,
        args,
        type: "POST",
        silent: true,
      });
      if (result.exc || !result.message) throw new Error("无法生成打印预览。");
      await frappe.require("/assets/rehab/js/clinical.js");
      window.rehab_clinical.registerUserNames(result._rehab_user_names);
      await render(win, result.message);
    } catch (error) {
      win.document.body.textContent =
        window.rehab_clinical?.errorMessage(error) ||
        "无法生成预览，请核对权限及医嘱状态。";
    }
  }
  async function openTask(name) {
    return preview(
      "rehab.care_print.get_label",
      { treatment_task: name },
      async (win, data) => {
        const doc = setup(win, "康复治疗任务标签");
        if (!data.readiness.effective) {
          const notice = el(
            doc,
            "p",
            "未生效／待核验：" + data.readiness.reason,
          );
          notice.className = "warning";
          doc.body.append(notice);
        }
        doc.body.append(
          pairs(doc, [
            ["患者", `${data.patient_name} / ${data.patient}`],
            ["治疗项目", data.therapy_type],
            ["医嘱", data.order],
            ["医嘱频次", data.frequency],
            [
              "医嘱有效期",
              `${data.order_start} 至 ${data.order_end || "未指定"}`,
            ],
            ["医嘱状态", statuses[data.order_status]],
            ["任务状态", statuses[data.status]],
            ...admissionPairs(data.admission_context),
            ["治疗时间", `${data.starts_at} 至 ${data.ends_at}`],
            ["注意事项", data.clinical_notes],
          ]),
        );
        const hidden = document.createElement("div"),
          control = frappe.ui.form.make_control({
            parent: hidden,
            render_input: true,
            df: {
              fieldtype: "Barcode",
              fieldname: "task_barcode",
              options: JSON.stringify({
                format: "CODE128",
                height: 65,
                displayValue: true,
              }),
            },
          });
        control.get_barcode_html(data.code);
        const svg = control.barcode_area?.find("svg")[0];
        if (!svg || svg.getAttribute("data-barcode-value") !== data.code)
          throw new Error("条码生成失败。");
        doc.body.append(doc.importNode(svg, true));
        doc.body.append(
          el(
            doc,
            "p",
            `${data.admission_context.basis || ""} 打印时间：${data.generated_at}（${data.timezone}）。扫码后须登录并重新核对当前任务状态。`,
          ),
        );
        actions(doc, win);
      },
    );
  }
  async function openSheet(names) {
    return preview(
      "rehab.care_print.get_long_term_sheet",
      { orders: names },
      async (win, data) => {
        const doc = setup(win, "长期康复医嘱单");
        doc.body.append(
          pairs(doc, [
            ["患者", `${data.patient_name} / ${data.patient}`],
            ["机构", data.company],
            ...admissionPairs(data.admission_context),
            ["打印时间", `${data.generated_at}（${data.timezone}）`],
          ]),
        );
        const table = el(doc, "table"),
          head = el(doc, "thead"),
          banner = el(doc, "tr"),
          warning = el(
            doc,
            "th",
            data.all_effective
              ? "当前授权状态通过；每次执行仍须重新核验。"
              : "预览：包含未生效或待核验医嘱，不能凭此预览放行治疗或计费。",
          );
        warning.colSpan = 8;
        if (!data.all_effective) warning.className = "warning";
        banner.append(warning);
        head.append(banner);
        const titles = el(doc, "tr");
        for (const label of [
          "医嘱编号",
          "项目／科室",
          "频次与计划次数",
          "开始日期",
          "结束日期",
          "开立人／提交时间",
          "临床确认人／时间",
          "状态与核验",
        ])
          titles.append(el(doc, "th", label));
        head.append(titles);
        table.append(head);
        const body = el(doc, "tbody");
        for (const order of data.orders) {
          const row = el(doc, "tr");
          for (const value of [
            order.name,
            `${order.therapy_type}\n${order.clinical_department || ""}`,
            `${order.frequency || "—"}\n计划 ${order.sessions_planned} 次`,
            order.start_date,
            order.end_date || "未指定",
            `${window.rehab_clinical.userName(order.requested_by)}\n${order.submitted_at || "尚未提交"}`,
            `${window.rehab_clinical.userName(order.reviewed_by, "尚未确认")}\n${order.reviewed_at || ""}`,
            `${statuses[order.status] || order.status}\n${order.readiness.reason}`,
          ])
            row.append(el(doc, "td", value));
          body.append(row);
          const notes = el(doc, "tr"),
            cell = el(
              doc,
              "td",
              "医嘱注意事项：" + (order.clinical_notes || "—"),
            );
          cell.colSpan = 8;
          notes.append(cell);
          body.append(notes);
          if(order.prescription){
            const p=order.prescription,extra=el(doc,'tr'),cell=el(doc,'td',`结构化规则：单次 ${p.duration_min}–${p.duration_max} 分钟；${p.period_kind==='Rolling'?'任意滚动':'以开始日期起算固定'} ${p.period_days} 天最多 ${p.period_limit} 次；上次结束后间隔至少 ${p.gap_minutes} 分钟；${p.equipment==='Required'?'必须使用设备':'设备非必需'}。\n临床风险核对：${p.risk.assessed_at}；${({Clear:'未发现已知风险',Precautions:'有注意事项','Do Not Treat':'暂不治疗'})[p.risk.disposition]}。\n${p.risk.checks.map(r=>`${r.label}：${({Clear:'未见风险',Precaution:'需注意',Contraindicated:'存在禁忌',Unknown:'尚未核实'})[r.result]}；${r.finding || '—'}`).join('\n')}\n注意及处置方案：${p.risk.precautions || '—'}`);
            cell.colSpan=8;extra.append(cell);body.append(extra);
          }
        }
        table.append(body);
        doc.body.append(table, el(doc, "p", data.notice));
        actions(doc, win);
      },
    );
  }
  window.rehab_nursing_print = { openTask, openSheet };
})();
