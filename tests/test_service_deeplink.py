"""wizard-social#17: ?start=service&service=<id> opens one sheet whose button switches that service on (the Google
consent included) for the account that lacks it. The browser proof is tests/service_deeplink_browser.cjs."""
import os
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class ServiceDeepLinkTests(unittest.TestCase):
    def test_the_deep_link_is_wired(self):
        js = (ROOT / 'web' / 'app.js').read_text()
        self.assertIn("start === 'service'", js)
        self.assertIn('function serviceSheet(id)', js)

    @unittest.skipUnless(os.environ.get('PLAYWRIGHT_PATH') and shutil.which('node'), 'needs PLAYWRIGHT_PATH and node')
    def test_browser(self):
        run = subprocess.run(['node', str(ROOT / 'tests' / 'service_deeplink_browser.cjs')], capture_output=True, text=True, timeout=300)
        self.assertEqual(run.returncode, 0, run.stdout[-2000:] + run.stderr[-2000:])


if __name__ == '__main__':
    unittest.main()
