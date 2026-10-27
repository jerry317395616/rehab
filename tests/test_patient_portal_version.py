"""A changed signature asset must invalidate the patient portal's browser cache."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from rehab.www.rehab_patient import PORTAL_ASSETS, portal_asset_version


class PortalAssetVersionTests(unittest.TestCase):
    def test_each_signature_asset_changes_the_rendered_version(self):
        with TemporaryDirectory() as folder:
            root=Path(folder)
            for name in PORTAL_ASSETS:
                p=root/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(name.encode())
            original=portal_asset_version(root)
            for name in ('js/patient_portal.js','css/consent.css','js/consent_document.js','js/consent_patient.js'):
                p=root/name;before=p.read_bytes();p.write_bytes(before+b' updated')
                self.assertNotEqual(portal_asset_version(root),original,name)
                p.write_bytes(before)
