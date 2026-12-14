import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "py_modules"))
import poe2c as P  # noqa: E402


class DeleteDownload(unittest.TestCase):
    def test_only_our_files_in_downloads(self):
        h = tempfile.mkdtemp()
        P.set_home(h)
        d = os.path.join(h, "Downloads")
        os.makedirs(os.path.join(d, "sub"))
        for n in ("a.build", os.path.join("sub", "b.build"), "c.txt"):
            with open(os.path.join(d, n), "w") as f:
                f.write("x")
        with open(os.path.join(h, "outside.build"), "w") as f:
            f.write("x")
        P.delete_download(os.path.join(d, "a.build"))
        P.delete_download(os.path.join(d, "sub", "b.build"))
        for bad in (os.path.join(d, "c.txt"), os.path.join(h, "outside.build"), os.path.join(d, "..", "outside.build")):
            with self.assertRaises(RuntimeError):
                P.delete_download(bad)
        self.assertEqual(sorted(os.listdir(d)), ["c.txt", "sub"])
        self.assertTrue(os.path.exists(os.path.join(h, "outside.build")))


if __name__ == "__main__":
    unittest.main()
