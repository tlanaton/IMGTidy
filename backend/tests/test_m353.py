import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location('audit', Path(__file__).resolve().parents[2] / 'tools/release-vulnerability-audit.py')
audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)

class AuditTests(unittest.TestCase):
    def test_python(self):
        self.assertEqual(audit.classify('python', 0, '{"dependencies":[{"name":"a","vulns":[]}]}'), 'no findings reported')
        self.assertEqual(audit.classify('python', 1, '{"dependencies":[{"name":"a","vulns":[{}]}]}'), 'findings')
        self.assertEqual(audit.classify('python', 0, '{"dependencies":[{"name":"a","skip_reason":"unknown"}]}'), 'incomplete')
    def test_npm_and_failures(self):
        self.assertEqual(audit.classify('npm', 0, '{"vulnerabilities":{},"metadata":{}}'), 'no findings reported')
        self.assertEqual(audit.classify('npm', 1, '{"vulnerabilities":{"a":{}},"metadata":{}}'), 'findings')
        for kind in ('npm', 'python'):
            self.assertEqual(audit.classify(kind, None, ''), 'incomplete')
            self.assertEqual(audit.classify(kind, 0, '{"error":"network"}'), 'incomplete')
