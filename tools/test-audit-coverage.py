import importlib.util
import json
from pathlib import Path
import unittest
spec = importlib.util.spec_from_file_location('coverage', Path(__file__).with_name('audit-coverage.py'))
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)

class CoverageTests(unittest.TestCase):
    def test_cuda(self):
        self.assertEqual(m.cuda_requirements({'python_installed':[{'name':'torch','version':'2.15.0+cu132'},{'name':'torchvision','version':'0.29.2+cu132'},{'name':'other','version':'1.0.0+cu132'}]}), [{'name':'torch','installed':'2.15.0+cu132','base':'2.15.0'},{'name':'torchvision','installed':'0.29.2+cu132','base':'0.29.2'}])
    def test_cpu(self):
        self.assertEqual(m.cuda_requirements({'python_installed':[{'name':'torch','version':'2.15.0'}]}), [])
    def test_audit(self):
        expected={('torch','2.15.0')}; raw=json.dumps({'dependencies':[{'name':'torch','version':'2.15.0','vulns':[]}]})
        self.assertEqual(m.audit_status(0,raw,expected),'no findings reported (base versions only)')
        self.assertEqual(m.audit_status(0,raw,expected|{('torchvision','0.29.2')}),'incomplete')
        self.assertEqual(m.audit_status(0,'{}',expected),'incomplete')
        self.assertEqual(m.audit_status(1,json.dumps({'dependencies':[{'vulns':[{'id':'test'}]}]}),expected),'findings')
    def test_candidate(self):
        raw=json.dumps({'metadata':{},'vulnerabilities':{}}); lock={'packages':{'node_modules/electron':{'version':'44.11.6'},'node_modules/@electron-internal/extract-zip':{}}}
        self.assertEqual(m.candidate_status(0,raw,lock,'44.11.6'),'no findings reported')
        lock['packages']['node_modules/extract-zip']={}
        self.assertIn('incomplete',m.candidate_status(0,raw,lock,'44.11.6'))
        self.assertEqual(m.candidate_status(1,json.dumps({'metadata':{},'vulnerabilities':{'electron':{}}}),lock,'44.11.6'),'findings')

if __name__=='__main__': unittest.main()
