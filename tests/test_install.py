import contextlib
import importlib.util
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import hermes_yaml as yaml
from gateway.config import PlatformConfig

path=Path(__file__).resolve().parents[1]/"scripts/install.py"
spec=importlib.util.spec_from_file_location("bale_install",path)
installer=importlib.util.module_from_spec(spec)
spec.loader.exec_module(installer)


class InstallationTests(unittest.TestCase):
    def test_configuration_preserves_other_settings_and_secret_files_stay_private(self):
        with tempfile.TemporaryDirectory() as tmp:
            home=Path(tmp)
            cfg={"model":{"default":"existing-model"},"platforms":{"other":{"enabled":True}},"plugins":{"enabled":["existing-plugin"]}}
            (home/"config.yaml").write_text(yaml.safe_dump(cfg))
            original="OTHER_SECRET=unchanged\n"
            (home/".env").write_text(original)
            token_file=home/"old-env"
            token_file.write_text("TELEGRAM_BOT_TOKEN=123456:dummy-local-token\n")
            with contextlib.redirect_stdout(io.StringIO()):
                installer.install(home,"42",token_file)
                installer.install(home,"42",token_file)
            actual=yaml.safe_load((home/"config.yaml").read_text())
            self.assertEqual(actual["model"],cfg["model"])
            self.assertEqual(actual["platforms"]["other"],cfg["platforms"]["other"])
            self.assertEqual(actual["platforms"]["bale"]["allow_from"],["42"])
            parsed=PlatformConfig.from_dict(actual["platforms"]["bale"])
            self.assertEqual(parsed.home_channel.platform.value,"bale")
            self.assertEqual(actual["plugins"]["enabled"].count("bale-gateway"),1)
            self.assertIn(original,(home/".env").read_text())
            self.assertEqual((home/".env").stat().st_mode & 0o777,0o600)
            for backup in (home/"backups").iterdir():
                self.assertEqual(backup.stat().st_mode & 0o777,0o700)
                self.assertEqual((backup/".env").stat().st_mode & 0o777,0o600)

    def test_failed_config_write_rolls_back_credentials_and_plugin_link(self):
        with tempfile.TemporaryDirectory() as tmp:
            home=Path(tmp)
            (home/"config.yaml").write_text("model: existing\n")
            (home/".env").write_text("OTHER_SECRET=unchanged\n")
            token_file=home/"old-env"
            token_file.write_text("TELEGRAM_BOT_TOKEN=123456:dummy-local-token\n")
            original=installer.atomic_write
            calls=0
            def fail_once(*args,**kwargs):
                nonlocal calls
                calls+=1
                if calls==2:raise OSError("simulated disk failure")
                return original(*args,**kwargs)
            with patch.object(installer,"atomic_write",side_effect=fail_once),self.assertRaises(OSError):
                installer.install(home,"42",token_file)
            self.assertEqual((home/".env").read_text(),"OTHER_SECRET=unchanged\n")
            self.assertEqual((home/"config.yaml").read_text(),"model: existing\n")
            self.assertFalse((home/"plugins/bale-gateway").exists())
