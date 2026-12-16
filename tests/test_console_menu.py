import copy
import unittest

from rehab.console_menu import definition, filter_doctor_navigation, filter_sidebars, personnel_navigation


def link(name, kind='DocType', **fields):
    return dict(type='Link', link_type=kind, link_to=name, key=name, **fields)


class ConsoleMenuTests(unittest.TestCase):
    def test_dedicated_roles_keep_authorized_targets_and_never_invent_links(self):
        from rehab.console_menu import (
            CHARGING, DISPATCH, ROSTER_PLAN, ROSTER_SLOT, THERAPIST_STATION,
            TREATMENT_BOOKING, WORKSTATION_TARGETS, workstation_navigation,
        )
        from rehab.role_catalog import BILLING, LEAD, THERAPIST, workstation_job

        expected = {
            BILLING: (CHARGING,),
            THERAPIST: (THERAPIST_STATION, ("Page", "rehab-assessments")),
            LEAD: (DISPATCH, ROSTER_PLAN, ROSTER_SLOT, TREATMENT_BOOKING,
                   ("DocType", "Rehab Therapy Team"), ("DocType", "Rehab Resource")),
        }
        catalog = [(i["link_type"], i["link_to"]) for s in definition()["sections"] for i in s["items"]]
        for role, targets in expected.items():
            self.assertEqual(workstation_job({role, "Suite User"}), role)
            for extra in ("System Manager", "康复系统管理员", "Rehab Physician"):
                self.assertIsNone(workstation_job({role, extra}))
            self.assertEqual(WORKSTATION_TARGETS[role], targets)
            for count in range(len(targets) + 1):
                with self.subTest(role=role, removed=count):
                    items = [dict(id=name, target=dict(type=t, name=name)) for t, name in catalog
                             if (t, name) not in targets[:count]]
                    nodes = [dict(id=i["id"], type="item") for i in items]
                    module = dict(items=items, navigation=[dict(type="section", children=nodes)],
                                  default_item_id="Company")
                    workstation_navigation(module, role)
                    visible = {n for _, n in targets[count:]}
                    self.assertEqual({i["id"] for i in module["items"]}, visible)
                    self.assertEqual({i["id"] for s in module["navigation"] for i in s["children"]}, visible)
                    self.assertEqual(module.get("default_item_id"), targets[count][1] if visible else None)

    def test_single_job_api_entry_checks_follow_menu_policy(self):
        import sys
        from types import SimpleNamespace
        from unittest.mock import patch
        from rehab.console_menu import (
            CHARGING, DISPATCH, DOCTOR_WORKSTATION, INTAKE_PROFILES, ROSTER_SLOT,
            THERAPIST_STATION, TREATMENT_BOOKING, require_workstation,
        )
        from rehab.role_catalog import BILLING, BOOKING, LEAD, PHYSICIAN, THERAPIST

        def deny(message, error):
            raise error(message)

        fake = SimpleNamespace(session=SimpleNamespace(user="user"), throw=deny, PermissionError=PermissionError)
        permissions = SimpleNamespace(roles=lambda: jobs)
        allowed = {
            BOOKING: {INTAKE_PROFILES[0], TREATMENT_BOOKING},
            PHYSICIAN: {INTAKE_PROFILES[0], DOCTOR_WORKSTATION},
            THERAPIST: {THERAPIST_STATION},
            BILLING: {CHARGING},
            LEAD: {DISPATCH, ROSTER_SLOT, TREATMENT_BOOKING},
        }
        with patch.dict(sys.modules, {"frappe": fake, "rehab.charge_access": permissions}):
            for job, targets in allowed.items():
                jobs = {job}
                for target in set.union(*allowed.values()):
                    with self.subTest(job=job, target=target):
                        if target in targets:
                            require_workstation(target)
                        else:
                            with self.assertRaises(PermissionError):
                                require_workstation(target)
            jobs = {PHYSICIAN, BOOKING}
            require_workstation(DOCTOR_WORKSTATION)
            require_workstation(TREATMENT_BOOKING)
            with self.assertRaises(PermissionError):
                require_workstation(DISPATCH)
            jobs = {BILLING, "康复系统管理员"}
            require_workstation(DOCTOR_WORKSTATION)
            jobs = {BILLING}
            fake.session.user = "Administrator"
            require_workstation(DOCTOR_WORKSTATION)

    def test_multiple_jobs_union_never_adds_unrelated_or_ungranted_targets(self):
        from rehab.role_catalog import BOOKING, THERAPIST, workstation_jobs
        from rehab.console_menu import workstation_navigation

        jobs = workstation_jobs({BOOKING, THERAPIST})
        targets = [("Page", "rehab-treatment-workstation"), ("DocType", "Rehab Treatment Task"),
                   ("DocType", "Patient"), ("DocType", "Sales Invoice")]
        items = [dict(id=n, type="item", target=dict(name=n, type=t)) for t, n in targets]
        module = dict(items=items, navigation=items)
        workstation_navigation(module, *jobs)
        self.assertEqual(module["items"], items[:3])
        self.assertEqual(module["navigation"], items[:3])
        self.assertEqual(module["default_item_id"], "rehab-treatment-workstation")

    def test_single_physician_menu_limits_bookmarks_and_retains_intake_sources(self):
        from rehab.console_menu import workstation_navigation
        from rehab.role_catalog import PHYSICIAN, physician_only
        self.assertTrue(physician_only({"Suite User", "Rehab Physician"}))
        for role in ("康复系统管理员", "System Manager", "Rehab Therapist", "登记与预约员"):
            self.assertFalse(physician_only({"Rehab Physician", role}))
        entries = [("visit", "Report", "Rehab Patient Visits"), ("patient", "DocType", "Patient"),
                   ("doctor", "Report", "Rehab Doctor Workstation"), ("resources", "DocType", "Rehab Resource")]
        items = [dict(id=i, target=dict(type=t, name=n)) for i, t, n in entries]
        clinical = [dict(type="item", id=i) for i in ("visit", "patient", "doctor")]
        module = dict(items=items, navigation=[dict(type="section", children=clinical),
                                               dict(type="section", children=[dict(type="item", id="resources")])])
        workstation_navigation(module, PHYSICIAN)
        self.assertEqual(module["items"], items[:3])
        self.assertEqual(module["navigation"], [dict(type="section", children=clinical)])
        self.assertEqual(module["default_item_id"], "doctor")

    def test_booking_only_job_keeps_intake_and_booking_and_prefers_visits(self):
        from rehab.console_menu import workstation_navigation
        from rehab.role_catalog import BOOKING, workstation_job

        self.assertEqual(workstation_job({BOOKING, "Suite User"}), BOOKING)
        for extra_role in ("康复系统管理员", "System Manager", "Rehab Therapist"):
            self.assertIsNone(workstation_job({BOOKING, extra_role}))

        targets = [
            ("booking", "DocType", "Rehab Treatment Task"),
            ("company", "DocType", "Company"),
            ("visit", "DocType", "Patient Encounter"),
            ("patient", "Report", "Rehab Patient Registration"),
            ("doctor", "Report", "Rehab Doctor Workstation"),
            ("personnel", "Console", "Personnel"),
        ]
        items = [dict(id=i, target=dict(type=t, name=n)) for i, t, n in targets]
        nodes = {i: dict(type="item", id=i) for i, _, _ in targets}
        scheduling = dict(type="section", children=[nodes["booking"]])
        clinical = dict(type="section", children=[nodes["visit"], nodes["patient"]])
        module = dict(items=items, navigation=[
            scheduling, {**clinical, "children": [*clinical["children"], nodes["doctor"]]},
            dict(type="section", children=[nodes["company"], nodes["personnel"]]),
        ])

        workstation_navigation(module, BOOKING)

        self.assertEqual([i["id"] for i in module["items"]], ["booking", "visit", "patient"])
        self.assertEqual(module["navigation"], [scheduling, clinical])
        self.assertEqual(module["default_item_id"], "visit")

    def test_doctor_menu_honours_readable_sources_and_keeps_native_order(self):
        item = {"id": "doctor", "target": {"type": "Report", "name": "Rehab Doctor Workstation", "source": "native"}}
        other = {"id": "other", "target": {"type": "DocType", "name": "Rehab Doctor Workstation"}}
        nodes = [{"type": "item", "id": entry["id"]} for entry in (item, other)]
        base = {"items": [item, other], "navigation": [
            {"type": "section", "children": [{"type": "section", "children": nodes[:1]}, *nodes]},
            {"type": "section", "children": nodes[:1]}]}
        kept = copy.deepcopy(base)
        filter_doctor_navigation(kept, lambda: True)
        self.assertEqual(kept, base)
        hidden = copy.deepcopy(base)
        filter_doctor_navigation(hidden, lambda: False)
        self.assertEqual(hidden["items"], [other])
        self.assertEqual(hidden["navigation"], [{"type": "section", "children": nodes[1:]}])
        filter_doctor_navigation(hidden, lambda: self.fail("A missing entry needs no permission query"))

    def test_intake_forms_use_the_configured_section_and_keep_other_entries_private(self):
        from rehab.intake_navigation import add_nodes

        def item(key):
            return dict(type="item", id=key, key=key)

        visit, patient, other = map(item, ["visit", "patient", "other"])
        section = dict(type="section", key="clinical", title="患者与临床", children=[other])
        module = dict(items=[other], navigation=[section])
        arranged = [dict(section, children=[patient, item("hidden"), visit, other]),
                    dict(type="section", key="private", children=[item("private_report")])]
        additions = {i["id"]: i for i in [patient, visit]}
        add_nodes(module, arranged, additions)
        self.assertEqual(module["navigation"], [dict(section, children=[patient, visit, other])])
        self.assertEqual({i["id"] for i in module["items"]}, {"patient", "visit", "other"})

    def test_unified_personnel_menu_and_authorized_bookmarks(self):
        targets = {"user": "User", "employee": "Rehab Employee Directory", "practitioner": "Healthcare Practitioner"}
        items = [dict(id=key, target=dict(type="DocType", name=name)) for key, name in targets.items()]
        def node(key):
            return dict(type="item", id=key, key=key)
        module = dict(items=items + [node("before"), node("after")], navigation=[
            dict(type="section", title="基础数据", children=[node("before"), node("practitioner"), node("after")]),
            dict(type="section", title="系统管理", children=[node("employee"), node("user")]), node("user")])
        original = copy.deepcopy(module)
        for readable in (set(), {"user"}, {"employee"}, {"practitioner"}, set(targets)):
            with self.subTest(readable=readable):
                projected = personnel_navigation(module, {"can_read_" + key: key in readable for key in targets})
                self.assertEqual([i["id"] for i in projected["items"] if i["id"] in targets],
                                 [key for key in targets if key in readable])
                group, = projected["navigation"]
                self.assertEqual(group["title"], "基础数据")
                expected = ["before", "personnel", "after"] if readable else ["before", "after"]
                self.assertEqual([i["id"] for i in group["children"]], expected)
                self.assertEqual(len([i for i in projected["items"] if i["id"] == "personnel"]), int(bool(readable)))
        self.assertEqual(module, original)

    def test_personnel_home_when_native_section_and_old_links_are_absent(self):
        module = dict(items=[], navigation=[])
        result = personnel_navigation(module, dict(can_read_user=False, can_read_employee=True, can_read_practitioner=False))
        group, = result["navigation"]
        self.assertEqual((group["title"], group["children"][0]["id"]), ("基础数据", "personnel"))

    def test_non_rehab_apps_are_unchanged(self):
        source = {'Users': dict(app='frappe', items=[link('User')])}
        self.assertIs(filter_sidebars(source), source)

    def test_unsupported_pages_and_external_links_are_hidden(self):
        source = {'Rehab': dict(app='rehab', items=[
            link('rehab-assistant', 'Page'), link('help', 'URL'), link('Therapy Type')])}
        self.assertEqual(filter_sidebars(source)['Rehab']['items'], [link('Therapy Type')])

    def test_empty_sections_are_removed_without_flattening_remaining_children(self):
        source = {'Rehab': dict(app='rehab', items=[
            dict(type='Section Break', label='旧功能'), link('legacy', 'Page', child=1),
            dict(type='Section Break', label='自己编排的名称'), link('Therapy Type', child=1)])}
        rows = filter_sidebars(source)['Rehab']['items']
        self.assertEqual([r.get('label') or r.get('link_to') for r in rows], ['自己编排的名称', 'Therapy Type'])
        self.assertEqual(rows[-1]['child'], 1)

    def test_feature_filter_preserves_personal_order_labels_and_input(self):
        source = {'Rehab': dict(app='rehab', items=[
            link('Role', label='自定角色名称'), link('User'), link('legacy', 'Page')])}
        original = copy.deepcopy(source)
        rows = filter_sidebars(source)['Rehab']['items']
        self.assertEqual([r['link_to'] for r in rows], ['Role', 'User'])
        self.assertEqual(rows[0]['label'], '自定角色名称')
        self.assertEqual(source, original)

    def test_empty_rehab_sidebar_disappears(self):
        self.assertEqual(filter_sidebars({'Rehab': dict(app='rehab', items=[link('legacy', 'Page')])}), {})

    def test_assessment_follows_doctor_in_clinical_section_and_targets_are_unique(self):
        groups = definition()['sections']
        entries = [(r['link_type'], r['link_to']) for g in groups for r in g['items']]
        self.assertEqual(len(groups), 6)
        clinical = next(group for group in groups if group['label'] == '患者与临床')
        targets = [item['link_to'] for item in clinical['items']]
        self.assertEqual(targets[targets.index('Rehab Doctor Workstation') + 1], 'rehab-assessments')
        self.assertIn(('Page', 'rehab-assessments'), entries)
        self.assertEqual(len(set(entries)), len(entries))


if __name__ == '__main__':
    unittest.main()
