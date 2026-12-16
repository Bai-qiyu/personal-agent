"""Offline release selection and installation regression tests."""
import hashlib
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import adapters
import releases


class Versions(unittest.TestCase):
    def test_order(self):
        versions = ['未知','0.9.0','0.10.0-alpha.2','0.10.0-alpha.11','0.10.0','0.11.0']
        self.assertEqual(sorted(reversed(versions), key=releases.version_key), versions)

    def test_selection(self):
        with tempfile.TemporaryDirectory() as tmp:
            a,b,c = [Path(tmp)/name for name in ('old.py','new.py','broken.py')]
            a.write_text("print('cli 1.1.0')")
            b.write_text("print('cli 1.12.0')")
            c.write_text('raise SystemExit(1)')
            for name in releases.PROVIDERS:
                with patch.object(adapters,'candidates',return_value=[(a,'PATH'),(c,'local'),(b,'IDE')]):
                    self.assertEqual(adapters.executable(name),str(b))
                with patch.dict(os.environ,{name.upper()+'_BIN':str(a)}):
                    self.assertEqual(adapters.executable(name),str(a))
            b.write_text("print('cli 0.12.13')")
            with patch.object(adapters,'candidates',return_value=[(a,'PATH'),(b,'IDE')]):
                self.assertEqual(adapters.executable('agy'),str(a))

    def test_standard_path_and_pin(self):
        path=Path.home()/".gemini/bin"/("agy"+releases.SUFFIX)
        with patch.dict(os.environ,{"AGY_BIN":str(path),"PERSONAL_AGENT_PIN_BIN":"0"}):
            self.assertFalse(releases.pinned("agy"))
            os.environ["PERSONAL_AGENT_PIN_BIN"]="1"
            self.assertTrue(releases.pinned("agy"))

    def test_install(self):
        payload = b"new executable"
        def stage(path, url, digest, progress=None):
            path.write_bytes(payload)
            releases.verify(path, digest)
        with tempfile.TemporaryDirectory() as tmp, patch.object(releases,'ROOT',Path(tmp)), \
                patch.dict(os.environ,{'AGY_BIN':''}), patch.object(releases,'download',stage), \
                patch.object(adapters,'selected',return_value={'version':'1.0.0'}), \
                patch.object(adapters,'probe_version',return_value='1.1.0') as probe, \
                patch.object(releases,'release') as release:
            release.return_value=('1.1.0','https://example.invalid/agy',b'bad')
            self.assertRaises(ValueError,releases.update,'agy')
            probe.assert_not_called()
            self.assertFalse(releases.managed('agy'))
            release.return_value=('1.1.0','https://example.invalid/agy',hashlib.sha512(payload).digest())
            probe.return_value=None
            self.assertRaises(ValueError,releases.update,'agy')
            self.assertFalse(releases.managed('agy'))
            probe.return_value='1.1.0'
            releases.update('agy')
            self.assertEqual(releases.managed('agy')[0].read_bytes(),payload)
            release.reset_mock()
            releases.update('agy')
            release.assert_not_called()


if __name__=='__main__':
    unittest.main()
