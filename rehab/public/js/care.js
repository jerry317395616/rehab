/* Versioned treatment records and nursing verification; all writes use controlled APIs. */
(() => {
  if (window.RehabCare) return;
  const S = {
    Assigned: "待核对",
    Verified: "核对一致",
    Mismatch: "核对不符",
    Completed: "已完成",
    "Not Completed": "未完成",
    Cancelled: "已取消",
    Scheduled: "已排程",
    Accepted: "已接单",
    Draft: "草稿",
    Submitted: "已归档",
  };
  const K = { TCM: "中医治疗", Nursing: "康复护理" };
  const E = {
    nursing_assign: "分派护理",
    nursing_verify: "保存核对",
    nursing_cancel: "取消护理",
    nursing_not_completed: "登记未完成",
    nursing_reset: "改期或转派后重核",
    nursing_execute: "护理执行归档",
  };
  const D = {
    staff: "执行人",
    project: "项目",
    department: "科室",
    company: "机构",
    care_setting: "诊疗场景",
  };
  const local = (value) =>
    String(value || "")
      .slice(0, 19)
      .replace(" ", "T");
  class RehabCare {
    constructor(wrapper, nursing = false) {
      this.C = window.rehab_clinical;
      this.nursing = nursing;
      this.seq = 0;
      this.nurseSeq = 0;
      this.detailSeq = 0;
      this.busy = false;
      this.pageNumber = 1;
      this.page = frappe.ui.make_app_page({
        parent: wrapper,
        title: nursing ? "康复护理工作台" : "中医治疗记录",
        single_column: true,
      });
      this.root = this.C.el("div", "rehab-clinical rc-care rc-stack");
      this.page.body.append(this.root);
      this.build();
    }
    build() {
      const C = this.C,
        hero = C.panel(
          this.nursing ? "核对医嘱，记录实际护理" : "按项目填写专项治疗记录",
          this.nursing
            ? "本地核对记录患者身份、项目和频次；实际护理另行填写执行记录。"
            : "表单发布后保留版本；归档时保存实际字段、穴位来源和疗效结论。",
        );
      hero.body.append(
        C.notice(
          "HIS 核对接口、CA 签章尚未接通。实际执行仍须通过医嘱授权校验。",
        ),
      );
      this.root.append(hero.root);
      const toolbar = C.el("form", "rc-toolbar");
      this.task = C.linkField("治疗任务", "Rehab Treatment Task");
      toolbar.append(
        this.task.wrap,
        C.button("读取治疗任务", () => this.context(this.task.get()), true),
        C.button("表单蓝本与配置", () => this.blueprints()),
      );
      toolbar.addEventListener("submit", (e) => {
        e.preventDefault();
        this.context(this.task.get());
      });
      this.root.append(toolbar);
      const scan = C.field("任务条码", {
        placeholder: "扫描 RHB-TASK 条码后按回车",
      });
      scan.input.addEventListener("keydown", async (e) => {
        if (e.key !== "Enter") return;
        e.preventDefault();
        await this.perform(async () => {
          const value = await C.api("rehab.care_print.resolve_task", {
            code: scan.input.value.trim(),
          });
          await this.task.control.set_value(value.treatment_task);
          await this.context(value.treatment_task);
        });
      });
      this.root.append(scan.wrap);
      this.message = C.el("div");
      this.contextRoot = C.el("div", "rc-stack");
      this.recordRoot = C.el("div", "rc-stack");
      this.config = C.el("div", "rc-stack");
      this.root.append(
        this.message,
        this.contextRoot,
        this.recordRoot,
        this.config,
      );
      if (this.nursing) this.nursingBoard();
    }
    async perform(fn) {
      if (this.busy) return;
      this.busy = true;
      this.root.setAttribute("aria-busy", "true");
      try {
        await fn();
        this.message.replaceChildren();
      } catch (error) {
        this.message.replaceChildren(
          this.C.notice(this.C.errorMessage(error), true),
        );
      } finally {
        this.busy = false;
        this.root.removeAttribute("aria-busy");
      }
    }
    async show() {
      const route = frappe.get_route(),
        index = route.indexOf(this.nursing ? "rehab-nursing" : "rehab-care"),
        task = route[index + 1],
        record = route[index + 2];
      if (task) {
        await this.task.control.set_value(task);
        await this.context(task);
        if (record) await this.openRecord(record);
      }
      if (this.nursing) await this.loadNursing();
    }
    async context(name) {
      if (!name) return;
      const C = this.C,
        seq = ++this.seq;
      this.contextRoot.replaceChildren(C.notice("正在读取任务及临床表单…"));
      try {
        const data = await C.api("rehab.care_api.get_task_context", {
          treatment_task: name,
        });
        if (seq !== this.seq) return;
        this.contextData = data;
        this.contextRoot.replaceChildren();
        const t = data.task,
          p = C.panel(
            `${t.patient_name || t.patient} · ${t.therapy_type}`,
            `${t.name} · ${S[t.status] || t.status}`,
          );
        p.body.append(
          C.pairs([
            ["患者", t.patient],
            ["机构", t.company],
            ["治疗师", t.assigned_to],
          ]),
        );
        const buttons = C.el("div", "rc-actions");
        buttons.append(
          C.button("查看排程", () =>
            frappe.set_route("rehab-schedule", t.name),
          ),
          C.button("打印治疗任务标签", () => this.print(t.name)),
        );
        if (
          frappe.user.has_role("Rehab Manager") ||
          frappe.user.has_role("Rehab Physician") ||
          frappe.session.user === "Administrator"
        )
          buttons.append(C.button("分派康复护理", () => this.assign(t.name)));
        for (const form of data.forms) {
          p.body.append(
            C.notice(
              `${K[form.kind]}表单：${form.title} · 第 ${form.revision} 版${form.category_name ? " · " + form.category_name : ""}`,
            ),
          );
          if (
            form.kind === "TCM" &&
            t.assigned_to === frappe.session.user &&
            t.status === "Accepted"
          )
            buttons.append(
              C.button("填写中医治疗记录", () => this.create(t.name)),
            );
        }
        if (!data.forms.length)
          p.body.append(
            C.notice(
              "该项目尚未发布临床表单。管理者可从蓝本创建草稿，完成院内审核后使用。",
            ),
          );
        p.body.append(buttons);
        p.body.append(
          C.table(
            ["记录", "类型", "状态", "记录人", "操作"],
            data.records,
            (r) => [
              r.name,
              K[r.kind],
              S[r.status],
              r.recorded_by,
              C.button("查看记录", () => this.openRecord(r.name)),
            ],
          ),
        );
        p.body.append(
          C.table(
            ["护理任务", "指定护士", "状态", "操作"],
            data.nursing_tasks,
            (r) => [
              r.name,
              r.assigned_to,
              S[r.status],
              C.button("护理详情", () => this.openNursing(r.name)),
            ],
          ),
        );
        this.contextRoot.append(p.root);
      } catch (error) {
        if (seq === this.seq)
          this.contextRoot.replaceChildren(
            C.notice(C.errorMessage(error), true),
          );
      }
    }
    async create(task, nurse) {
      await this.perform(async () => {
        const data = await this.C.api("rehab.care_api.create_record", {
          treatment_task: task,
          nursing_task: nurse || null,
        });
        this.renderRecord(data);
        await this.context(task);
      });
    }
    async openRecord(name) {
      const seq = ++this.detailSeq;
      try {
        const data = await this.C.api("rehab.care_api.get_record", { name });
        if (seq === this.detailSeq) this.renderRecord(data);
      } catch (error) {
        if (seq === this.detailSeq)
          this.recordRoot.replaceChildren(
            this.C.notice(this.C.errorMessage(error), true),
          );
      }
    }
    renderRecord(data) {
      const C = this.C,
        r = data.record,
        editable = data.capabilities.can_edit,
        p = C.panel(
          `${K[r.kind]}记录 · ${S[r.status]}`,
          `${r.name} · ${r.patient_name} · ${r.therapy_type}`,
        ),
        fields = {};
      this.recordData = data;
      this.recordRoot.replaceChildren(p.root);
      p.body.append(
        C.notice(
          `${data.schema.template_title} · 表单 ${r.template} · 记录人 ${r.recorded_by}`,
        ),
      );
      const grid = C.el("div", "rc-filter-grid");
      p.body.append(grid);
      for (const def of data.schema.fields) {
        const value = data.answers[def.key];
        if (def.type === "Acupoints") {
          const selected = [...(value || [])],
            wrap = C.el("div", "rc-field"),
            picked = C.el("div", "rc-actions");
          wrap.append(
            C.el("span", "rc-label", def.label + (def.required ? " *" : "")),
            picked,
          );
          grid.append(wrap);
          const render = () => {
            picked.replaceChildren();
            for (const id of selected) {
              const point = data.points[id] || {};
              const text = `${point.standard_code || id} ${point.entry_name || ""}`;
              picked.append(
                editable
                  ? C.button(text + " ×", () => {
                      selected.splice(selected.indexOf(id), 1);
                      render();
                    })
                  : C.el(
                      "span",
                      "rc-badge",
                      `${text} · ${point.source_version || ""}`,
                    ),
              );
            }
          };
          render();
          if (editable) {
            const search = C.field(def.label + "检索", {
                placeholder: "穴名、编码、别名或拼音",
              }),
              kind = C.field("穴位类型", {
                value: "Body",
                options: [
                  { value: "Body", label: "体穴" },
                  { value: "Ear", label: "耳穴" },
                ],
              }),
              results = C.el("div", "rc-actions");
            let request = 0;
            wrap.append(
              search.wrap,
              kind.wrap,
              C.button("检索穴位", async () => {
                const q = ++request;
                try {
                  const res = await C.api(
                    "rehab.care_catalog.search_dictionary",
                    {
                      company: r.company,
                      search: search.input.value,
                      entry_kind: kind.input.value,
                    },
                  );
                  if (q !== request) return;
                  results.replaceChildren();
                  for (const point of res.entries)
                    results.append(
                      C.button(
                        `${point.standard_code} ${point.entry_name}`,
                        () => {
                          if (!selected.includes(point.name)) {
                            selected.push(point.name);
                            data.points[point.name] = point;
                            render();
                          }
                        },
                      ),
                    );
                  if (!res.entries.length)
                    results.append(C.notice("没有已核验的匹配词条。"));
                  if (res.has_more)
                    results.append(
                      C.notice("匹配较多，请输入更精确的检索词。"),
                    );
                } catch (error) {
                  results.replaceChildren(
                    C.notice(C.errorMessage(error), true),
                  );
                }
              }),
              results,
            );
          }
          fields[def.key] = () => (selected.length ? [...selected] : null);
          continue;
        }
        const choices =
          def.type === "Check"
            ? [
                { value: "", label: "请选择" },
                { value: "1", label: "是" },
                { value: "0", label: "否" },
              ]
            : def.type === "Choice"
              ? [{ value: "", label: "请选择" }, ...def.options]
              : null;
        const f = C.field(
          def.label +
            (def.unit ? `（${def.unit}）` : "") +
            (def.required ? " *" : ""),
          {
            type: def.type === "Number" ? "number" : "textarea",
            value: value ?? "",
            options: choices,
          },
        );
        f.input.disabled = !editable;
        if (def.type === "Number") {
          f.input.step = "any";
          if (def.minimum !== undefined) {
            f.input.min = def.minimum;
            f.input.max = def.maximum;
          }
        }
        grid.append(f.wrap);
        fields[def.key] = () =>
          def.type === "Check"
            ? f.input.value === ""
              ? null
              : Number(f.input.value)
            : f.input.value === ""
              ? null
              : f.input.value;
      }
      const start = C.field("实际开始时间", {
          type: "datetime-local",
          value: local(r.actual_start),
        }),
        end = C.field("实际结束时间", {
          type: "datetime-local",
          value: local(r.actual_end),
        }),
        outcome = C.field("本次疗效与执行结论", {
          type: "textarea",
          value: r.outcome || "",
        }),
        adverse = C.field("是否发生不良事件", {
          value: r.adverse_event || "",
          options: [
            { value: "", label: "请选择" },
            { value: "No", label: "否" },
            { value: "Yes", label: "是" },
          ],
        }),
        notes = C.field("不良事件经过与处置", {
          type: "textarea",
          value: r.adverse_notes || "",
        });
      start.input.step = "1";
      end.input.step = "1";
      for (const f of [start, end, outcome, adverse, notes]) {
        f.input.disabled = !editable;
        p.body.append(f.wrap);
      }
      const status = C.el("div"),
        buttons = C.el("div", "rc-actions");
      p.body.append(status, buttons);
      const write = async (submit) => {
        if (this.busy) return;
        this.busy = true;
        buttons.querySelectorAll("button").forEach((b) => (b.disabled = true));
        status.replaceChildren(C.notice("正在保存…"));
        try {
          const result = await C.api(
            `rehab.care_api.${submit ? "submit_record" : "save_record"}`,
            {
              name: r.name,
              expected_modified: r.modified,
              answers: Object.fromEntries(
                Object.entries(fields).map(([key, get]) => [key, get()]),
              ),
              actual_start: start.input.value || null,
              actual_end: end.input.value || null,
              outcome: outcome.input.value,
              adverse_event: adverse.input.value,
              adverse_notes: notes.input.value,
            },
          );
          this.renderRecord(result);
          await this.context(r.treatment_task);
          if (this.nursing) {
            await this.loadNursing();
            if (r.nursing_task) await this.openNursing(r.nursing_task);
          }
        } catch (error) {
          status.replaceChildren(C.notice(C.errorMessage(error), true));
        } finally {
          this.busy = false;
          buttons
            .querySelectorAll("button")
            .forEach((b) => (b.disabled = false));
        }
      };
      if (editable)
        buttons.append(
          C.button("保存草稿", () => write(false)),
          C.button(
            "提交并归档",
            () =>
              frappe.confirm(
                "提交后实际执行内容将冻结，请确认患者、时间、专项记录与疗效结论。",
                () => write(true),
              ),
            true,
          ),
        );
      if (data.capabilities.can_cancel)
        buttons.append(
          C.button("取消未提交草稿", () =>
            this.reason("取消未提交草稿", async (reason) => {
              const result = await C.api("rehab.care_api.cancel_record", {
                name: r.name,
                expected_modified: r.modified,
                reason,
              });
              this.renderRecord(result);
              await this.context(r.treatment_task);
            }),
          ),
        );
      if (r.status === "Submitted")
        p.body.append(
          C.notice(
            `已归档于 ${r.submitted_at}。CA 签章接口尚未连接；本地归档不代表外部签章已验证。`,
          ),
        );
    }
    reason(title, fn) {
      const dialog = new frappe.ui.Dialog({
        title,
        fields: [
          {
            fieldname: "reason",
            fieldtype: "Small Text",
            label: "原因",
            reqd: 1,
          },
        ],
        primary_action_label: "确认",
        primary_action: async (values) => {
          dialog.get_primary_btn().prop("disabled", true);
          try {
            await fn(values.reason);
            dialog.hide();
          } catch (error) {
            frappe.msgprint({
              message: frappe.utils.escape_html(this.C.errorMessage(error)),
              title: "操作未完成",
            });
          } finally {
            dialog.get_primary_btn().prop("disabled", false);
          }
        },
      });
      dialog.show();
    }
    async assign(task) {
      await this.perform(async () => {
        const C = this.C,
          data = await C.api("rehab.nursing_api.get_options", {
            treatment_task: task,
          });
        const dialog = new frappe.ui.Dialog({
          title: "分派康复护理",
          fields: [
            {
              fieldname: "nurse",
              fieldtype: "Select",
              label: "指定护士",
              reqd: 1,
              options: [
                "",
                ...data.nurses.map((r) => ({
                  value: r.name,
                  label: `${r.full_name} · ${r.name}`,
                })),
              ],
            },
            {
              fieldname: "execution",
              fieldtype: "Check",
              label: "除医嘱核对外，还需要填写实际护理执行记录",
              default: 1,
            },
          ],
          primary_action_label: "分派",
          primary_action: async (values) => {
            dialog.get_primary_btn().prop("disabled", true);
            try {
              await C.api("rehab.nursing_api.assign", {
                treatment_task: task,
                assigned_to: values.nurse,
                requires_execution: values.execution,
                request_id: request,
              });
              dialog.hide();
              await this.context(task);
              if (this.nursing) await this.loadNursing();
            } catch (error) {
              frappe.msgprint({
                message: frappe.utils.escape_html(C.errorMessage(error)),
              });
            } finally {
              dialog.get_primary_btn().prop("disabled", false);
            }
          },
        });
        const request = `nurse_${crypto.randomUUID().replaceAll("-", "")}`;
        dialog.show();
      });
    }
    nursingBoard() {
      const C = this.C,
        p = C.panel("康复护理任务", "仅显示当前账号有权读取的护理任务。"),
        filters = C.el("form", "rc-toolbar");
      this.day = C.field("护理日期", {
        type: "date",
        value: frappe.datetime.get_today(),
      });
      this.nurseState = C.field("护理状态", {
        options: [
          { value: "", label: "全部状态" },
          ...[
            "Assigned",
            "Verified",
            "Mismatch",
            "Completed",
            "Not Completed",
            "Cancelled",
          ].map((value) => ({ value, label: S[value] })),
        ],
      });
      filters.append(
        this.day.wrap,
        this.nurseState.wrap,
        C.button("查询护理任务", () => {
          this.pageNumber = 1;
          this.loadNursing();
        }),
      );
      filters.addEventListener("submit", (e) => {
        e.preventDefault();
        this.pageNumber = 1;
        this.loadNursing();
      });
      this.nurseList = C.el("div");
      this.nursePager = C.el("div", "rc-pager");
      this.nurseDetail = C.el("div", "rc-stack");
      p.body.append(filters, this.nurseList, this.nursePager, this.nurseDetail);
      this.root.append(p.root);
      this.stats();
    }
    async loadNursing() {
      const C = this.C,
        seq = ++this.nurseSeq;
      try {
        const data = await C.api("rehab.nursing_api.get_board", {
          date: this.day.input.value,
          status: this.nurseState.input.value,
          page: this.pageNumber,
        });
        if (seq !== this.nurseSeq) return;
        this.nurseList.replaceChildren(
          C.table(
            ["患者", "项目", "计划时间", "护士", "状态", "操作"],
            data.tasks,
            (r) => [
              r.patient_name,
              r.therapy_type,
              r.due_at,
              r.assigned_to,
              S[r.status],
              C.button("护理核对与执行", () => this.openNursing(r.name)),
            ],
          ),
        );
        if (!data.tasks.length)
          this.nurseList.append(C.notice("当前条件下没有可见护理任务。"));
        const prev = C.button("上一页", () => {
            this.pageNumber--;
            this.loadNursing();
          }),
          next = C.button("下一页", () => {
            this.pageNumber++;
            this.loadNursing();
          });
        prev.disabled = this.pageNumber <= 1;
        next.disabled = !data.has_more;
        this.nursePager.replaceChildren(
          C.el("span", "", `共 ${data.total} 项 · 第 ${data.page} 页`),
          prev,
          next,
        );
      } catch (error) {
        this.nurseList.replaceChildren(C.notice(C.errorMessage(error), true));
      }
    }
    async openNursing(name) {
      const C = this.C,
        target = this.nurseDetail || this.recordRoot;
      try {
        const data = await C.api("rehab.nursing_api.get_task", { name }),
          t = data.task,
          p = C.panel(
            "护理核对与执行",
            `${t.patient_name} · ${t.therapy_type} · ${S[t.status]}`,
          );
        target.replaceChildren(p.root);
        p.body.append(
          C.pairs([
            ["护理任务", t.name],
            ["治疗任务", t.treatment_task],
            ["指定护士", t.assigned_to],
            ["计划时间", t.due_at],
            ["实际完成时间", t.completed_at],
            ["核对说明", t.check_note],
            ["关闭原因", t.close_reason],
          ]),
        );
        p.body.append(
          C.notice("核对依据为当前康复医嘱。HIS 自动核对尚未接通。"),
          C.button("查看医嘱", () => C.open("Rehab Order", t.rehab_order)),
          C.button("读取治疗详情", () => this.context(t.treatment_task)),
        );
        if (data.capabilities.can_verify) {
          const values = ["患者身份", "治疗项目", "医嘱频次"].map((label, i) =>
              C.field(label + "核对", {
                options: [
                  { value: "", label: "请选择" },
                  { value: "1", label: "一致" },
                  { value: "0", label: "不一致" },
                ],
                value: t.checked_at
                  ? String(
                      t[
                        [
                          "identity_checked",
                          "project_checked",
                          "frequency_checked",
                        ][i]
                      ],
                    )
                  : "",
              }),
            ),
            note = C.field("核对说明（不一致时必填）", {
              type: "textarea",
              value: t.check_note || "",
            }),
            feedback = C.el("div");
          values.forEach((f) => p.body.append(f.wrap));
          p.body.append(
            note.wrap,
            C.button(
              "保存核对结果",
              async () => {
                if (values.some((f) => f.input.value === "")) {
                  feedback.replaceChildren(
                    C.notice("请逐项明确核对结果。", true),
                  );
                  return;
                }
                await this.perform(async () => {
                  await C.api("rehab.nursing_api.verify", {
                    name: t.name,
                    expected_modified: t.modified,
                    identity_checked: values[0].input.value,
                    project_checked: values[1].input.value,
                    frequency_checked: values[2].input.value,
                    note: note.input.value,
                  });
                  await this.openNursing(t.name);
                  if (this.nursing) await this.loadNursing();
                });
              },
              true,
            ),
            feedback,
          );
        }
        if (data.capabilities.can_record)
          p.body.append(
            C.button(
              "填写实际护理记录",
              () => this.create(t.treatment_task, t.name),
              true,
            ),
          );
        for (const [cap, action, label] of [
          ["can_not_complete", "not_completed", "登记护理未完成"],
          ["can_cancel", "cancel", "取消护理任务"],
        ])
          if (data.capabilities[cap])
            p.body.append(
              C.button(label, () =>
                this.reason(label, async (reason) => {
                  await C.api("rehab.nursing_api.close_task", {
                    name: t.name,
                    expected_modified: t.modified,
                    action,
                    reason,
                  });
                  await this.openNursing(t.name);
                  if (this.nursing) await this.loadNursing();
                }),
              ),
            );
        p.body.append(
          C.table(
            ["操作", "人员", "时间", "状态变化", "说明"],
            data.events,
            (e) => [
              E[e.action] || e.action,
              e.actor,
              e.event_time,
              `${S[e.from_status] || "创建"} → ${S[e.to_status]}`,
              e.reason,
            ],
          ),
        );
      } catch (error) {
        target.replaceChildren(C.notice(C.errorMessage(error), true));
      }
    }
    stats() {
      const C = this.C,
        p = C.panel(
          "护理工作量",
          "按实际完成日期统计，排除仅核对、草稿及未完成任务。",
        ),
        filters = C.el("div", "rc-toolbar"),
        start = C.field("统计开始日期", {
          type: "date",
          value: frappe.datetime.get_today().slice(0, 8) + "01",
        }),
        end = C.field("统计结束日期", {
          type: "date",
          value: frappe.datetime.get_today(),
        }),
        period = C.field("统计周期", {
          value: "day",
          options: [
            { value: "day", label: "日" },
            { value: "week", label: "周" },
            { value: "month", label: "月" },
            { value: "year", label: "年" },
          ],
        }),
        dims = C.field("统计维度", {
          value: '["staff","project"]',
          options: [
            { value: '["staff","project"]', label: "执行人及项目" },
            { value: '["department","project"]', label: "科室及项目" },
            { value: '["company","care_setting"]', label: "机构及诊疗场景" },
          ],
        }),
        result = C.el("div");
      filters.append(start.wrap, end.wrap, period.wrap, dims.wrap);
      const args = () => ({
        start_date: start.input.value,
        end_date: end.input.value,
        period: period.input.value,
        dimensions: dims.input.value,
      });
      p.body.append(
        filters,
        C.button("统计护理工作量", async () => {
          try {
            const data = await C.api("rehab.nursing_api.get_workload", args());
            result.replaceChildren(
              C.notice(`${data.basis} 合计 ${data.total_completed} 次。`),
              C.table(
                ["周期", ...data.dimensions.map((k) => D[k]), "完成次数"],
                data.rows,
                (r) => [r.period, ...data.fields.map((k) => r[k]), r.completed],
              ),
            );
          } catch (error) {
            result.replaceChildren(C.notice(C.errorMessage(error), true));
          }
        }),
        C.button("导出护理统计 CSV", async () => {
          try {
            const response = await fetch(
              "/api/method/rehab.nursing_api.export_workload",
              {
                method: "POST",
                headers: {
                  "Content-Type": "application/json",
                  "X-Frappe-CSRF-Token": frappe.csrf_token,
                },
                body: JSON.stringify(args()),
              },
            );
            if (!response.ok) {
              const error = await response.json();
              throw error;
            }
            const blob = await response.blob(),
              url = URL.createObjectURL(blob),
              a = C.el("a");
            a.href = url;
            a.download = "康复护理工作量.csv";
            a.click();
            setTimeout(() => URL.revokeObjectURL(url), 1000);
          } catch (error) {
            result.replaceChildren(C.notice(C.errorMessage(error), true));
          }
        }),
        result,
      );
      this.root.append(p.root);
    }
    async blueprints() {
      const C = this.C;
      try {
        const data = await C.api("rehab.care_catalog.get_blueprints"),
          p = C.panel(
            "临床表单蓝本",
            "11 类中医记录及康复护理记录。创建后为可编辑草稿，院内临床审核发布后才可用于执行。",
          );
        this.config.replaceChildren(p.root);
        const company = C.linkField("应用机构", "Company"),
          project = C.linkField("已有治疗项目", "Therapy Type");
        if (data.can_configure) p.body.append(company.wrap, project.wrap);
        for (const b of data.blueprints) {
          const card = C.panel(b.title, `${b.id} · ${b.version}`);
          card.body.append(
            C.el(
              "p",
              "rc-muted",
              b.fields.map((f) => f.field_label).join("、"),
            ),
          );
          if (b.source) {
            const a = C.el("a", "rc-link", "查看分类依据");
            a.href = b.source;
            a.target = "_blank";
            a.rel = "noopener noreferrer";
            card.body.append(a);
          }
          if (data.can_configure)
            card.body.append(
              C.button("创建该项目的表单草稿", () =>
                this.perform(async () => {
                  if (!company.get() || !project.get())
                    throw new Error("请先选择机构和已有治疗项目。");
                  const result = await C.api(
                    "rehab.care_catalog.create_from_blueprint",
                    {
                      company: company.get(),
                      therapy_type: project.get(),
                      blueprint_id: b.id,
                    },
                  );
                  C.open("Rehab Clinical Template", result.name);
                }),
              ),
            );
          p.body.append(card.root);
        }
        p.body.append(
          C.button("维护表单", () =>
            frappe.set_route("List", "Rehab Clinical Template"),
          ),
          C.button("维护穴位及经络字典", () =>
            frappe.set_route("List", "Rehab Acupoint"),
          ),
        );
      } catch (error) {
        this.config.replaceChildren(C.notice(C.errorMessage(error), true));
      }
    }
    async print(task) {
      const win = window.open("", "_blank");
      if (!win) {
        this.message.replaceChildren(
          this.C.notice("浏览器拦截了打印窗口，请允许本站弹出窗口。", true),
        );
        return;
      }
      const C = this.C;
      try {
        const data = await C.api("rehab.care_print.get_label", {
          treatment_task: task,
        });
        const hidden = C.el("div");
        const barcode = frappe.ui.form.make_control({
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
        // Frappe's Barcode control keeps its SVG area detached in the v17
        // layout. Generate through its renderer and use that SVG directly.
        barcode.get_barcode_html(data.code);
        const doc = win.document;
        doc.title = "康复治疗任务标签";
        const style = doc.createElement("style");
        style.textContent =
          "body{font:15px sans-serif;padding:24px}dl{display:grid;grid-template-columns:120px 1fr;gap:10px}dt{font-weight:bold}dd{margin:0}svg{max-width:100%;height:auto}@media print{button{display:none}body{padding:8px}}";
        doc.head.append(style);
        const title = doc.createElement("h2");
        title.textContent = "康复治疗任务标签";
        doc.body.append(title);
        const pairs = doc.createElement("dl");
        for (const [label, value] of [
          ["患者", `${data.patient_name} / ${data.patient}`],
          ["项目", data.therapy_type],
          ["医嘱", data.order],
          ["医嘱频次", data.frequency],
          [
            "医嘱有效期",
            `${data.order_start} 至 ${data.order_end || "未指定"}`,
          ],
          ["治疗时间", `${data.starts_at} 至 ${data.ends_at}`],
          ["状态", S[data.status]],
          ["注意事项", data.clinical_notes],
        ]) {
          const key = doc.createElement("dt"),
            v = doc.createElement("dd");
          key.textContent = label;
          v.textContent = value || "—";
          pairs.append(key, v);
        }
        doc.body.append(pairs);
        const svg = barcode.barcode_area?.find("svg")[0];
        if (!svg || svg.getAttribute("data-barcode-value") !== data.code)
          throw new Error("任务条码未能生成，请重试。");
        doc.body.append(doc.importNode(svg, true));
        const text = doc.createElement("p");
        text.textContent =
          "请核对患者身份、医嘱和执行状态；本标签用于任务检索。";
        doc.body.append(text);
        const button = doc.createElement("button");
        button.textContent = "打印";
        button.onclick = () => win.print();
        doc.body.append(button);
        win.focus();
      } catch (error) {
        win.document.body.textContent = C.errorMessage(error);
      }
    }
  }
  window.RehabCare = RehabCare;
})();
