import hashlib,io,json,tarfile,tempfile,unittest
from pathlib import Path
from rehab.recovery_rules import identifier,quote,digest,member_path,inventory,manifest_entries


def member(name,size=0,kind=tarfile.REGTYPE):
    t=tarfile.TarInfo(name);t.size=size;t.type=kind;return t


class RecoveryRules(unittest.TestCase):
    def test_generated_database_has_no_grant_wildcards(self):
        self.assertEqual(identifier('rehabrr'+'a'*16),'rehabrr'+'a'*16)
        for v in ('rehab_20261022','test_rehab_v040_20261027','rehabrr'+'_'*16,'rehabrr'+'a'*15,'rehabrr'+'A'*16,'mysql',None):
            with self.subTest(v=v),self.assertRaises(ValueError):identifier(v)

    def test_sql_identifiers_are_quoted_without_interpolation(self):
        self.assertEqual(quote('tabA`B'),'`tabA``B`')
        self.assertEqual(quote('tabPatient; DROP DATABASE x'),'`tabPatient; DROP DATABASE x`')
        for v in ('',None,'x\0y'):
            with self.assertRaises(ValueError):quote(v)

    def test_canonical_hash_matches_frozen_business_format(self):
        self.assertEqual(digest([{'b':0,'a':'中医'}]),hashlib.sha256(json.dumps([{'a':'中医','b':0}],ensure_ascii=False,sort_keys=True,default=str).encode()).hexdigest())
        self.assertNotEqual(digest([{'a':None}]),digest([{'a':0}]))

    def test_relative_names_preserve_unicode_and_spaces(self):
        self.assertEqual(member_path('./病历 资料/file.pdf'),'病历 资料/file.pdf')
        self.assertEqual(member_path('.',True),'')

    def test_traversal_and_cross_platform_escape_names_are_rejected(self):
        for v in ('../x','a/../x','/root/x','C:/x','a\\x','a\0x','.'):
            with self.subTest(v=v),self.assertRaises(ValueError):member_path(v)

    def test_links_and_special_entries_are_rejected(self):
        for kind in (tarfile.SYMTYPE,tarfile.LNKTYPE,tarfile.CHRTYPE,tarfile.FIFOTYPE):
            with self.subTest(kind=kind),self.assertRaises(ValueError):inventory([member('x',kind=kind)],1024)

    def test_duplicate_names_after_normalization_are_rejected(self):
        with self.assertRaises(ValueError):inventory([member('./x'),member('x')],1024)

    def test_file_directory_ancestor_conflicts_in_either_order_are_rejected(self):
        a,b=member('x'),member('x/y')
        for members in ([a,b],[b,a]):
            with self.assertRaises(ValueError):inventory(members,1024)

    def test_empty_and_zero_byte_files_are_preserved(self):
        entries,total,files=inventory([member('.',kind=tarfile.DIRTYPE),member('a',kind=tarfile.DIRTYPE),member('a/空',0)],0)
        self.assertEqual((len(entries),total,files),(2,0,1))

    def test_limits_fail_without_returning_partial_inventory(self):
        for size,limit,count in ((3,2,5),(0,0,1)):
            with self.assertRaises(ValueError):inventory([member('a',size),member('b',size)],limit,count)
        with self.assertRaises(ValueError):inventory([member('x',-1)],100)
        with self.assertRaises(ValueError):inventory([member('x',1,tarfile.DIRTYPE)],100)

    def test_exact_capacity_and_file_count_are_allowed(self):
        self.assertEqual(inventory([member('x',3),member('y',2)],5,2)[1:],(5,2))

    def test_directory_and_root_entries_also_consume_the_entry_budget(self):
        with self.assertRaises(ValueError):inventory([member('.',kind=tarfile.DIRTYPE),member('a',kind=tarfile.DIRTYPE),member('b',kind=tarfile.DIRTYPE)],0,2)

    def fixture(self,root):
        out={}
        for name in ('snapshot-database.sql.gz','snapshot-files.tar','snapshot-private-files.tar','snapshot-site_config_backup.json'):
            p=root/name;p.write_bytes(b'fixture');out[str(p)]={'bytes':7,'sha256':hashlib.sha256(b'fixture').hexdigest()}
        return out

    def test_full_four_file_manifest_is_verified(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);m=self.fixture(root);self.assertEqual(set(manifest_entries(m,root)),{'database','configuration','private','public'})

    def test_changed_backup_bytes_are_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);m=self.fixture(root);Path(next(iter(m))).write_bytes(b'changed')
            with self.assertRaises(ValueError):manifest_entries(m,root)

    def test_outside_file_and_incomplete_manifest_are_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);child=root/'backups';child.mkdir();m=self.fixture(root)
            with self.assertRaises(ValueError):manifest_entries(m,child)
            m.pop(next(iter(m)))
            with self.assertRaises(ValueError):manifest_entries(m,root)

    def test_duplicate_backup_kind_and_missing_hash_are_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);m=self.fixture(root);p=root/'second-files.tar';p.write_bytes(b'fixture');m[str(p)]=m.pop(str(root/'snapshot-private-files.tar'))
            with self.assertRaises(ValueError):manifest_entries(m,root)
            m=self.fixture(root);next(iter(m.values()))['sha256']=''
            with self.assertRaises(ValueError):manifest_entries(m,root)


if __name__=='__main__':unittest.main()
