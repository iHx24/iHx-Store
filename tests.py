import unittest,copy
import sync as m
from unittest.mock import patch
class Checks(unittest.TestCase):
 def setUp(self):
    self.s=m.json.loads((m.OUT/'source.json').read_text())
    self.a=self.s['apps'][0]
    self.v=self.a['versions'][0]
 def test_schema(self): m.validate(self.s)
 def test_duplicate(self):
    self.s['apps'].append(self.a)
    self.assertRaises(ValueError,m.validate,self.s)
 def test_bundle(self):
    self.a['bundleIdentifier']='other'
    self.assertRaises(ValueError,m.validate,self.s)
 def test_host(self):
    self.v['downloadURL']=self.v['downloadURL'].replace('github.com','github.com.invalid')
    self.assertRaises(ValueError,m.validate,self.s)
 def test_hash(self):
    self.v['sha256']=''
    self.assertRaises(ValueError,m.validate,self.s)
 def test_versions(self):
    self.a['versions'].append(self.v)
    self.assertRaises(ValueError,m.validate,self.s)
 def test_unchanged(self):
    with patch.object(m,'asset',return_value=({'digest':'sha256:'+self.v['sha256'],'browser_download_url':self.v['downloadURL']},'v1')),patch.object(m,'request') as http:
        self.assertIs(self.a,m.build('BattLab',{},self.a))
        http.assert_not_called()
 def test_offline(self):
    saved={}
    with patch.object(m,'request',side_effect=OSError),patch.object(m,'write',side_effect=lambda k,d:saved.update({k:d})):
        m.run()
    self.assertEqual(saved['source.json'],self.s)
    self.assertEqual(len(saved['status.json']['issues']),15)
 def test_replace(self):
    with patch.object(m,'asset',return_value=({'digest':'sha256:'+'1'*64},'v1')),patch.object(m,'inspect_ipa',return_value=({'CFBundleShortVersionString':self.v['version'],'CFBundleVersion':self.v['buildVersion']},{})):
        self.assertRaisesRegex(ValueError,'reused version',m.build,'BattLab',{},self.a,'test')
if __name__=='__main__': unittest.main()
