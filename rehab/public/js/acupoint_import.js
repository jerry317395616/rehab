frappe.listview_settings["Rehab Acupoint"] = {
  onload(list) {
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
      const wrapper = dialog.fields_dict.upload.$wrapper;
      wrapper.append('<p>CSV 表头：entry_kind,standard_code,entry_name,meridian_code,aliases,pinyin。类型填写 Meridian、Body 或 Ear；所属经络填写同机构经络编码。每次最多 1000 条、512 KB。</p><input type="file" accept=".csv,text/csv">');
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
