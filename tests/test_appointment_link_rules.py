import unittest
from datetime import datetime,timedelta
from rehab.appointment_link_rules import same_event,acceptable_status,deduplicable


class AppointmentLinkRulesTests(unittest.TestCase):
    def setUp(self):
        self.start=datetime(2026,10,28,9);self.end=self.start+timedelta(minutes=30)
        self.task=dict(native_appointment='a1',native_appointment_unit='u1',patient='p1',company='c1',assigned_to='user1',starts_at=self.start,ends_at=self.end,status='Scheduled')
        self.appt=dict(name='a1',service_unit='u1',patient='p1',company='c1',appointment_based_on_check_in=0,docstatus=0,status='Scheduled')

    def test_exact_identity_and_interval_are_required(self):
        self.assertTrue(same_event(self.task,self.appt,'user1',(self.start,self.end)))
        for key,value in (('name','a2'),('service_unit','u2'),('patient','p2'),('company','c2'),('appointment_based_on_check_in',1),('docstatus',2)):
            with self.subTest(key=key):self.assertFalse(same_event(self.task,{**self.appt,key:value},'user1',(self.start,self.end)))
        self.assertFalse(same_event(self.task,self.appt,'user2',(self.start,self.end)))
        self.assertFalse(same_event(self.task,self.appt,'user1',(self.start,self.end+timedelta(minutes=1))))
        self.assertFalse(same_event(self.task,self.appt,'user1',None))

    def test_only_matching_active_records_are_deduplicated(self):
        self.assertTrue(deduplicable(self.task,self.appt,'user1',(self.start,self.end)))
        self.assertFalse(deduplicable({**self.task,'status':'Cancelled'},self.appt,'user1',(self.start,self.end)))
        self.assertFalse(deduplicable(self.task,{**self.appt,'status':'Closed'},'user1',(self.start,self.end)))

    def test_incomplete_task_never_proves_a_shared_event(self):
        for field in ('native_appointment','native_appointment_unit','patient','company','assigned_to','starts_at','ends_at'):
            with self.subTest(field=field):
                self.assertFalse(same_event({**self.task,field:None},self.appt,'user1',(self.start,self.end)))

    def test_completed_task_only_deduplicates_active_appointment(self):
        completed={**self.task,'status':'Completed'}
        self.assertTrue(deduplicable(completed,self.appt,'user1',(self.start,self.end)))
        for status in ('Closed','Checked Out','Cancelled','No Show'):
            with self.subTest(status=status):
                self.assertFalse(deduplicable(completed,{**self.appt,'status':status},'user1',(self.start,self.end)))

    def test_zero_or_reversed_interval_cannot_be_shared(self):
        self.assertFalse(same_event(self.task,self.appt,'user1',(self.start,self.start)))
        self.assertFalse(same_event(self.task,self.appt,'user1',(self.end,self.start)))

    def test_native_terminal_status_cannot_precede_task(self):
        for status in ('Scheduled','Accepted'):
            self.assertTrue(acceptable_status(status,'Checked In'))
            for closed in ('Cancelled','No Show','Closed','Checked Out'):
                self.assertFalse(acceptable_status(status,closed))
        self.assertTrue(acceptable_status('Completed','Checked Out'))
        self.assertTrue(acceptable_status('Completed','Closed'))
        self.assertFalse(acceptable_status('Completed','Cancelled'))
