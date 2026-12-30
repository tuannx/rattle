# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""Tests for doctor, watch, and strength.

The compiler is the stand-in of test_build.py. For watch, a stand-in takes the place of the started
command and of the wait between two looks, so nothing here waits for a real clock. For strength, a
tiny script runs against temporary copies so the real subprocess path and checkout isolation are exercised.

Run: python3 -m unittest discover -s tests -v
"""

import json
import os
import shlex
import sys
import unittest
from unittest import mock

from test_build import POSIX, Base, write
from test_cargo_rattle import cargo_rattle


class Doctor(Base):
    def lines(self, out):
        return {line[8:18].strip(): (line[:7].strip(), line[20:]) for line in out.splitlines() if line[20:]}

    def test_all_is_well(self):
        folder = self.project()
        code, out, err = self.run_in(folder, "doctor", "--compiler", str(self.compiler))
        self.assertEqual(code, 0, err)
        found = self.lines(out)
        self.assertEqual(found["compiler"][0], "ok")
        self.assertIn(str(self.compiler), found["compiler"][1])
        self.assertEqual(found["project"], ("ok", str(folder / "Rattle.json")))
        self.assertEqual(found["bazel"][0], "note")
        self.assertIn("ready to build", out)
        self.assertEqual(self.fake.calls[-1][0][1:], ["--print", "compiler-path"])

    def test_no_compiler_is_a_problem_and_the_rest_is_still_said(self):
        code, out, _ = self.run_in(self.project(), "doctor")
        self.assertEqual(code, 1)
        found = self.lines(out)
        self.assertEqual(found["compiler"][0], "problem")
        self.assertIn("no Rattle compiler found", found["compiler"][1])
        self.assertEqual(found["project"][0], "ok")
        self.assertIn("1 problem\n", out)

    def test_a_compiler_that_does_not_start(self):
        self.fake.status, self.fake.say_err = 127, "libfoo.so: cannot open\n"
        code, out, _ = self.run_in(self.project(), "doctor", "--compiler", str(self.compiler))
        self.assertEqual(code, 1)
        self.assertIn("exit status: 127): libfoo.so: cannot open", self.lines(out)["compiler"][1])

    def test_a_broken_manifest(self):
        folder = self.project()
        write(folder / "Rattle.json", "{")
        code, out, _ = self.run_in(folder, "doctor", "--compiler", str(self.compiler))
        self.assertEqual(code, 1)
        self.assertEqual(self.lines(out)["project"][0], "problem")
        self.assertIn("is not valid JSON", self.lines(out)["project"][1])

    def test_no_project_is_only_a_note(self):
        code, out, _ = self.run_in(self.work, "doctor", "--compiler", str(self.compiler))
        self.assertEqual(code, 0, out)
        self.assertEqual(self.lines(out)["project"][0], "note")

    def test_a_compiler_in_the_project_is_not_started(self):
        folder = self.project()
        self.compiler.rename(folder / cargo_rattle.compiler_names()[1])
        code, out, _ = self.run_in(folder, "doctor")
        self.assertEqual(code, 1)
        self.assertIn("must not supply its own compiler", self.lines(out)["compiler"][1])
        self.assertEqual(self.fake.calls, [])


class Watched(Base):
    def names(self, root):
        return {os.path.relpath(p, root).replace(os.sep, "/") for p in cargo_rattle.watched_files(root)}

    def test_sources_count_and_output_does_not(self):
        folder = self.project()
        before = self.names(folder)
        self.assertLessEqual({"Rattle.json", "src/main.rt"}, before)
        write(folder / "target/debug/hello", "x")
        write(folder / ".git/HEAD", "x")
        self.assertEqual(self.names(folder), before)
        write(folder / "src/target/mod.rt", "x")  # a module may have that name
        self.assertEqual(self.names(folder), before | {"src/target/mod.rt"})

    @unittest.skipUnless(POSIX, "needs symbolic links")
    def test_no_link_is_followed(self):
        folder = self.project()
        before = self.names(folder)
        write(self.tmp / "else/a.rt", "x")
        (folder / "src/away").symlink_to(self.tmp / "else")
        (folder / "src/b.rt").symlink_to(self.tmp / "else/a.rt")
        self.assertEqual(self.names(folder), before)


class Watch(Base):
    def watch(self, folder, *argv, statuses=(), saves=()):
        """Run watch: each started command ends with the next of statuses, and each look at the
        files comes after the next of saves. When these run out, Ctrl+C is pressed."""
        ran, statuses, saves = [], list(statuses), list(saves)

        def start(command):
            ran.append(command)
            status = statuses.pop(0) if statuses else 0
            if callable(status):
                status()
                status = 0
            return status

        def wait(_seconds):
            if not saves:
                raise KeyboardInterrupt
            saves.pop(0)()

        with mock.patch.object(cargo_rattle, "_watch_run", start), \
                mock.patch.object(cargo_rattle.time, "sleep", wait):
            code, _, err = self.run_in(folder, "watch", *argv)
        return code, ran, err

    def test_a_save_starts_one_more_run(self):
        folder = self.project()
        save = lambda: write(folder / "src/main.rt", "fn main() { /* longer than it was */ }\n" * 9)
        nothing = lambda: None
        code, ran, _ = self.watch(folder, saves=[nothing, save, nothing, nothing])
        self.assertEqual(code, 130)
        self.assertEqual(ran, [["check"], ["check"]])

    def test_saves_that_go_on_start_one_run(self):
        folder = self.project()
        saves = [lambda n=n: write(folder / ("src/m%d.rt" % n), "x") for n in range(3)]
        _, ran, _ = self.watch(folder, saves=saves + [lambda: None])
        self.assertEqual(len(ran), 2)

    def test_a_file_saved_during_the_run_starts_another(self):
        folder = self.project()
        during = lambda: write(folder / "src/late.rt", "x")
        _, ran, _ = self.watch(folder, statuses=[during], saves=[lambda: None, lambda: None])
        self.assertEqual(len(ran), 2)

    def test_the_commands_run_in_order_until_one_fails(self):
        folder = self.project()
        _, ran, _ = self.watch(folder, "-x", "check", "-x", "test 'two words'")
        self.assertEqual(ran, [["check"], ["test", "two words"]])
        _, ran, err = self.watch(folder, "-x", "check", "-x", "test", statuses=[101])
        self.assertEqual(ran, [["check"]])
        self.assertIn("exit status: 101", err)

    def test_what_cannot_be_run_is_refused(self):
        folder = self.project()
        for text, why in (("watch", "another command"), ("", "needs a command"), ("test 'a", "cannot be read")):
            code, ran, err = self.watch(folder, "-x", text)
            self.assertNotEqual(code, 0)
            self.assertEqual(ran, [])
            self.assertIn(why, err)

    def test_outside_a_project(self):
        code, ran, err = self.watch(self.work)
        self.assertNotEqual(code, 0)
        self.assertEqual(ran, [])
        self.assertIn("could not find", err)


class Strength(Base):
    """Tests for `cargo rattle strength`."""

    def runner_cmd(self, script_body):
        """Write a fake runner script outside the project and return its `--command` string."""
        runner = self.tmp / "fake_runner.py"
        write(runner, script_body)
        return "%s %s" % (
            shlex.quote(sys.executable.replace("\\", "/")),
            shlex.quote(runner.as_posix()),
        )

    def test_mutants_cover_operators_and_skip_non_code_and_contracts(self):
        source = """\
