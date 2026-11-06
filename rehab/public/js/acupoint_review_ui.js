/* Shared clinical review dialog; all source text is rendered as text. */
(()=>{
 window.RehabAcupointReview={open:async(names,onComplete)=>{
        const response = await frappe.call({method:"rehab.acupoint_review.preview", type:"POST", args:{names}, freeze:true});
        const preview = response.message;
        const dialog = new frappe.ui.Dialog({title:"逐条核对所选穴位词条", fields:[
          {fieldname:"review_rows", fieldtype:"HTML"},
          {fieldname:"review_note", fieldtype:"Small Text", label:"本批实际核验依据", reqd:1}
        ], primary_action_label:"确认启用所选词条", primary_action:async values=>{
          if (!values || checks.some(c=>!c.checked)) { frappe.msgprint("请逐条核对并勾选每一条词条，填写实际核验依据。"); return; }
          const result = await frappe.call({method:"rehab.acupoint_review.approve",type:"POST",args:{names,expected_digest:preview.digest,review_note:values.review_note,confirmed:true},freeze:true});
          dialog.hide();frappe.msgprint(`已核验并启用 ${result.message.count} 条词条。`);onComplete?.();
        }});
        dialog.fields_dict.review_note.$input.attr("aria-label", "本批实际核验依据");
        const root=dialog.fields_dict.review_rows.$wrapper.get(0), intro=document.createElement("p");
        intro.textContent="逐条对照原始资料及医院采用的标准；勾选仅表示本人已实际核对。来源或词条变化会要求重新预览。本批不自动认定国家标准。";root.append(intro);
        const checks=[];for(const row of preview.rows){const section=document.createElement("section"),label=document.createElement("label"),check=document.createElement("input"),caption=document.createElement("strong");section.className="acupoint-review-item";check.type="checkbox";check.setAttribute("aria-label",`确认核对 ${row.standard_code} ${row.entry_name}`);caption.textContent=` 已核对 ${row.standard_code} · ${row.entry_name}`;label.append(check,caption);section.append(label);checks.push(check);
          const details=row.entry_kind==="Meridian"
            ? `循行描述：${row.meridian_course || "未录入"}；所属脏腑：${row.related_zangfu || "未录入"}`
            : `定位：${row.location || "未录入"}；主治功效：${row.clinical_effects || "未录入"}`;
          for(const text of [`机构：${row.company}；类型：${row.entry_kind}`,`经络：${row.meridian_code || "无"} ${row.meridian_name || ""}；别名：${row.aliases || "无"}；拼音：${row.pinyin || "无"}`,details,`来源：${row.source_reference}；版本：${row.source_version}`]){const line=document.createElement("p");line.style.overflowWrap="anywhere";line.textContent=text;section.append(line);}root.append(section);}
        dialog.show();
 }};
})();
