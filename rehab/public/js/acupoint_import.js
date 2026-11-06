frappe.listview_settings["Rehab Acupoint"] = {
  onload(list) {
    if (frappe.user.has_role("Rehab Physician") || frappe.user.has_role("Rehab Clinical Reviewer") || frappe.session.user === "Administrator") {
      list.page.add_inner_button("批量核验所选词条", async () => {
        const names=list.get_checked_items(true);
        if (!names.length || names.length>100) { frappe.msgprint("请先在列表选择 1 至 100 条待核验词条。"); return; }
        await frappe.require('/assets/rehab/js/acupoint_review_ui.js?v=0.74.1');
        await window.RehabAcupointReview.open(names,()=>{list.clear_checked_items();list.refresh();});
      });
    }
    if (!frappe.user.has_role("Rehab Manager") && frappe.session.user !== "Administrator") return;
    list.page.add_inner_button("批量导入字典", () => {
      let content = null;
      let preview = null;
      let selection = 0;
      const dialog = new frappe.ui.Dialog({
        title: "批量导入穴位字典草稿",
        fields: [
          { fieldname: "company", fieldtype: "Link", options: "Company", label: "机构", reqd: 1 },
          { fieldname: "source_reference", fieldtype: "Small Text", label: "来源与使用授权依据", reqd: 1 },
          { fieldname: "source_version", fieldtype: "Data", label: "来源版本", reqd: 1 },
          { fieldname: "reference", fieldtype: "Button", label: "载入 361 经穴参考草稿", click: () => loadReference("rehab.acupoint_import.reference", "已载入 14 经络和 361 经穴教学参考；不含耳穴。须核对国标差异，导入后仍需临床逐条审核。请选择机构并预检。") },
          { fieldname: "ear_reference", fieldtype: "Button", label: "载入 17 条耳穴文献候选", click: () => loadReference("rehab.acupoint_import.ear_reference", "已载入 17 条耳穴文献候选，编码含文献出处，不是国标编码；须核验来源和医院标准，逐条审核后才可启用。请选择机构并预检。") },
          { fieldname: "upload", fieldtype: "HTML" },
          { fieldname: "result", fieldtype: "HTML" },
        ],
        primary_action_label: "预检",
        primary_action: async () => {
          const values = dialog.get_values();
          if (!values || content === null) {
            frappe.msgprint("请选择 UTF-8 编码的 CSV 文件并填写来源。");
            return;
          }
          const args = { company: values.company, source_reference: values.source_reference, source_version: values.source_version, content };
          if (!preview) {
            const result = await frappe.call({ method: "rehab.acupoint_import.preview", args, freeze: true });
            preview = { ...args, expected_digest: result.message.digest };
            const count = result.message.counts;
            dialog.fields_dict.result.$wrapper.text(`预检通过：共 ${result.message.count} 条（经络 ${count.Meridian}，体穴 ${count.Body}，耳穴 ${count.Ear}）。导入后全部为未启用草稿，须由临床审核人员逐条核验。再次点击确认导入。`);
            dialog.set_primary_action("确认导入", dialog.primary_action);
          } else {
            if (JSON.stringify(args) !== JSON.stringify({company: preview.company, source_reference: preview.source_reference, source_version: preview.source_version, content: preview.content})) {
              preview = null;
              dialog.fields_dict.result.$wrapper.text("内容已变化，请重新预检。");
              dialog.set_primary_action("预检", dialog.primary_action);
              return;
            }
            const result = await frappe.call({ method: "rehab.acupoint_import.commit", args: preview, freeze: true });
            dialog.hide();
            frappe.msgprint(`已导入 ${result.message.count} 条待审核词条。`);
            list.refresh();
          }
        },
      });
      async function loadReference(method, message) {
            const current = ++selection;
            content = null; preview = null;
            dialog.set_primary_action("预检", dialog.primary_action);
            dialog.fields_dict.result.$wrapper.text("正在读取内置参考数据…");
            try {
              const response = await frappe.call({method, type: "POST", freeze: true});
              if (current !== selection) return;
              const data = response.message;
              if (!data || typeof data.content !== "string") throw new Error("invalid reference");
              await dialog.set_value("source_reference", data.source_reference);
              if (current !== selection) return;
              await dialog.set_value("source_version", data.source_version);
              if (current !== selection) return;
              content = data.content;
              dialog.fields_dict.result.$wrapper.text(message);
            } catch (_) {
              if (current === selection) dialog.fields_dict.result.$wrapper.text("参考资料读取失败，请稍后重试或选择自有 CSV。 ");
            }
      }
      const wrapper = dialog.fields_dict.upload.$wrapper;
      wrapper.append('<p>CSV 表头：entry_kind,standard_code,entry_name,meridian_code,aliases,pinyin。类型填写 Meridian、Body 或 Ear；所属经络填写同机构经络编码。每次最多 1000 条、512 KB。</p><p>内置候选附来源和 CC BY 4.0 授权，不含定位、主治等临床指导；耳穴存在不同编码体系，须核验所用体系。</p><input type="file" accept=".csv,text/csv">');
      wrapper.find("input").on("change", async function () {
        const current = ++selection;
        preview = null;
        content = null;
        dialog.set_primary_action("预检", dialog.primary_action);
        dialog.fields_dict.result.$wrapper.empty();
        const file = this.files && this.files[0];
        if (!file) return;
        if (file.size > 512 * 1024) { frappe.msgprint("文件不能超过 512 KB。"); return; }
        try {
          const decoded = new TextDecoder("utf-8", { fatal: true }).decode(await file.arrayBuffer());
          if (current === selection) content = decoded;
        } catch (_) { if (current === selection) frappe.msgprint("文件必须使用 UTF-8 编码。"); }
      });
      dialog.show();
    });
  },
};
