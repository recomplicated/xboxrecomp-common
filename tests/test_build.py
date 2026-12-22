"""tools/build.py's tools: unpacked from their zips, and found again. Made-up
zips, nothing is downloaded."""

import hashlib
import json
import os
import sys
import tempfile
import unittest
import zipfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools"))
import release                                              # noqa: E402


class UnpackTest(unittest.TestCase):
    def unpack(self, cache, name, files):
        """The unpacked files of a tool whose zip holds these."""
        archive = os.path.join(cache, name + ".zip")
        with zipfile.ZipFile(archive, "w") as z:
            for path in files:
                z.writestr(path, "x")
        with open(archive, "rb") as f:
            digest = hashlib.sha256(f.read()).hexdigest()
        listing = json.dumps({"tools": [{"name": name, "file": name + ".zip", "url": "", "sha256": digest}]})
        folder = release.unpacked_tool(listing, name, cache)
        self.assertEqual(folder, release.unpacked_tool(listing, name, cache))      # there already
        return sorted(os.path.relpath(os.path.join(at, f), folder).replace("\\", "/")
                      for at, _, names in os.walk(folder) for f in names)

    def test_a_single_top_folder_goes(self):
        with tempfile.TemporaryDirectory() as cache:
            self.assertEqual(self.unpack(cache, "cmake", ["cmake-4/bin/cmake.exe", "cmake-4/doc/a"]),
                             ["bin/cmake.exe", "doc/a"])

    def test_a_single_file_stays_in_the_folder(self):
        with tempfile.TemporaryDirectory() as cache:
            self.assertEqual(self.unpack(cache, "ninja", ["ninja.exe"]), ["ninja.exe"])


if __name__ == "__main__":
    unittest.main()
