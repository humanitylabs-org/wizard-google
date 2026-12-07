"""#44: Google's floating text panels are solid, also hosted in WizardOS.

Hosted, the shell sends a transparent canvas and translucent --wz-overlay / --wz-surface and never --wz-panel,
so a panel painted only with those tokens (or with backdrop blur) is see-through. Each panel must end its
background on the solid --app-panel. The pixel proof is tests/opaque_sheets_browser.cjs (Playwright); it runs
here too when PLAYWRIGHT_PATH points at a Playwright install.
"""
import os
import re
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CSS = re.sub(r'/\*.*?\*/', '', '\n'.join((ROOT / 'web' / name).read_text() for name in ('ui.css', 'styles.css')), flags=re.S)
PANELS = ['.wz-sheet', '.wz-sheet > .actions:last-child', '.wz-sheet-x']


def rules(selector):
    return [body for sel, body in re.findall(r'([^{}]+)\{([^{}]*)\}', CSS) if sel.strip() == selector]


class OpaquePanels(unittest.TestCase):
    def test_app_panel_is_solid_without_shell_panel(self):
        self.assertIn('--app-panel: var(--wz-panel, var(--wz-base, #05030c));', CSS)

    def test_every_panel_ends_on_the_solid_base(self):
        # ui.css (the canonical kit snapshot) loads before styles.css, so the last declaration wins.
        for selector in PANELS:
            with self.subTest(selector=selector):
                decls = [d for body in rules(selector) for d in re.findall(r'(?:^|;)\s*([-a-z]+)\s*:\s*([^;]+)', body)]
                bg = [v.strip() for k, v in decls if k == 'background']
                self.assertTrue(bg, selector)
                self.assertTrue(bg[-1].endswith('var(--app-panel)'), f'{selector}: {bg[-1]}')
                blur = [v.strip() for k, v in decls if k == 'backdrop-filter']
                self.assertTrue(not blur or blur[-1] == 'none', f'{selector}: {blur}')

    @unittest.skipUnless(os.environ.get('PLAYWRIGHT_PATH') and shutil.which('node'), 'needs PLAYWRIGHT_PATH and node')
    def test_pixels(self):
        run = subprocess.run(['node', str(ROOT / 'tests' / 'opaque_sheets_browser.cjs')], capture_output=True, text=True, timeout=300)
        self.assertEqual(run.returncode, 0, run.stdout[-2000:] + run.stderr[-2000:])


if __name__ == '__main__':
    unittest.main()
