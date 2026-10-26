/* Controlled review actions on the app's own catalog forms. */
(() => {
  if (window.rehab_care_forms) return;
  window.rehab_care_forms = true;
  const reason = (frm, title, method, args) => {
    if (frm.is_dirty()) {
      frappe.msgprint("请先保存当前表单。");
      return;
    }
    const dialog = new frappe.ui.Dialog({
      title,
      fields: [
        {
          fieldname: "note",
          fieldtype: "Small Text",
          label: "审核说明或操作原因",
          reqd: 1,
        },
      ],
      primary_action_label: "确认",
      primary_action: async (values) => {
        dialog.get_primary_btn().prop("disabled", true);
        try {
          const response = await frappe.call({
            method: `rehab.care_catalog.${method}`,
            args: {
              name: frm.doc.name,
              expected_modified: frm.doc.modified,
              ...args,
              ...(method === "withdraw_template"
                ? { reason: values.note }
                : { review_note: values.note }),
            },
          });
          dialog.hide();
          await frm.reload_doc();
          return response;
        } finally {
          dialog.get_primary_btn().prop("disabled", false);
        }
      },
    });
    dialog.show();
  };
  frappe.ui.form.on("Rehab Clinical Template", {
    async refresh(frm) {
      if (frm.is_new()) return;
      const result = await frappe.call({
          method: "rehab.care_catalog.get_template_options",
          args: { name: frm.doc.name },
        }),
        caps = result.message;
      if (caps.can_publish)
        frm.add_custom_button("院内临床审核并发布", () =>
          reason(frm, "院内临床审核并发布", "publish_template", {}),
        );
      if (caps.can_withdraw)
        frm.add_custom_button("停用该版本", () =>
          reason(frm, "停用该版本", "withdraw_template", {}),
        );
      if (caps.can_clone)
        frm.add_custom_button("复制为新版本", async () => {
          if (frm.is_dirty()) {
            frappe.msgprint("请先保存当前表单。");
            return;
          }
          const result = await frappe.call({
            method: "rehab.care_catalog.clone_template",
            args: { name: frm.doc.name },
            freeze: true,
          });
          frappe.set_route(
            "Form",
            "Rehab Clinical Template",
            result.message.name,
          );
        });
    },
  });
  frappe.ui.form.on("Rehab Acupoint", {
    refresh(frm) {
      if (frm.is_new()) return;
      if (
        !["Rehab Physician", "Rehab Clinical Reviewer"].some((role) =>
          frappe.user.has_role(role),
        )
      )
        return;
      frm.add_custom_button(
        frm.doc.enabled ? "停用词条" : "临床核验并启用",
        () =>
          reason(
            frm,
            frm.doc.enabled ? "停用词条" : "核验来源、版本与词条内容",
            "review_dictionary",
            { enabled: frm.doc.enabled ? 0 : 1 },
          ),
      );
    },
  });
  frappe.ui.form.on("Rehab Clinical Record", {
    refresh(frm) {
      if (!frm.is_new())
        frm.add_custom_button(frm.doc.kind === "Nursing" ? "打开护理执行记录" : "打开专项执行记录", () =>
          frappe.set_route(frm.doc.kind === "Nursing" ? "rehab-nursing" : "rehab-care", frm.doc.treatment_task, frm.doc.name),
        );
    },
  });
  frappe.ui.form.on("Rehab Nursing Task", {
    refresh(frm) {
      if (!frm.is_new())
        frm.add_custom_button("打开康复护理工作台", () =>
          frappe.set_route("rehab-nursing", frm.doc.treatment_task),
        );
    },
  });
  for (const doctype of ["Rehab Care Course", "Rehab Course Evaluation"]) {
    frappe.ui.form.on(doctype, {
      refresh(frm) {
        if (frm.is_new()) return;
        frm.add_custom_button("打开疗程工作台", async () => {
          const order = doctype === "Rehab Care Course" ? frm.doc.rehab_order
            : (await frappe.db.get_value("Rehab Care Course", frm.doc.care_course, "rehab_order")).message?.rehab_order;
          if (order) frappe.set_route("rehab-courses", order);
        });
      },
    });
  }
})();
