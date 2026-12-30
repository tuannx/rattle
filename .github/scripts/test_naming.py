# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

import naming

ROOT = naming.ROOT


def tree(files, words=("http", "ui", "web", "crates"), retired=(("buzztail", "`cargo rattle`", "rfcs/old.md"),)):
    d = Path(tempfile.mkdtemp())
    rows = "".join("  - " + json.dumps({"word": w, "meaning": "x"}) + "\n" for w in words)
    gone = "".join("  - " + json.dumps({"name": n, "instead": u, "kept_only_in": [k]}) + "\n" for n, u, k in retired)
    (d / "NAMING.yaml").write_text(f"schema: naming-v1\nwords:\n{rows}retired:\n{gone}")
    for path, body in files.items():
        (d / path).parent.mkdir(parents=True, exist_ok=True)
        (d / path).write_text(body)
    return d, ["NAMING.yaml", *files]


class Naming(unittest.TestCase):
    def test_the_repository_follows_its_naming_rule(self):
        self.assertEqual(naming.check(ROOT, naming.tracked(ROOT)), [])

    def test_plain_names_pass(self):
        root, files = tree({"stack/ui-web/README.md": "", "stack/http2/README.md": "", "rattle/bazel/crates.bzl": ""})
        self.assertEqual(naming.check(root, files), [])

    def test_an_invented_crate_folder_is_refused(self):
        root, files = tree({"stack/snakeskin/README.md": ""})
        [error] = naming.check(root, files)
        self.assertIn("stack/snakeskin/: the word 'snakeskin'", error)

    def test_an_invented_word_in_a_bazel_file_is_refused(self):
        root, files = tree({"rattle/bazel/fangs.bzl": ""})
        [error] = naming.check(root, files)
        self.assertIn("rattle/bazel/fangs.bzl", error)

    def test_a_second_design_note_without_its_number_is_refused(self):
        one = {"rfcs/0000-template.md": "", "rfcs/0000-a.md": ""}
        root, files = tree(one)
        self.assertEqual(naming.check(root, files), [])
        root, files = tree({**one, "rfcs/0000-b.md": ""})
        [error] = naming.check(root, files)
        self.assertIn("rfcs/0000-a.md, rfcs/0000-b.md: only one design note", error)

    def test_a_design_note_missing_from_the_index_is_refused(self):
        root, files = tree({"rfcs/README.md": "| [0058](0058-a.md) |", "rfcs/0058-a.md": "", "rfcs/0059-b.md": ""})
        self.assertEqual(naming.check(root, files),
                         ["rfcs/0059-b.md: the index in rfcs/README.md has no row for it, "
                          "one that starts with | [0059](0059-b.md) |"])

    def test_a_design_note_named_outside_a_row_a_reader_sees_is_refused(self):
        row = "| [0058](0058-a.md) | A | Accepted |"
        for index in (f"<!-- {row} -->", f"<!--\n{row}\n-->", f"<!-- never closed\n{row}",
                      "See [the note](0058-a.md).", "| [0059](0058-a.md) | The wrong number | Accepted |"):
            root, files = tree({"rfcs/README.md": index, "rfcs/0058-a.md": ""})
            self.assertEqual(len(naming.check(root, files)), 1, index)
        root, files = tree({"rfcs/README.md": f"<!-- a comment -->\n{row}\n", "rfcs/0058-a.md": ""})
        self.assertEqual(naming.check(root, files), [])

    def test_a_retired_name_in_text_or_a_path_is_refused(self):
        root, files = tree({"docs/a.md": "Install Buzztail first", "tools/buzztail.sh": ""})
        errors = naming.check(root, files)
        self.assertEqual(len(errors), 2, errors)
        self.assertTrue(all("retired name 'buzztail'" in e for e in errors))

    def test_a_retired_name_stays_in_the_files_its_row_keeps(self):
        root, files = tree({"rfcs/old.md": "The draft's name, Buzztail, was dropped."})
        self.assertEqual(naming.check(root, files), [])

    def test_multiple_retired_names_keep_their_own_exceptions_and_order(self):
        root, files = tree({"docs/a.md": "DEMO-TOOL and old-tool", "docs/demo-tool.md": "old-tool"},
                           retired=(("old-tool", "new tool", "docs/a.md"),
                                    ("demo-tool", "new demo", "docs/demo-tool.md")))
        self.assertEqual(naming.check(root, files), [
            "docs/demo-tool.md: uses the retired name 'old-tool'; use new tool (NAMING.yaml)",
            "docs/a.md: uses the retired name 'demo-tool'; use new demo (NAMING.yaml)",
        ])

    def test_git_prefilter_matches_unicode_folds_symlinks_nul_and_invalid_utf8(self):
        retired = (
            ("buzztail", "new-a", "rfcs/old.md"),
            ("sample-pkg", "new-b", "rfcs/old.md"),
            ("bundles.example.org", "new-c", "rfcs/old.md"),
            ("-legacy-pkg", "new-d", "rfcs/old.md"),
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            gone = "".join("  - " + json.dumps({"name": n, "instead": u, "kept_only_in": [k]}) + "\n"
                           for n, u, k in retired)
            (root / "NAMING.yaml").write_text(
                f"schema: naming-v1\nwords:\n  - {json.dumps({'word': 'docs', 'meaning': 'x'})}\nretired:\n{gone}",
                encoding="utf-8",
            )
            (root / "clean.txt").write_text("plain text\n", encoding="utf-8")
            (root / "target.txt").write_text("BUZZTAIL here\n", encoding="utf-8")
            (root / "nul.txt").write_bytes(b"head\x00buzztail\n")
            (root / "bad_utf8.txt").write_bytes(b"buzztail\xff\n")
            (root / "tr_upper.txt").write_text("buzzta\u0130l\n", encoding="utf-8")
            (root / "tr_lower.txt").write_text("buzzta\u0131l\n", encoding="utf-8")
            (root / "kelvin.txt").write_text("sample-p\u212ag\n", encoding="utf-8")
            (root / "longs.txt").write_text("bundle\u017f.example.org\n", encoding="utf-8")
            (root / "dash.txt").write_text("uses -LEGACY-PKG\n", encoding="utf-8")
            (root / "missing.txt").write_text("buzztail\n", encoding="utf-8")
            (root / "typechanged.txt").write_text("clean\n", encoding="utf-8")
            (root / "buzztail-name.txt").write_text("clean\n", encoding="utf-8")
            os.symlink("target.txt", root / "sym.txt")
            os.symlink("does-not-exist.txt", root / "dangling.txt")
            subprocess.run(["git", "init", "-q", str(root)], check=True)
            subprocess.run(["git", "-C", str(root), "config", "user.name", "Test"], check=True)
            subprocess.run(["git", "-C", str(root), "config", "user.email", "test@example.com"], check=True)
            subprocess.run(["git", "-C", str(root), "add", "."], check=True)
            subprocess.run(["git", "-C", str(root), "commit", "-qm", "init"], check=True)
            (root / "missing.txt").unlink()
            (root / "typechanged.txt").unlink()
            os.symlink("target.txt", root / "typechanged.txt")
            (root / "untracked.txt").write_text("buzztail\n", encoding="utf-8")
            tracked_files = naming.tracked(root)
            self.assertEqual(naming.check(root, tracked_files), [
                "buzztail-name.txt: uses the retired name 'buzztail'; use new-a (NAMING.yaml)",
                "nul.txt: uses the retired name 'buzztail'; use new-a (NAMING.yaml)",
                "sym.txt: uses the retired name 'buzztail'; use new-a (NAMING.yaml)",
                "target.txt: uses the retired name 'buzztail'; use new-a (NAMING.yaml)",
                "tr_lower.txt: uses the retired name 'buzztail'; use new-a (NAMING.yaml)",
                "tr_upper.txt: uses the retired name 'buzztail'; use new-a (NAMING.yaml)",
                "typechanged.txt: uses the retired name 'buzztail'; use new-a (NAMING.yaml)",
                "kelvin.txt: uses the retired name 'sample-pkg'; use new-b (NAMING.yaml)",
                "longs.txt: uses the retired name 'bundles.example.org'; use new-c (NAMING.yaml)",
                "dash.txt: uses the retired name '-legacy-pkg'; use new-d (NAMING.yaml)",
            ])
            # Untracked file passed explicitly to check() must bypass the git-grep fast path.
            self.assertEqual(naming.check(root, ["NAMING.yaml", "untracked.txt"]), [
                "untracked.txt: uses the retired name 'buzztail'; use new-a (NAMING.yaml)",
            ])

    def test_fold_only_retired_name_uses_exact_fallback(self):
        root, files = tree({"docs/a.md": "k\u0130\u017fs", "docs/b.md": "\u212aiss"},
                           retired=(("kiss", "plain", "rfcs/old.md"),))
        self.assertEqual(naming.check(root, files), [
            "docs/a.md: uses the retired name 'kiss'; use plain (NAMING.yaml)",
            "docs/b.md: uses the retired name 'kiss'; use plain (NAMING.yaml)",
        ])


if __name__ == "__main__":
    unittest.main()
