import importlib.util
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

class ReadCacheTests(unittest.TestCase):
    def setUp(self):
        self.frappe=SimpleNamespace(session=SimpleNamespace(user='billing@example.invalid'))
        spec=importlib.util.spec_from_file_location('isolated_billing_cache',Path(__file__).resolve().parents[1]/'rehab'/'billing_v11_readcache.py')
        self.cache=importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules,frappe=self.frappe):spec.loader.exec_module(self.cache)
        self.count=0
    def read(self):self.count+=1;return self.count
    def test_no_cache_outside_read_endpoint(self):
        self.assertEqual(self.cache.cached('record','a',self.read),1);self.assertEqual(self.cache.cached('record','a',self.read),2)
    def test_request_reuses_but_next_request_revalidates(self):
        for expected in (1,2):
            with self.cache.request():
                self.assertEqual(self.cache.cached('record','a',self.read),expected);self.assertEqual(self.cache.cached('record','a',self.read),expected)
    def test_actor_change_cannot_reuse_source_authority(self):
        with self.cache.request():
            self.assertEqual(self.cache.cached('record','a',self.read),1);self.frappe.session.user='other@example.invalid'
            self.assertEqual(self.cache.cached('record','a',self.read),2);self.assertEqual(self.cache.cached('record','a',self.read),3)
    def test_locking_reads_always_revalidate(self):
        with self.cache.request():
            self.assertEqual(self.cache.cached('record','a',self.read,lock=True),1);self.assertEqual(self.cache.cached('record','a',self.read,lock=True),2)
    def test_exception_discards_request_authority(self):
        with self.assertRaises(RuntimeError):
            with self.cache.request():self.cache.cached('record','a',self.read);raise RuntimeError()
        self.assertEqual(self.cache.cached('record','a',self.read),2)
    def test_endpoint_wrapper_never_shares_permission_decisions(self):
        @self.cache.endpoint
        def endpoint():return self.cache.cached('authority','patient',self.read)
        self.assertEqual(endpoint(),1);self.assertEqual(endpoint(),2)

if __name__=='__main__':unittest.main()
