"""Roster receipts, transaction boundaries and display projections on an isolated site."""

import json
from datetime import timedelta
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

import frappe
from frappe.utils import get_datetime, getdate

from rehab import roster_api as R, roster_console as roster


class RosterPlanGenerationTests(TestCase):
    def setUp(self):
        assert frappe.local.site.startswith("test_") and frappe.conf.mute_emails and frappe.conf.pause_scheduler
        frappe.set_user("Administrator")
        frappe.db.savepoint("test_roster_plan")
        self.addCleanup(frappe.db.rollback, save_point="test_roster_plan")
        # This receipt fixture uses the test actor for two unavailable periods.
        # Its native account has no employment record or clinical credentials.
        self.enterContext(patch.object(roster.S, "can_use_account", return_value=True))
        self.day = getdate() + timedelta(days=6)
        self.title = "Roster-" + uuid4().hex[:12]
        department = frappe.get_doc(dict(doctype="Medical Department", department=self.title)).insert()
        self.plan = roster.save_plan(dict(
            plan_title=self.title, company=frappe.get_all("Company", pluck="name", limit=1)[0],
            department=department.name, starts_on=str(self.day), ends_on=str(self.day),
            people=[dict(therapist="Administrator", evidence="private credential note")],
            slots=[dict(weekday=self.day.weekday(), start=left, end=right, kind="Rest", projects=[])
                   for left, right in (("07:00", "07:30"), ("13:00", "13:30"))],
            reason="测试排班计划",
        ))

    def preview_token(self):
        preview = roster.preview_generation(dict(
            name=self.plan["name"], modified=self.plan["modified"], starts_on=str(self.day),
            ends_on=str(self.day), therapists=["Administrator"], reason="核对后生成",
        ))
        self.assertTrue(preview["can_confirm"], preview["rows"])
        token = preview["token"]
        self.addCleanup(frappe.cache.delete_value, "rehab_roster_preview:" + token)
        return token

    def test_receipt_survives_expired_preview_without_repeating_slots_or_audit(self):
        token = self.preview_token()
        result = roster.confirm_generation({"token": token})
        self.assertEqual(result["created"], 2)
        frappe.cache.delete_value("rehab_roster_preview:" + token)
        history = len(roster.get_history(self.plan["name"]))
        self.assertEqual(roster.confirm_generation({"token": token}), result)
        self.assertEqual(len(roster.get_history(self.plan["name"])), history)
        self.assertEqual(roster.get_generated(self.plan["name"])["total"], 2)

    def test_second_failure_rolls_back_first_row_and_allows_same_token_to_retry(self):
        token = self.preview_token()
        with patch.object(R, "project_slot", side_effect=[None, frappe.ValidationError("row 2 failed")]):
            with self.assertRaisesRegex(frappe.ValidationError, "row 2 failed"):
                roster.confirm_generation({"token": token})
        self.assertEqual(roster.get_generated(self.plan["name"])["total"], 0)
        self.assertEqual(roster.confirm_generation({"token": token})["created"], 2)

    def test_expired_unconfirmed_preview_cannot_write(self):
        token = self.preview_token()
        frappe.cache.delete_value("rehab_roster_preview:" + token)
        with self.assertRaises(frappe.PermissionError):
            roster.confirm_generation({"token": token})
        self.assertEqual(roster.get_generated(self.plan["name"])["total"], 0)

    def test_hidden_links_omit_the_persons_evidence(self):
        with patch.object(roster, "readable_users", return_value={}):
            view = roster.get_plan(self.plan["name"])
        self.assertTrue(view["hidden_links"])
        self.assertFalse(view["can_write"])
        self.assertFalse(view["can_generate"])
        self.assertEqual(view["staff_summary"], [])
        self.assertNotIn("private credential note", json.dumps(view))

    def test_directory_exposes_split_periods_without_person_or_project_details(self):
        with patch.object(roster, "readable_users", return_value={}):
            result = roster.get_plans(keyword=self.title)
        self.assertEqual(result["total"], 1)
        row = result["data"][0]
        self.assertTrue(row["hidden_links"])
        self.assertEqual(row["weekly_slots"], [
            dict(weekday=self.day.weekday(), start="07:00", end="07:30", kind="Rest"),
            dict(weekday=self.day.weekday(), start="13:00", end="13:30", kind="Rest"),
        ])
        self.assertEqual(len(row["weekly_slots"]), row["slots_count"])
        self.assertNotIn("people", row)
        self.assertNotIn("slots", row)
        self.assertNotIn("private credential note", json.dumps(row))

    def test_unreadable_conflict_has_no_external_interval_or_record_id(self):
        other = frappe._dict(name="hidden-row", starts_at="07:01", ends_at="18:58")
        with patch.object(roster.A, "query", return_value=[]):
            with self.assertRaises(frappe.ValidationError) as conflict:
                roster.occupied(R.SLOT, other, "已有班次重叠", "roster_details", "核对已有班次。")
        self.assertEqual(conflict.exception.roster_issue, dict(target="roster_details", instruction="核对已有班次。"))
        self.assertNotIn("hidden-row", str(conflict.exception))