// comment with a < b && c == d
/// doc comment with true + false
/* outer /* nested x > y */ still a - b */
#[cfg(feature = "a == b")]
#[attr(true)]
pub fn check<'a>(items: Vec<u8>, x: i32, y: i32) -> bool
    requires { x < 10 && y >= 0 }
    ensures { result == true }
{
    let s = "a < b && true";
    let r = r#"x == y + 1"#;
    let c = '<';
    let is_true = -1;
    let r#true = 0;
    let _u = r#true;
    let mut n = x;
    n += 1;
    let _p = n << 1;
    if x < y && x <= 10 || y > 0 && y >= 1 {
        return (x + y == 5) && (x - y != 0) && true && false;
    }
    is_true == 0
}
"""
        found = cargo_rattle.strength_mutants("src/lib.rt", source)
        pairs = [(m["before"], m["after"]) for m in found]
        self.assertEqual(
            pairs,
            [
                ("<", "<="),
                ("&&", "||"),
                ("<=", "<"),
                ("||", "&&"),
                (">", ">="),
                ("&&", "||"),
                (">=", ">"),
                ("+", "-"),
                ("==", "!="),
                ("&&", "||"),
                ("-", "+"),
                ("!=", "=="),
                ("&&", "||"),
                ("true", "false"),
                ("&&", "||"),
                ("false", "true"),
                ("==", "!="),
            ],
        )
        # Ensure line numbers point at the executable body lines, not contracts or comments.
        self.assertEqual(found[0]["line"], 19)
        self.assertEqual(found[-1]["line"], 22)

    def test_classifies_killed_survived_errored_and_keeps_tree_untouched(self):
        folder = self.project()
        lib = folder / "src/lib.rt"
        original = (
            "pub fn f(a: i32, b: i32) -> bool {\n"
            "    if a < b { return true; }\n"
            "    a == b\n"
            "}\n"
        )
        write(lib, original)
        before_entries = sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*"))
        cmd = self.runner_cmd(
            "from pathlib import Path\n"
            "import sys\n"
            "text = Path('src/lib.rt').read_text(encoding='utf-8')\n"
            "if 'a <= b' in text:\n"
            "    print('test f ... FAILED')\n"
            "    sys.exit(1)\n"
            "if 'a != b' in text:\n"
            "    print('error[E0308]: mismatched types', file=sys.stderr)\n"
            "    sys.exit(1)\n"
            "sys.exit(0)\n"
        )
        code, out, err = self.run_in(folder, "strength", str(lib), "--command", cmd, "--json")
        self.assertEqual(code, 1, err)
        data = json.loads(out)
        self.assertEqual(
            set(data.keys()),
            {"command", "mutants_found", "total", "killed", "survived", "errored", "score_pct", "survived_mutants"},
        )
        self.assertEqual(data["command"], cmd)
        self.assertEqual(data["mutants_found"], 3)
        self.assertEqual(data["total"], 3)
        self.assertEqual(data["killed"], 1)
        self.assertEqual(data["survived"], 1)
        self.assertEqual(data["errored"], 1)
        # Build error is excluded from valid mutants: 1 / (1 + 1) = 50.0%, never 66.7%.
        self.assertEqual(data["score_pct"], 50.0)
        self.assertEqual(len(data["survived_mutants"]), 1)
        survived = data["survived_mutants"][0]
        self.assertEqual(survived["file"], "src/lib.rt")
        self.assertEqual(survived["line"], 2)
        self.assertEqual(survived["before"], "true")
        self.assertEqual(survived["after"], "false")
        self.assertIn("src/lib.rt:2", survived["repro_hint"])
        self.assertIn(cmd, survived["repro_hint"])
        self.assertEqual(lib.read_text(encoding="utf-8"), original)
        self.assertEqual(sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*")), before_entries)

    def test_all_killed_exits_zero_and_all_errored_exits_nonzero(self):
        folder = self.project()
        lib = folder / "src/lib.rt"
        write(lib, "pub fn f(a: i32, b: i32) -> bool { a < b }\n")
        kill_cmd = self.runner_cmd(
            "from pathlib import Path\n"
            "import sys\n"
            "sys.exit(1 if 'a <= b' in Path('src/lib.rt').read_text(encoding='utf-8') else 0)\n"
        )
        code, out, err = self.run_in(folder, "strength", str(lib), "--command", kill_cmd, "--json")
        self.assertEqual(code, 0, err)
        data = json.loads(out)
        self.assertEqual((data["total"], data["killed"], data["survived"], data["errored"]), (1, 1, 0, 0))
        self.assertEqual(data["score_pct"], 100.0)
        self.assertEqual(data["survived_mutants"], [])

        err_cmd = self.runner_cmd(
            "from pathlib import Path\n"
            "import sys\n"
            "if 'a <= b' in Path('src/lib.rt').read_text(encoding='utf-8'):\n"
            "    print('syntax error: bad token', file=sys.stderr)\n"
            "    sys.exit(1)\n"
            "sys.exit(0)\n"
        )
        code, out, err = self.run_in(folder, "strength", str(lib), "--command", err_cmd, "--json")
        self.assertEqual(code, 1, err)
        data = json.loads(out)
        self.assertEqual((data["total"], data["killed"], data["survived"], data["errored"]), (1, 0, 0, 1))
        self.assertIsNone(data["score_pct"])

    def test_bazel_exit_classification_and_timeouts(self):
        self.assertEqual(cargo_rattle._strength_classify(["/usr/bin/bazel", "test", "//..."], 0, "", "")[0], "survived")
        self.assertEqual(cargo_rattle._strength_classify(["/usr/bin/bazel", "test", "//..."], 3, "", "")[0], "killed")
        self.assertEqual(cargo_rattle._strength_classify(["/usr/bin/bazel", "test", "//..."], 1, "", "")[0], "errored")
        self.assertEqual(cargo_rattle._strength_classify(["runner"], 1, "", "", timed_out=True)[0], "errored")
        self.assertEqual(cargo_rattle._strength_classify(["runner"], None, "", "", os_error="gone")[0], "errored")
        self.assertEqual(
            cargo_rattle._strength_classify(
                ["test_runner"], 1, 'test bad_input ... FAILED\nexpected Err("parse error")', ""
            )[0],
            "killed",
        )
        self.assertEqual(
            cargo_rattle._strength_classify(
                ["test_runner"], 1, 'assertion failed: left: "compilation failed"', ""
            )[0],
            "killed",
        )
        self.assertEqual(
            cargo_rattle._strength_classify(
                ["test_runner"], 1, "ERROR: Build did NOT complete successfully", ""
            )[0],
            "errored",
        )
        self.assertEqual(
            cargo_rattle._strength_classify(
                ["test_runner"], 1, "parse error: unexpected token", ""
            )[0],
            "errored",
        )

    def test_refuses_skipped_dir_targets_and_symlinked_ancestors(self):
        folder = self.project()
        gen = write(folder / "target/gen.rt", "pub fn g(x: i32) -> i32 { x + 1 }\n")
        ok_cmd = self.runner_cmd(
            "from pathlib import Path\n"
            "import sys\n"
            "sys.exit(1 if 'x - 1' in Path('src/target/mod.rt').read_text(encoding='utf-8') else 0)\n"
        )
        code, _, err = self.run_in(folder, "strength", str(gen), "--command", ok_cmd)
        self.assertEqual(code, 1)
        self.assertIn("skipped directory target", err)
        code, _, err = self.run_in(folder, "strength", str(folder / "target"), "--command", ok_cmd)
        self.assertEqual(code, 1)
        self.assertIn("skipped directory target", err)

        # A module directory named `target` below `src/` is still allowed.
        mod_file = write(folder / "src/target/mod.rt", "pub fn g(x: i32) -> i32 { x + 1 }\n")
        code, _, err = self.run_in(folder, "strength", str(mod_file), "--command", ok_cmd)
        self.assertEqual(code, 0, err)

        if POSIX:
            outside = self.tmp / "outside_dir"
            secret = write(outside / "secret.rt", "pub fn s(x: i32) -> i32 { x + 1 }\n")
            linked = folder / "linked_src"
            linked.symlink_to(outside)
            code, _, err = self.run_in(folder, "strength", str(linked / "secret.rt"), "--command", ok_cmd)
            self.assertEqual(code, 1)
            self.assertIn("symbolic link", err)
            code, _, err = self.run_in(folder, "strength", str(linked), "--command", ok_cmd)
            self.assertEqual(code, 1)
            self.assertIn("symbolic link", err)

            standalone_link = self.work / "standalone_link"
            standalone_link.symlink_to(outside)
            code, _, err = self.run_in(self.work, "strength", str(standalone_link / "secret.rt"), "--command", ok_cmd)
            self.assertEqual(code, 1)
            self.assertIn("symbolic link", err)
            self.assertEqual(secret.read_text(encoding="utf-8"), "pub fn s(x: i32) -> i32 { x + 1 }\n")

    def test_baseline_failure_stops_without_mutating(self):
        folder = self.project()
        write(folder / "src/lib.rt", "pub fn f(x: i32) -> i32 { x + 1 }\n")
        log = self.tmp / "calls.log"
        cmd = self.runner_cmd(
            "from pathlib import Path\n"
            "import sys\n"
            f"with open({log.as_posix()!r}, 'a', encoding='utf-8') as f:\n"
            "    f.write(Path('src/lib.rt').read_text(encoding='utf-8'))\n"
            "print('baseline broken', file=sys.stderr)\n"
            "sys.exit(1)\n"
        )
        code, _, err = self.run_in(folder, "strength", str(folder), "--command", cmd)
        self.assertEqual(code, 1)
        self.assertIn("baseline command failed", err)
        self.assertEqual(log.read_text(encoding="utf-8").count("pub fn f"), 1)

    def test_fail_closed_on_missing_runner_empty_target_and_bad_flags(self):
        empty = self.work / "empty_dir"
        empty.mkdir()
        code, _, err = self.run_in(empty, "strength", str(empty))
        self.assertEqual(code, 1)
        self.assertIn("no .rt files found", err)

        folder = self.project()
        write(folder / "src/main.rt", "// nothing to mutate\npub fn id<T>(x: T) -> T { x }\n")
        cmd = self.runner_cmd("import sys\nsys.exit(0)\n")
        code, _, err = self.run_in(folder, "strength", str(folder), "--command", cmd)
        self.assertEqual(code, 1)
        self.assertIn("no mutation sites found", err)

        write(folder / "src/main.rt", "pub fn f(x: i32) -> i32 { x + 1 }\n")
        code, _, err = self.run_in(folder, "strength", str(folder))
        self.assertEqual(code, 1)
        self.assertIn("not on PATH", err)

        code, _, err = self.run_in(folder, "strength", str(folder), "--command", str(self.tmp / "missing_runner"))
        self.assertEqual(code, 1)
        self.assertIn("runner not found", err)

        code, _, err = self.run_in(folder, "strength", str(self.tmp / "does_not_exist.rt"), "--command", cmd)
        self.assertEqual(code, 1)
        self.assertIn("no such file or folder", err)

        code, _, err = self.run_in(folder, "strength", str(folder), "--command", cmd, "--max-mutants", "0")
        self.assertEqual(code, 1)
        self.assertIn("--max-mutants", err)

        code, _, err = self.run_in(folder, "strength", str(folder), "--command", cmd, "--timeout", "0")
        self.assertEqual(code, 1)
        self.assertIn("--timeout", err)

    def test_text_output_max_mutants_and_no_symlinks_copied(self):
        folder = self.project()
        write(folder / "src/lib.rt", "pub fn f(a: i32, b: i32) -> bool { a < b && true }\n")
        if POSIX:
            secret = self.tmp / "outside.txt"
            write(secret, "outside")
            (folder / "src/link.rt").symlink_to(secret)
            link_target = folder / "src/link.rt"
            code, _, err = self.run_in(folder, "strength", str(link_target), "--command", self.runner_cmd("import sys\nsys.exit(0)\n"))
            self.assertEqual(code, 1)
            self.assertIn("symbolic link", err)
        cmd = self.runner_cmd(
            "from pathlib import Path\n"
            "import sys\n"
            "assert not Path('src/link.rt').exists(), 'symlink was copied'\n"
            "sys.exit(0)\n"
        )
        code, out, err = self.run_in(folder, "strength", str(folder), "--command", cmd, "--max-mutants", "1")
        self.assertEqual(code, 1, err)
        self.assertIn("Strength: 0 killed, 1 survived, 0 errored of 1", out)
        self.assertIn("Survived:", out)
        self.assertIn("src/lib.rt:1  < -> <=", out)


if __name__ == "__main__":
    unittest.main()
