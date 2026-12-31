import hashlib
from pathlib import Path
from runpy import run_path
from tempfile import TemporaryDirectory
from unittest import TestCase

package_check = run_path(str(Path(__file__).resolve().parents[1] / "k2aam-fleet-agent"))["package_check"]


class PackageCheckTests(TestCase):
    def test_local_edits_and_missing_sources(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest = root / "openwebrx.md5sums"
            self.assertEqual(package_check(manifest, root)["state"], "unknown")
            names = ["faxschedule.py", "service/__init__.py", "source/resampler.py"]
            prefix = "usr/lib/python3/dist-packages/owrx/"
            digest = hashlib.md5(b"original", usedforsecurity=False).hexdigest()
            manifest.write_text(digest+"  usr/share/other.py\n")
            self.assertEqual(package_check(manifest, root)["state"], "unknown")
            manifest.write_text("".join(digest+"  "+prefix+n+"\n" for n in names))
            for n in names:
                f = root / prefix / n
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_bytes(b"original")
            self.assertEqual(package_check(manifest, root)["state"], "match")
            for n in names:
                (root / prefix / n).write_bytes(b"hotfix")
            self.assertEqual(package_check(manifest, root)["changed"], names)
            f.unlink()
            result = package_check(manifest, root)
            self.assertEqual(result["missing"], names[-1:])
            self.assertEqual(result["count"], 3)
            self.assertEqual(result["state"], "different")
