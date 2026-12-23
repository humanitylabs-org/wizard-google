"""wizard-os#1818: Allow on an app's request never opens an empty account picker. It picks among the accounts signed
in here (an app grant can't name a Quick connect account) and, with none, says why and offers the sign-in. The browser
proof is tests/allow_no_account_browser.cjs."""
import os
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class AllowNoAccountTests(unittest.TestCase):
    def test_allow_is_wired(self):
        js = (ROOT / 'web' / 'app.js').read_text()
        self.assertIn("button('Allow', () => allow(r))", js)
        self.assertIn('function noAccountSheet(r)', js)
        self.assertNotIn('...home.accounts.map(a => row(', js)  # the picker lists shareable accounts only

    @unittest.skipUnless(os.environ.get('PLAYWRIGHT_PATH') and shutil.which('node'), 'needs PLAYWRIGHT_PATH and node')
    def test_browser(self):
        run = subprocess.run(['node', str(ROOT / 'tests' / 'allow_no_account_browser.cjs')], capture_output=True, text=True, timeout=300)
        self.assertEqual(run.returncode, 0, run.stdout[-2000:] + run.stderr[-2000:])


if __name__ == '__main__':
    unittest.main()