class DepartmentLeadRosterTests(TestCase):
    def setUp(self):
        assert frappe.local.site.startswith("test_") and frappe.conf.mute_emails and frappe.conf.pause_scheduler
        frappe.set_user("Administrator")
        frappe.db.savepoint("test_department_roster")
        self.addCleanup(self.rollback)
        self.enterContext(patch.object(frappe.db, "commit", side_effect=AssertionError("Unexpected commit")))
        self.code = "roster-" + uuid4().hex[:8]
        self.company = frappe.get_all("Company", pluck="name", limit=1)[0]
        self.dept = self.department("local")
        self.other = self.department("other")
        self.project = self.treatment_project(self.code)
        self.lead = self.staff("lead", "康复科负责人", "Other", self.dept)
        self.therapist = self.staff("therapist", "Rehab Therapist", "Therapist", self.dept)
        self.outside = self.staff("outside", "Rehab Therapist", "Therapist", self.other)
        self.day = getdate() + timedelta(days=3)

    def rollback(self):
        frappe.set_user("Administrator")
        frappe.db.rollback(save_point="test_department_roster")
        frappe.clear_cache()

    def department(self, suffix):
        return frappe.get_doc(dict(doctype="Medical Department", department=f"{self.code}-{suffix}")).insert().name

    def treatment_project(self, name):
        return frappe.get_doc(dict(
            doctype="Therapy Type", therapy_type=name, default_duration=30,
            item_code=name, item_name=name,
            item_group=frappe.get_all("Item Group", filters={"is_group": 0}, pluck="name", limit=1)[0],
            is_billable=0, rehab_project_kind="Treatment", rehab_requires_therapist=0,
            rehab_requires_equipment=0,
        )).insert().name

    def staff(self, suffix, role, kind, department):
        from rehab import medical_staff as M

        name = f"{self.code}-{suffix}"
        user = frappe.get_doc(dict(doctype="User", email=f"{name}@example.invalid", first_name=name,
                                   user_type="System User", send_welcome_email=0, roles=[dict(role=role)])).insert()
        M.save(dict(values={"first_name": name, "department": department, "user_id": user.name,
                           M.COMPANY: self.company, M.KIND: kind}))
        return user.name

    def form(self, department, therapist):
        return dict(plan_title=self.code, company=self.company, department=department,
                    starts_on=str(self.day), ends_on=str(self.day),
                    people=[dict(therapist=therapist, evidence="隔离验收")],
                    slots=[dict(weekday=self.day.weekday(), start="08:00", end="08:30",
                                kind="Work", projects=[self.project])],
                    reason="测试排班计划")

    def test_lead_runs_the_roster_without_global_user_access(self):
        from rehab import charge_access as A, roster_detail_console as details

        outside = roster.save_plan(self.form(self.other, self.outside))
        frappe.set_user(self.lead)
        self.assertFalse(A.can("User", "read"))
        choices = roster.search_options(self.company, "person", department=self.dept)
        self.assertEqual([row["value"] for row in choices], [self.therapist])
        with self.assertRaises(frappe.PermissionError):
            roster.search_options(self.company, "person", department=self.other)
        with self.assertRaises(frappe.PermissionError):
            roster.get_plan(outside["name"])
        with self.assertRaises(frappe.ValidationError):
            roster.save_plan(self.form(self.dept, self.outside))
        with self.assertRaises(frappe.PermissionError):
            roster.save_plan(self.form(self.other, self.outside))

        plan = roster.save_plan(self.form(self.dept, self.therapist))
        self.assertEqual([r["name"] for r in roster.get_plans(keyword=self.code)["data"]], [plan["name"]])
        self.assertEqual(roster.get_plan(plan["name"])["people"][0]["therapist"], self.therapist)
        self.assertEqual(A.query(R.PLAN, filters={"name": plan["name"]}, fields=["name"]), [])
        preview = roster.preview_generation(dict(
            name=plan["name"], modified=plan["modified"], starts_on=str(self.day), ends_on=str(self.day),
            therapists=[self.therapist], reason="核对后生成",
        ))
        self.addCleanup(frappe.cache.delete_value, "rehab_roster_preview:" + preview["token"])
        self.assertTrue(preview["can_confirm"], preview["rows"])
        generated = roster.confirm_generation({"token": preview["token"]})
        self.assertEqual((generated["created"], generated["shifts"]), (1, 1))
        slots = details.get_slots(starts_on=str(self.day), ends_on=str(self.day), keyword=choices[0]["label"])
        self.assertEqual(slots["total"], 1)
        slot = slots["data"][0]
        self.assertEqual(details.get_detail(slot["name"])["row"]["person"], choices[0]["label"])
        self.assertEqual([r["value"] for r in details.people(slot["name"])], [self.therapist])
        adjustment = details.preview_change(dict(
            name=slot["name"], modified=slot["modified"], action="adjust",
            starts_at=f"{self.day} 08:30:00", ends_at=f"{self.day} 09:00:00", reason="核对后调整",
        ))
        self.addCleanup(frappe.cache.delete_value, "rehab_roster_change:" + adjustment["token"])
        self.assertTrue(adjustment["can_confirm"], adjustment["issues"])
        self.assertEqual(details.confirm_change({"token": adjustment["token"]})["changed"], [slot["name"]])
        updated = details.get_detail(slot["name"])["row"]
        self.assertEqual(updated["starts_at"], f"{self.day} 08:30:00")
        self.assertFalse(A.can("User", "read"))


    def generate_project_slot(self):
        from rehab import roster_detail_console as details

        form = self.form(self.dept, self.therapist)
        form["slots"][0]["end"] = "10:00"
        plan = roster.save_plan(form)
        preview = roster.preview_generation(dict(
            name=plan["name"], modified=plan["modified"], starts_on=str(self.day), ends_on=str(self.day),
            therapists=[self.therapist], reason="核对后生成",
        ))
        self.addCleanup(frappe.cache.delete_value, "rehab_roster_preview:" + preview["token"])
        roster.confirm_generation({"token": preview["token"]})
        return details.get_slots(starts_on=str(self.day), ends_on=str(self.day))["data"][0]

    def project_change_preview(self, slot, projects, **extra):
        from rehab import roster_detail_console as details

        result = details.preview_change(dict(name=slot["name"], modified=slot["modified"],
                                             action="projects", projects=projects, reason="调整治疗项目", **extra))
        self.addCleanup(frappe.cache.delete_value, "rehab_roster_change:" + result["token"])
        return result

    def test_ongoing_slot_can_append_project_effective_from_confirmation(self):
        from rehab import roster_detail_console as details, therapy_resources

        added = self.treatment_project(self.code + "-append")
        patient = frappe.get_doc(dict(doctype="Patient", first_name=self.code, sex="Male")).insert().name
        frappe.set_user(self.lead)
        slot = self.generate_project_slot()
        preview_at = get_datetime(f"{self.day} 08:09:10")
        confirmed_at = get_datetime(f"{self.day} 08:10:35")
        effective_at = get_datetime(f"{self.day} 08:11:00")
        with patch.object(details, "now_datetime", return_value=preview_at):
            row = details.get_detail(slot["name"])["row"]
            self.assertTrue(row["can_edit_projects"])
            self.assertFalse(row["can_edit"])
            with self.assertRaisesRegex(frappe.ValidationError, "只允许追加"):
                self.project_change_preview(slot, [added], evidence="现场资质已核验")
            preview = self.project_change_preview(slot, [self.project, added], evidence="现场资质已核验")
            self.assertTrue(preview["can_confirm"], preview["issues"])
            self.assertIsNone(preview["project_change"]["effective_from"])
        with patch.object(details, "now_datetime", return_value=confirmed_at):
            details.confirm_change({"token": preview["token"]})
            detail = details.get_detail(slot["name"])
        coverage = {r["value"]: r["starts_at"] for r in detail["project_coverage"]}
        self.assertEqual(coverage, {self.project: f"{self.day} 08:00:00", added: str(effective_at)})
        self.assertEqual(detail["history"][0]["changes"][1]["after"], str(effective_at))
        self.assertEqual(detail["row"]["plan_revision"], slot["plan_revision"])

        order = frappe._dict(patient=patient, company=self.company, clinical_department=self.dept, therapy_type=added)
        with self.assertRaisesRegex(frappe.ValidationError, "完整治疗时段"):
            therapy_resources.assert_staff(self.therapist, order, preview_at, preview_at + timedelta(minutes=30), lock=False)
        therapy_resources.assert_staff(self.therapist, order, effective_at, effective_at + timedelta(minutes=30), lock=False)

    def test_future_slot_rechecks_occupancy_before_retiring_project(self):
        from rehab import roster_detail_console as details

        added = self.treatment_project(self.code + "-replacement")
        frappe.set_user(self.lead)
        slot = self.generate_project_slot()
        draft = self.project_change_preview(slot, [added], evidence="替换项目资质已核验")
        self.assertTrue(draft["can_confirm"], draft["issues"])
        with patch.object(details, "busy", return_value=dict(tasks=["new booking"], appointments=False, sessions=False)) as busy:
            with self.assertRaisesRegex(frappe.ValidationError, "排班或业务条件已变化"):
                details.confirm_change({"token": draft["token"]})
            self.assertEqual(busy.call_args.args[-1], [self.project])
        self.assertEqual(details.get_detail(slot["name"])["row"]["projects"][0]["value"], self.project)
        details.confirm_change({"token": draft["token"]})
        detail = details.get_detail(slot["name"])
        self.assertEqual([(r["value"], r["starts_at"]) for r in detail["project_coverage"]],
                         [(added, slot["starts_at"])])
        self.assertTrue(frappe.db.exists(R.SHIFT, {"roster_slot": slot["name"], "therapy_type": self.project, "enabled": 0}))


    def test_lead_dispatches_only_eligible_members_of_the_order_department(self):
        from rehab import charge_access as A, dispatch_console as dispatch, team_console
        from rehab.job_permissions import LEAD

        if not any(rule.role == LEAD for rule in frappe.get_meta(dispatch.P.ITEM).permissions):
            # Older isolated sites may predate this shipped DocType grant.
            from rehab.system_admin_bootstrap import seed_permissions
            seed_permissions(dict(role={"role_name": LEAD}, permissions={
                dispatch.P.ITEM: [dict(permlevel=0, if_owner=0, read=1, select=1, create=1, write=1)],
            }))

        patient = frappe.get_doc(dict(doctype="Patient", first_name=self.code, sex="Male")).insert()

        def order_in(department):
            doc = frappe.get_doc(dict(
                doctype="Rehab Order", patient=patient.name, company=self.company,
                clinical_department=department, care_setting="Outpatient", therapy_type=self.project,
                start_date=self.day, end_date=self.day, sessions_planned=1, clinical_reviewer="Administrator",
                clinical_notes="隔离验收", frequency="1 次",
            )).insert()
            # Isolate operational assignment from the clinical authorization workflow.
            frappe.db.set_value("Rehab Order", doc.name, "status", "Pending Review")
            return doc.name

        def team_in(department, member):
            return team_console.save_team(dict(
                team_name=department, company=self.company, department=department, team_lead=member,
                enabled=1, members=[dict(therapist=member, member_role="Member", valid_from=str(getdate()))],
                reason="隔离验收",
            ))["name"]

        local, remote = order_in(self.dept), order_in(self.other)
        team, other_team = team_in(self.dept, self.therapist), team_in(self.other, self.outside)
        effective = f"{self.day} 08:00:00"
        frappe.set_user(self.lead)
        self.assertFalse(A.can("User", "read"))
        row = dispatch.get_detail(local)["row"]
        self.assertTrue(row["can_assign"])
        # A department lead cannot read the remote order at all.
        with self.assertRaises(frappe.PermissionError):
            dispatch.get_detail(remote)
        choices = dispatch.people(local, team, effective)
        self.assertEqual([person["value"] for person in choices], [self.therapist])
        with self.assertRaises(frappe.PermissionError):
            dispatch.people(remote, other_team, effective)
        intent = dict(name=local, modified=row["modified"], assignment_token=row["assignment_token"],
                      action="assign", team=team, effective_from=effective, reason="隔离验收")
        with self.assertRaises(frappe.ValidationError):
            dispatch.preview_change(dict(intent, therapist=self.outside))
        preview = dispatch.preview_change(dict(intent, therapist=self.therapist))
        self.addCleanup(frappe.cache.delete_value, "rehab_dispatch:" + preview["token"])
        self.assertEqual(preview["after"]["responsibility"], choices[0]["label"])
        self.assertEqual(dispatch.confirm_change({"token": preview["token"]})["action"], "assign")
        detail = dispatch.get_detail(local)
        self.assertEqual(detail["row"]["assigned_to"], self.therapist)
        self.assertEqual(detail["history"][0]["person"], choices[0]["label"])
        self.assertFalse(frappe.db.exists("Rehab Treatment Task", {"rehab_order": local}))
        self.assertFalse(A.can("User", "read"))
        info = team_console.get_team(team)
        update = dict(name=team, modified=info["modified"], team_name=info["team_name"],
                      enabled=0, company=self.company, department=self.dept, team_lead=self.therapist,
                      reason="隔离站停用预览", members=[dict(name=info["members"][0]["name"],
                      therapist=self.therapist, member_role="Member", valid_from=str(getdate()))])
        outcome = team_console.preview(update)
        self.assertEqual(outcome["impact"]["assignments"], 1, outcome)
        self.assertTrue(outcome["blockers"])
        with patch.object(dispatch, "order", side_effect=frappe.PermissionError("hidden")):
            hidden = team_console.preview(update)
            self.assertIsNone(hidden["impact"]["assignments"])
            self.assertTrue(hidden["blockers"])
        with self.assertRaises(frappe.ValidationError):
            team_console.save_team(dict(update, review=outcome["review"]))
        self.assertTrue(team_console.get_team(team)["enabled"])

    def workspace(self):
        from rehab import roster_board as board
        return board.week(self.company,self.dept,str(self.day))

    def batch(self,action="add"):
        from rehab import roster_batch as B
        plan=self.workspace()["plans"][0]
        return B,dict(name=plan["name"],modified=plan["modified"],action=action,reason="核对后办理",evidence="隔离资质",
                 staff=[self.therapist],dates=[str(self.day)],periods=[dict(start="13:00",end="14:00")],kind="Work",mode="only",projects=[self.project])

    def test_calendar_extra_batch_and_scoping(self):
        from rehab import roster_board as board
        frappe.set_user(self.lead)
        self.assertTrue(board.options()["companies"])
        roster.save_plan(self.form(self.dept,self.therapist))
        with self.assertRaises(frappe.PermissionError):board.week(self.company,self.other,str(self.day))
        self.assertEqual(self.workspace()["rules"][0]["state"],"missing")
        B,action=self.batch()
        initial=B.preview(action)
        self.assertTrue(initial["can_confirm"],initial)
        self.assertFalse(self.workspace()["rows"])
        result=B.confirm(dict(token=initial["token"]))
        self.assertEqual(result["count"],1)
        self.assertEqual(B.confirm(dict(token=initial["token"])),result)
        self.assertFalse(B.preview(action)["can_confirm"])
        row=self.workspace()["rows"][0]
        self.assertNotIn("credential_reference",row)
        args=dict(action,action="time",selection=[dict(name=row["name"],modified=row["modified"])],periods=[dict(start="14:00",end="16:00")])
        adjusted=B.preview(args)
        self.assertTrue(adjusted["can_confirm"],adjusted)
        B.confirm(dict(token=adjusted["token"]))
        self.assertEqual(self.workspace()["rows"][0]["starts_at"][11:16],"14:00")
        with self.assertRaises(frappe.PermissionError):B.preview(dict(action,staff=[self.outside]))

    def test_renewal_requires_opt_in_and_preserves_generated_days(self):
        from rehab import roster_renewal as automation
        frappe.set_user(self.lead)
        plan=roster.save_plan(self.form(self.dept,self.therapist))
        automation.renew(plan["name"])
        self.assertEqual(self.workspace()["rows"],[])
        automation.configure(dict(action="renew",name=plan["name"],modified=plan["modified"],days=7,reason="复核续排范围"))
        automation.renew(plan["name"])
        automation.renew(plan["name"])
        board=self.workspace()
        self.assertEqual(len(board["rows"]),1)
        self.assertEqual(board["rules"][0]["state"],"matched")
        self.assertEqual(board["plans"][0]["last_count"],1)
        self.assertEqual(next(x for x in board["coverage"] if x["value"]==self.project)["days"],[str(self.day)])
        data=dict(self.form(self.dept,self.therapist),name=plan["name"],modified=board["plans"][0]["modified"])
        roster.save_plan(data)
        self.assertEqual(self.workspace()["plans"][0]["days"],0)

    def test_templates_and_copy(self):
        from rehab import roster_renewal as automation
        frappe.set_user(self.lead)
        form=self.form(self.dept,self.therapist)
        form["ends_on"]=str(self.day+timedelta(days=7))
        plan=roster.save_plan(form)
        automation.configure(dict(action="template",label="上午",periods=[dict(start="08:00",end="11:00")],kind="Work",name=plan["name"],modified=plan["modified"]))
        self.assertEqual(self.workspace()["plans"][0]["templates"][0]["label"],"上午")
        B,data=self.batch()
        data["mode"]="auto"
        with patch.object(B,"catalog",return_value={self.project:"范围"}):
            pr=B.preview(data)
            self.assertTrue(pr["can_confirm"],pr)
            B.confirm(dict(token=pr["token"]))
        cp=dict(data,action="copy",dates=[form["ends_on"]])
        pr=B.preview(cp)
        self.assertTrue(pr["can_confirm"],pr)
        B.confirm(dict(token=pr["token"]))
        self.assertFalse(B.preview(cp)["can_confirm"])

    def test_sync_preserves_other_slots_and_rejects_stale_preview(self):
        frappe.set_user(self.lead)
        plan = roster.save_plan(self.form(self.dept, self.therapist))
        B, data = self.batch()
        pending = B.preview(data)
        roster.save_plan(dict(self.form(self.dept, self.therapist), name=plan["name"], modified=plan["modified"]))
        with self.assertRaises(frappe.TimestampMismatchError):
            B.confirm(dict(token=pending["token"]))
        self.assertFalse(self.workspace()["rows"])
        B, data = self.batch()
        B.confirm(dict(token=B.preview(data)["token"]))
        row = self.workspace()["rows"][0]
        args = dict(data, action="sync", selection=[dict(name=row["name"], modified=row["modified"])])
        preview = B.preview(args)
        self.assertTrue(preview["can_confirm"], preview)
        B.confirm(dict(token=preview["token"]))
        self.assertEqual(self.workspace()["rules"][0]["state"], "matched")
        with self.assertRaises(frappe.TimestampMismatchError):
            B.preview(args)

    def test_renewal_defers_person_day_on_conflict_and_checks_operator(self):
        from rehab import roster_renewal as automation
        frappe.set_user(self.lead)
        form = self.form(self.dept, self.therapist)
        form["slots"].append(dict(form["slots"][0], start="13:00", end="14:00"))
        plan = roster.save_plan(form)
        automation.configure(dict(action="renew", name=plan["name"], modified=plan["modified"], days=7, reason="已核对"))
        frappe.db.set_value("User", self.lead, "enabled", 0)
        with self.assertRaises(frappe.PermissionError):
            automation.renew(plan["name"])
        frappe.db.set_value("User", self.lead, "enabled", 1)
        original = roster.check_candidate
        def block_one(doc, user, start, *args, **kwargs):
            if start.hour == 13:
                frappe.throw("下午有冲突")
            original(doc, user, start, *args, **kwargs)
        with patch.object(roster, "check_candidate", side_effect=block_one):
            automation.renew(plan["name"])
        board = self.workspace()
        self.assertEqual(board["rows"], [])
        self.assertIn("2 个时段", board["plans"][0]["notice"])

    def team_form(self, title, extra=None):
        members = [dict(therapist=self.therapist, member_role="Member", valid_from=str(getdate()))]
        if extra:
            members.append(dict(therapist=extra, member_role="Member", valid_from=str(getdate())))
        return dict(team_name=self.code+title, company=self.company, department=self.dept,
                    team_lead=self.therapist, members=members, enabled=1, reason="核对成员与项目")

    def test_team_scope_preview_and_future_membership(self):
        from rehab import team_console as teams, team_workspace as W, charge_access as A
        extra = self.staff("future", "Rehab Therapist", "Therapist", self.dept)
        frappe.set_user(self.lead)
        self.assertFalse(A.can("User","read"))
        self.assertIn(extra, [r["value"] for r in teams.people(self.company,self.dept)])
        with self.assertRaises(frappe.PermissionError):
            teams.people(self.company,self.other)
        with self.assertRaises(frappe.PermissionError):
            teams.preview(self.team_form("outside", self.outside))
        data=self.team_form("team",extra)
        data["members"][1]["valid_from"]=str(self.day)
        review=teams.preview(data)
        self.assertFalse(review["blockers"],review)
        self.assertEqual(teams.get_teams(keyword=self.code)["total"],0)
        name=teams.save_team(dict(data,review=review["review"]))["name"]
        self.assertTrue(teams.get_team(name)["can_edit"])
        self.assertEqual(len(roster.team_people(self.company,self.dept,name)),1)
        self.assertEqual(len(roster.team_people(self.company,self.dept,name,str(self.day))),2)
        with patch.object(W.B,"catalog",return_value={self.project:"隔离项目"}):
            board=W.overview(name,str(self.day))
        self.assertEqual(len(board["stats"]),2)
        self.assertEqual(len(board["projects"][0]["people"]),2)
        self.assertFalse(A.can("User","read"))
        frappe.set_user(self.therapist)
        with self.assertRaises(frappe.PermissionError):
            W.overview(name,str(self.day))

    def test_move_is_atomic_and_retains_old_membership(self):
        from rehab import team_console as teams
        extra=self.staff("moving", "Rehab Therapist", "Therapist", self.dept)
        frappe.set_user(self.lead)
        data=self.team_form("A", extra)
        data.update(teams.save_team(data))
        target=teams.save_team(self.team_form("B"))
        old=teams.get_team(data["name"])
        for i,m in enumerate(old["members"]):
            data["members"][i]["name"]=m["name"]
        data["members"][1]["valid_to"]=str(getdate())
        data["move"]=dict(target,row=data["members"][1]["name"])
        review=teams.preview(data)
        self.assertFalse(review["blockers"],review)
        self.assertEqual(len(teams.get_team(target["name"])["members"]),1)
        with self.assertRaises(frappe.ValidationError):
            teams.save_team(dict(data,review="stale"))
        with patch.object(teams.A,"audit",side_effect=[None,frappe.ValidationError("模拟目标组失败")]):
            with self.assertRaises(frappe.ValidationError):
                teams.save_team(dict(data,review=review["review"]))
        self.assertFalse(teams.get_team(data["name"])["members"][1]["valid_to"])
        teams.save_team(dict(data,review=review["review"]))
        self.assertEqual(teams.get_team(data["name"])["members"][1]["valid_to"],str(getdate()))
        members=teams.get_team(target["name"])["members"]
        self.assertEqual(members[1]["valid_from"],str(getdate()+timedelta(days=1)))
        self.assertEqual(members[1]["therapist"],extra)
        with self.assertRaises(frappe.TimestampMismatchError):
            teams.save_team(dict(data,review=review["review"]))
