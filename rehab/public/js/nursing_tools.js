/* Nursing order search, custom workload dimensions and personal report views. */
(() => {
  if (window.RehabNursingTools) return;
  const states = {
    Draft: "草稿",
    "Pending Review": "待临床确认",
    "Awaiting Signature": "待 CA 签章",
    Authorized: "已授权记录",
    Rejected: "已退回",
    Cancelled: "已取消",
  };
  const terms = { "Long Term": "长期", Temporary: "临时" };
  const dimensions = {
    staff: "实际执行人",
    project: "治疗项目",
    department: "科室",
    company: "机构",
    care_setting: "诊疗场景",
  };
  const settings = [
    { value: "", label: "全部场景" },
    { value: "Outpatient", label: "门诊" },
    { value: "Inpatient", label: "住院" },
    { value: "Bedside", label: "床旁" },
  ];
  class RehabNursingTools {
    constructor(owner, taskFilters) {
      this.owner = owner;
      this.C = owner.C;
      this.orderPage = 1;
      this.orderSeq = 0;
      this.statSeq = 0;
      this.selected = new Map();
      this.orderCriteria = null;
      this.views = [];
      this.taskFilters(taskFilters);
    }
    account(label) {
      const C = this.C,
        f = C.field(label.replace("账号", ""), {options:[{value:"",label:"全部人员"}]});
      f.options = (rows) => {
        const prior=f.input.value;f.input.replaceChildren();const empty=C.el("option","","全部人员");empty.value="";f.input.append(empty);
        for (const row of rows) {
          const opt = C.el("option", "", row.full_name&&!row.full_name.includes("@")?row.full_name:C.userName(row.name));
          opt.value = row.name;
          f.input.append(opt);
        }
        f.input.value=rows.some(r=>r.name===prior)?prior:"";
      };
      return f;
    }
    taskFilters(form) {
      const C = this.C;
      this.taskEnd = C.field("护理结束日期（可选）", { type: "date" });
      this.taskPatient = C.linkField("护理患者", "Patient");
      this.taskCompany = C.linkField("护理机构", "Company");
      this.taskDept = C.linkField("护理科室", "Medical Department");
      this.taskProject = C.linkField("护理治疗项目", "Therapy Type");
      this.taskStaff = this.account("护理执行人账号");
      this.taskSetting = C.field("护理诊疗场景", { options: settings });
      this.taskKeyword = C.field("护理关键词", {
        placeholder: "患者姓名、项目或医嘱号",
      });
      form.append(
        this.taskEnd.wrap,
        this.taskPatient.wrap,
        this.taskCompany.wrap,
        this.taskDept.wrap,
        this.taskProject.wrap,
        this.taskStaff.wrap,
        this.taskSetting.wrap,
        this.taskKeyword.wrap,
      );
      const query = [...form.querySelectorAll("button")].find(
        (b) => b.textContent === "查询护理任务",
      );
      if (query) form.append(query);
    }
    taskArgs() {
      return {
        end_date: this.taskEnd.input.value,
        patient: this.taskPatient.get(),
        company: this.taskCompany.get(),
        department: this.taskDept.get(),
        therapy_type: this.taskProject.get(),
        assigned_to: this.taskStaff.input.value,
        care_setting: this.taskSetting.input.value,
        search: this.taskKeyword.input.value,
      };
    }
    build() {
      this.orders();
      this.workload();
      this.ready = this.options();
    }
    async options() {
      const C = this.C;
      try {
        const data = await C.api("rehab.nursing_queries.get_options");
        this.taskStaff.options(data.nurses);
        this.reportStaff.options(data.nurses);
        this.orderStaff.options(data.therapists);
        this.admission.input.disabled = !data.can_filter_admission;
        this.bed.input.disabled = !data.can_filter_admission || !data.can_filter_bed;
        if (!data.can_filter_admission)
          this.queryPermission.replaceChildren(
            C.notice("当前账号未获授权按住院记录或床位筛选。"),
          );
      } catch (error) {
        this.queryPermission.replaceChildren(
          C.notice(C.errorMessage(error), true),
        );
      }
      await this.loadViews();
    }
    orders() {
      const C = this.C,
        p = C.panel(
          "康复医嘱查询",
          "按患者、项目、科室、期限和当前住院床位组合查询。打印预览会保留医嘱的当前状态。",
        ),
        form = C.el("form", "rc-toolbar");
      this.orderKeyword = C.field("医嘱关键词", {
        placeholder: "患者姓名、项目或医嘱号",
      });
      this.orderPatient = C.linkField("医嘱患者", "Patient");
      this.term = C.field("医嘱期限", {
        options: [
          { value: "", label: "全部期限" },
          { value: "Long Term", label: "长期" },
          { value: "Temporary", label: "临时" },
          { value: "Unclassified", label: "未分类" },
        ],
      });
      this.orderState = C.field("医嘱状态", {
        options: [
          { value: "", label: "全部状态" },
          ...Object.entries(states).map(([value, label]) => ({ value, label })),
        ],
      });
      form.append(
        this.orderKeyword.wrap,
        this.orderPatient.wrap,
        this.term.wrap,
        this.orderState.wrap,
        C.button(
          "查询医嘱",
          () => {
            this.orderPage = 1;
            this.loadOrders();
          },
          true,
        ),
      );
      form.addEventListener("submit", (e) => {
        e.preventDefault();
        this.orderPage = 1;
        this.loadOrders();
      });
      const more = C.el("details"),
        summary = C.el("summary", "rc-link", "更多医嘱查询条件"),
        grid = C.el("div", "rc-filter-grid");
      this.orderCompany = C.linkField("医嘱机构", "Company");
      this.orderDept = C.linkField("医嘱科室", "Medical Department");
      this.orderProject = C.linkField("医嘱治疗项目", "Therapy Type");
      this.orderStaff = this.account("医嘱指定治疗师账号");
      this.orderSetting = C.field("医嘱诊疗场景", { options: settings });
      this.orderStart = C.field("医嘱开始日期从", { type: "date" });
      this.orderEnd = C.field("医嘱开始日期至", { type: "date" });
      this.admission = C.field("住院号（精确）");
      this.bed = C.field("床位关键词", { placeholder: "当前床位名称或编码" });
      for (const f of [
        this.orderCompany,
        this.orderDept,
        this.orderProject,
        this.orderStaff,
        this.orderSetting,
        this.orderStart,
        this.orderEnd,
        this.admission,
        this.bed,
      ])
        grid.append(f.wrap);
      more.append(summary, grid);
      this.queryPermission = C.el("div");
      this.orderMessage = C.el("div");
      this.orderResults = C.el("div", "rc-order-results");
      this.orderPager = C.el("div", "rc-pager");
      const actions = C.el("div", "rc-actions");
      actions.append(
        C.button("打印选中的长期医嘱", () => {
          if (!this.selected.size) {
            this.orderMessage.replaceChildren(
              C.notice("请先勾选长期医嘱。", true),
            );
            return;
          }
          if (this.criteria(this.orderArgs()) !== this.orderCriteria) {
            this.clearOrders();
            this.orderMessage.replaceChildren(C.notice("查询条件已变化，请重新查询并选择医嘱。", true));
            return;
          }
          window.rehab_nursing_print.openSheet([...this.selected.keys()]);
        }),
        C.button("清空医嘱选择", () => {
          this.clearOrders();
        }),
      );
      this.selectionCount = C.el("span", "rc-muted", "已选择 0 / 50 条长期医嘱");
      actions.append(this.selectionCount);
      p.body.append(
        form,
        more,
        this.queryPermission,
        actions,
        this.orderMessage,
        this.orderResults,
        this.orderPager,
      );
      this.owner.root.append(p.root);
      this.orderMessage.append(
        C.notice("选择查询条件后读取当前账号可见的医嘱。"),
      );
    }
    orderArgs() {
      return {
        search: this.orderKeyword.input.value,
        patient: this.orderPatient.get(),
        company: this.orderCompany.get(),
        department: this.orderDept.get(),
        therapy_type: this.orderProject.get(),
        assigned_to: this.orderStaff.input.value,
        care_setting: this.orderSetting.input.value,
        status: this.orderState.input.value,
        order_term: this.term.input.value,
        start_date: this.orderStart.input.value,
        end_date: this.orderEnd.input.value,
        inpatient_record: this.admission.input.value,
        bed: this.bed.input.value,
        page: this.orderPage,
      };
    }
    criteria(args) {
      const {page,...filters} = args;
      return JSON.stringify(filters);
    }
    clearOrders() {
      this.selected.clear();
      this.orderResults.querySelectorAll('input[type="checkbox"]').forEach((input) => (input.checked = false));
      this.selectionCount.textContent = "已选择 0 / 50 条长期医嘱";
    }
    async loadOrders() {
      const C = this.C,
        seq = ++this.orderSeq;
      let args = this.orderArgs(), criteria = this.criteria(args);
      if (criteria !== this.orderCriteria) {
        this.clearOrders();
        this.orderPage = 1;
        args.page = 1;
      }
      this.orderResults.replaceChildren();
      this.orderPager.replaceChildren();
      this.orderMessage.replaceChildren(C.notice("正在查询医嘱…"));
      try {
        const data = await C.api(
          "rehab.nursing_queries.get_orders",
          args,
        );
        if (seq !== this.orderSeq) return;
        if (criteria !== this.criteria(this.orderArgs())) {
          this.clearOrders();this.orderCriteria = null;
          this.orderMessage.replaceChildren(C.notice("查询条件已变化，请重新查询并选择医嘱。", true));
          return;
        }
        this.orderCriteria = criteria;
        let invalidated = false;
        for (const r of data.orders) {
          const previous = this.selected.get(r.name);
          const cohort = JSON.stringify([r.patient,r.company,r.inpatient_record || ""]);
          if (previous && (previous !== cohort || r.order_term !== "Long Term" || !['rehab-order-v2','rehab-order-v3','rehab-order-v4'].includes(r.content_schema))) {
            this.selected.delete(r.name);invalidated = true;
          }
        }
        this.selectionCount.textContent = `已选择 ${this.selected.size} / 50 条长期医嘱`;
        this.orderResults.replaceChildren(
          C.table(
            [
              "选择",
              "患者",
              "治疗项目／科室",
              "期限",
              "频次／计划",
              "有效日期",
              "医嘱状态",
              "住院号／床位",
              "操作",
            ],
            data.orders,
            (r) => {
              const check = C.el("input");
              check.type = "checkbox";
              check.setAttribute("aria-label", "选择医嘱 " + r.name);
              check.disabled =
                r.order_term !== "Long Term" ||
                !['rehab-order-v2','rehab-order-v3','rehab-order-v4'].includes(r.content_schema);
              check.checked = this.selected.has(r.name);
              check.addEventListener("change", () => {
                if (check.checked) {
                  const cohort=JSON.stringify([r.patient,r.company,r.inpatient_record || ""]);
                  if (this.selected.size >= 50) {
                    check.checked=false;this.orderMessage.replaceChildren(C.notice("一张医嘱单最多选择 50 条，请分批打印。",true));return;
                  }
                  if ([...this.selected.values()].some(value=>value!==cohort)) {
                    check.checked=false;this.orderMessage.replaceChildren(C.notice("同一张长期医嘱单须属于同一患者、机构和同一次住院。",true));return;
                  }
                  this.selected.set(r.name,cohort);
                } else this.selected.delete(r.name);
                this.selectionCount.textContent = `已选择 ${this.selected.size} / 50 条长期医嘱`;
              });
              const actions = C.el("div", "rc-actions");
              actions.append(
                C.button("查看医嘱", () => C.open("Rehab Order", r.name)),
              );
              if (!check.disabled)
                actions.append(
                  C.button("打印该长期医嘱", () =>
                    window.rehab_nursing_print.openSheet([r.name]),
                  ),
                );
              const context = r.admission_context;
              return [
                check,
                `${r.patient_name} / ${r.patient}`,
                `${r.therapy_type} / ${r.clinical_department || "—"}`,
                terms[r.order_term] || "未分类",
                `${r.frequency || "—"} / ${r.sessions_planned} 次`,
                `${r.start_date} 至 ${r.end_date || "未指定"}`,
                states[r.status] || r.status,
                context.state === "current"
                  ? `${context.admission} / ${context.bed_name || context.bed}`
                  : context.message,
                actions,
              ];
            },
          ),
        );
        if (!data.orders.length)
          this.orderResults.append(C.notice("当前条件下没有可见医嘱。"));
        const prev = C.button("上一页医嘱", () => {
            this.orderPage--;
            this.loadOrders();
          }),
          next = C.button("下一页医嘱", () => {
            this.orderPage++;
            this.loadOrders();
          });
        prev.disabled = data.page <= 1;
        next.disabled = !data.has_more;
        this.orderPager.replaceChildren(
          C.el("span", "", `共 ${data.total} 条医嘱 · 第 ${data.page} 页`),
          prev,
          next,
        );
        this.orderMessage.replaceChildren(C.notice(invalidated?"部分所选医嘱的患者、机构、住院或期限已变化，已取消这些选择，请重新核对。":data.bed_basis,invalidated));
      } catch (error) {
        if (seq === this.orderSeq) {
          this.clearOrders();this.orderCriteria = null;
          this.orderMessage.replaceChildren(
            C.notice(C.errorMessage(error), true),
          );
          this.orderResults.replaceChildren();
          this.orderPager.replaceChildren();
        }
      }
    }
    workload() {
      const C = this.C,
        p = C.panel(
          "护理工作量",
          "按实际完成日期统计，可选择 1 至 5 个维度并保存个人视图。",
        ),
        filters = C.el("div", "rc-toolbar");
      this.start = C.field("统计开始日期", {
        type: "date",
        value: frappe.datetime.get_today().slice(0, 8) + "01",
      });
      this.end = C.field("统计结束日期", {
        type: "date",
        value: frappe.datetime.get_today(),
      });
      this.period = C.field("统计周期", {
        value: "day",
        options: [
          { value: "day", label: "日" },
          { value: "week", label: "周" },
          { value: "month", label: "月" },
          { value: "year", label: "年" },
        ],
      });
      this.reportCompany = C.linkField("统计机构", "Company");
      this.reportDept = C.linkField("统计科室", "Medical Department");
      this.reportProject = C.linkField("统计治疗项目", "Therapy Type");
      this.reportStaff = this.account("统计执行人账号");
      this.reportSetting = C.field("统计诊疗场景", { options: settings });
      for (const f of [
        this.start,
        this.end,
        this.period,
        this.reportCompany,
        this.reportDept,
        this.reportProject,
        this.reportStaff,
        this.reportSetting,
      ])
        filters.append(f.wrap);
      this.dims = {};
      const choices = C.el("div", "rc-actions");
      for (const [key, label] of Object.entries(dimensions)) {
        const f = C.field("按" + label + "统计", { type: "checkbox" });
        f.wrap.classList.add("rc-report-choice");
        f.input.classList.remove("form-control");
        f.wrap.prepend(f.input);
        f.input.checked = ["staff", "project"].includes(key);
        this.dims[key] = f;
        choices.append(f.wrap);
      }
      const saved = C.el("div", "rc-toolbar");
      this.view = C.field("已保存的统计视图", {
        options: [{ value: "", label: "请选择个人视图" }],
      });
      this.viewName = C.field("统计视图名称");
      this.view.input.addEventListener("change", () => {
        const value = this.views.find((v) => v.title === this.view.input.value);
        if (!value) return;
        this.period.input.value = value.period;
        for (const [key, f] of Object.entries(this.dims))
          f.input.checked = value.dimensions.includes(key);
        this.viewName.input.value = value.title;
      });
      saved.append(
        this.view.wrap,
        this.viewName.wrap,
        C.button("保存当前统计视图", () => this.saveView()),
        C.button("删除选中的统计视图", () => this.deleteView()),
      );
      this.statMessage = C.el("div");
      this.statResults = C.el("div", "rc-workload-results");
      const invalidate = () => {
        this.statSeq++;
        this.statResults.replaceChildren();
        this.statMessage.replaceChildren(C.notice("统计条件已变化，请重新统计。"));
      };
      for (const container of [filters, choices]) {
        container.addEventListener("input", invalidate);
        container.addEventListener("change", invalidate);
      }
      this.view.input.addEventListener("change", invalidate);
      p.body.append(
        filters,
        choices,
        saved,
        this.statMessage,
        C.button("统计护理工作量", () => this.runWorkload()),
        C.button("导出护理统计 CSV", () => this.exportWorkload()),
        this.statResults,
      );
      this.owner.root.append(p.root);
    }
    statArgs() {
      return {
        start_date: this.start.input.value,
        end_date: this.end.input.value,
        period: this.period.input.value,
        dimensions: Object.entries(this.dims)
          .filter(([, f]) => f.input.checked)
          .map(([key]) => key),
        company: this.reportCompany.get(),
        department: this.reportDept.get(),
        therapy_type: this.reportProject.get(),
        staff: this.reportStaff.input.value,
        care_setting: this.reportSetting.input.value,
      };
    }
    async loadViews() {
      try {
        const data = await this.C.api("rehab.nursing_preferences.get_options");
        this.renderViews(data.views);
      } catch (error) {
        this.statMessage.replaceChildren(
          this.C.notice(this.C.errorMessage(error), true),
        );
      }
    }
    renderViews(views) {
      this.views = views;
      this.view.input.replaceChildren();
      for (const item of [
        { title: "", label: "请选择个人视图" },
        ...views.map((v) => ({ title: v.title, label: v.title })),
      ]) {
        const opt = this.C.el("option", "", item.label);
        opt.value = item.title;
        this.view.input.append(opt);
      }
    }
    async saveView() {
      try {
        const data = await this.C.api("rehab.nursing_preferences.save_view", {
          title: this.viewName.input.value,
          period: this.period.input.value,
          dimensions: this.statArgs().dimensions,
        });
        this.renderViews(data.views);
        this.view.input.value = this.viewName.input.value.trim();
        this.statMessage.replaceChildren(
          this.C.notice(
            "已保存当前账号的统计周期与维度。日期和机构筛选保持当前值。",
          ),
        );
      } catch (error) {
        this.statMessage.replaceChildren(
          this.C.notice(this.C.errorMessage(error), true),
        );
      }
    }
    async deleteView() {
      try {
        if (!this.view.input.value) throw new Error("请先选择个人统计视图。");
        const data = await this.C.api("rehab.nursing_preferences.delete_view", {
          title: this.view.input.value,
        });
        this.renderViews(data.views);
        this.statMessage.replaceChildren(this.C.notice("已删除所选个人视图。"));
      } catch (error) {
        this.statMessage.replaceChildren(
          this.C.notice(this.C.errorMessage(error), true),
        );
      }
    }
    async runWorkload() {
      const C = this.C,
        seq = ++this.statSeq;
      this.statResults.replaceChildren();
      this.statMessage.replaceChildren(C.notice("正在统计护理工作量…"));
      try {
        const data = await C.api(
          "rehab.nursing_api.get_workload",
          this.statArgs(),
        );
        if (seq !== this.statSeq) return;
        this.statMessage.replaceChildren(
          C.notice(`${data.basis} 合计 ${data.total_completed} 次。`),
        );
        this.statResults.replaceChildren(
          C.table(
            ["周期", ...data.dimensions.map((k) => dimensions[k]), "完成次数"],
            data.rows,
            (r) => [
              r.period,
              ...data.fields.map((k) =>
                k === "care_setting" ? C.label(r[k]) : k === "completed_by" ? C.userName(r[k]) : r[k],
              ),
              r.completed,
            ],
          ),
        );
      } catch (error) {
        if (seq === this.statSeq)
          this.statMessage.replaceChildren(
            C.notice(C.errorMessage(error), true),
          );
      }
    }
    async exportWorkload() {
      try {
        const response = await fetch(
          "/api/method/"+(this.owner.reportExportMethod||"rehab.nursing_api.export_workload"),
          {
            method: "POST",
            headers: {
              "Content-Type": "application/json",
              "X-Frappe-CSRF-Token": frappe.csrf_token,
            },
            body: JSON.stringify(this.statArgs()),
          },
        );
        if (!response.ok) throw await response.json();
        const blob = await response.blob(),
          url = URL.createObjectURL(blob),
          a = this.C.el("a");
        a.href = url;
        a.download = "康复护理工作量.csv";
        a.click();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
      } catch (error) {
        this.statResults.replaceChildren();
        this.statMessage.replaceChildren(
          this.C.notice(this.C.errorMessage(error), true),
        );
      }
    }
  }
  window.RehabNursingTools = RehabNursingTools;
})();
