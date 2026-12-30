#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Times the code that a Rattle compiler makes for a few small programs, and compares it with a baseline.

    bench.py PACKAGE [--target NAME] [--samples N] [--save FILE] [--baseline FILE] [--threshold PERCENT]
             [WORKLOAD...]

PACKAGE is a folder with `rattle` (the compiler) and `std/` (the library, built), as stack/rattle.sh
takes it. Every program is built with `--unproved -O3`, so nothing here is a theorem. README.md says what
the workloads are, how a sample is taken and how to update the baseline.

The exit status is 0 if nothing is slower, 1 if a workload is, and 2 if there is no measurement: a build
failed, a checksum is wrong, or the arguments are.
"""

import argparse
import ast
import hashlib
import json
import math
import os
import platform
import random
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from statistics import mean, quantiles, stdev

HERE = Path(__file__).resolve().parent
RATTLE = HERE.parents[1]
FLAGS = ["--unproved", "-O3"]
LIBRARIES = ["core", "os", "access", "heap", "global", "alloc", "std"]
FORMAT = 1
SECONDS_BUILDING = 1200
SECONDS_RUNNING = 120
PERF_EVENTS = ("instructions:u", "branches:u", "branch-misses:u")
PERF_KEYS = {
    "instructions:u": "instructions",
    "branches:u": "branches",
    "branch-misses:u": "branch_misses",
}

# name: the source, the turns of one sample, the operations of one turn, the checksum of that many turns,
# the features of the program, and the crates that it uses besides `std`. The checksum of `zlib`
# is computed by test_bench.py too.
WORKLOADS = {
    "router": ("router.rt", 400_000, 1, 14597251327917467792, [], []),
    "router_small": ("router.rt", 400_000, 1, 14597251327917467792, ["small"], []),
    "scalar": ("scalar.rt", 10_000, 4096, 12575466579338276790, [], []),
    "matmul": ("matmul.rt", 200, 48 ** 3, 16251658284488943515, [], []),
    "zlib": ("zlib.rt", 20, 65536, 13926794914936839339, [], ["//examples/zlib/zip:zip"]),
}


class Failed(Exception):
    """There is no measurement."""


def source_sha256(name):
    """SHA-256 hex digest of the workload source file."""
    return hashlib.sha256((HERE / WORKLOADS[name][0]).read_bytes()).hexdigest()


def parse_text_size(output):
    """Extract the `.text` byte count from Berkeley `size` output, or None."""
    lines = [line.strip() for line in output.splitlines() if line.strip()]
    if len(lines) < 2:
        return None
    parts = lines[1].split()
    if parts and parts[0].isascii() and parts[0].isdigit():
        return int(parts[0])
    return None


def binary_sizes(program):
    """Return total file bytes and optional `.text` bytes for a compiled binary."""
    info = {"size_bytes": Path(program).stat().st_size}
    size_bin = shutil.which("size")
    if size_bin:
        try:
            done = subprocess.run([size_bin, str(program)], capture_output=True, text=True,
                                  encoding="utf-8", errors="replace", timeout=15, stdin=subprocess.DEVNULL)
            if done.returncode == 0:
                text_bytes = parse_text_size(done.stdout)
                if text_bytes is not None:
                    info["text_bytes"] = text_bytes
        except (OSError, subprocess.TimeoutExpired):
            pass
    return info


def label_of(text, package):
    """A label of a BUILD.bazel file in full: //package:name."""
    if text.startswith(":"):
        return "//%s%s" % (package, text)
    return text if ":" in text else "%s:%s" % (text, text.rpartition("/")[2])


# //examples/zlib:codec is an alias that a flag of Bazel sets. This is its default.
ALIASES = {"//examples/zlib:codec": "//examples/zlib/variants/faster:codec"}


def crate_deps(label):
    """The labels that the rattle_library `label` needs, from its BUILD.bazel (Starlark is read as Python)."""
    package, _, name = label[2:].partition(":")
    file = RATTLE / package / "BUILD.bazel"
    for node in ast.walk(ast.parse(file.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "rattle_library":
            words = {it.arg: it.value for it in node.keywords}
            if ast.literal_eval(words["name"]) == name:
                deps = [label_of(it, package) for it in ast.literal_eval(words["deps"])]
                return [ALIASES.get(it, it) for it in deps if it != "//library/std:std"]
    raise Failed("%s has no rattle_library named %s" % (file, name))


def crate_order(labels):
    """`labels` and every crate below them, the ones that others need first."""
    order = []

    def visit(label):
        if label not in order:
            for dep in crate_deps(label):
                visit(dep)
            order.append(label)

    for label in labels:
        visit(label)
    return order


def build_command(package, name, output, target=None):
    source, _, _, _, features, uses = WORKLOADS[name]
    command = [str(package / "rattle"), "build", *FLAGS, "--crate-name", name, "--output", str(output)]
    if target:
        command += ["--target", target]
    for feature in features:
        command += ["--feature", "%s/%s" % (name, feature)]
    command += ["--library-crates", ",".join(LIBRARIES)]
    command += ["%s=%s" % (it, package / "std" / (it + ".rti")) for it in LIBRARIES]
    for label in crate_order(uses):
        folder, _, crate = label[2:].partition(":")
        below = [it.rpartition(":")[2] for it in crate_deps(label)]
        command.append("%s=%s" % (crate, ",".join(
            [str(RATTLE / folder / "src" / "lib.rt"), "core", "alloc", "std", *below])))
    direct = [it.rpartition(":")[2] for it in uses]
    command.append("%s=%s" % (name, ",".join([str(HERE / source), "core", "std", *direct])))
    return command


def run(command, seconds, what):
    try:
        done = subprocess.run(command, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=seconds, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise Failed("%s: %s" % (what, e))
    if done.returncode != 0:
        raise Failed("%s ended with status %d\n%s" % (what, done.returncode,
                                                      (done.stdout + done.stderr)[-4000:]))
    return done.stdout


def run_with_rusage(command, seconds, what):
    """Run a command and return `(stdout, max_rss_kb)` using `os.wait4` when available."""
    if not hasattr(os, "wait4"):
        return run(command, seconds, what), None
    with tempfile.TemporaryFile() as out_f, tempfile.TemporaryFile() as err_f:
        try:
            proc = subprocess.Popen(command, stdout=out_f, stderr=err_f, stdin=subprocess.DEVNULL)
        except OSError as e:
            raise Failed("%s: %s" % (what, e))
        deadline = time.monotonic() + seconds
        while True:
            pid, status, rusage = os.wait4(proc.pid, os.WNOHANG)
            if pid != 0:
                break
            if time.monotonic() >= deadline:
                proc.kill()
                _, status, _ = os.wait4(proc.pid, 0)
                proc.returncode = os.waitstatus_to_exitcode(status)
                raise Failed("%s: timed out after %ds" % (what, seconds))
            time.sleep(0.002)
        returncode = os.waitstatus_to_exitcode(status)
        proc.returncode = returncode
        out_f.seek(0)
        err_f.seek(0)
        stdout = out_f.read().decode("utf-8", errors="replace")
        stderr = err_f.read().decode("utf-8", errors="replace")
    if returncode != 0:
        raise Failed("%s ended with status %d\n%s" % (what, returncode, (stdout + stderr)[-4000:]))
    rss = rusage.ru_maxrss
    rss_kb = rss // 1024 if sys.platform == "darwin" else rss
    return stdout, rss_kb


def parse_perf_stat(stderr):
    """Parse `perf stat -x,` output into `{counter_key: int}` (omits unsupported counters)."""
    counts = {}
    for line in stderr.splitlines():
        parts = [part.strip() for part in line.split(",")]
        if len(parts) < 3:
            continue
        value, _, event = parts[0], parts[1], parts[2]
        key = PERF_KEYS.get(event)
        if not key:
            continue
        if value.isascii() and value.isdigit():
            counts[key] = int(value)
    return counts


def sample_perf(program, name):
    """Collect optional hardware counters separately from wall timing; never fake a pass."""
    perf_bin = shutil.which("perf")
    if not perf_bin:
        return None, "perf not found"
    _, turns, _, expected, _, _ = WORKLOADS[name]
    cmd = [perf_bin, "stat", "-x,", "-e", ",".join(PERF_EVENTS), "--", str(program), str(turns)]
    try:
        done = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=SECONDS_RUNNING, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired) as e:
        return None, str(e)
    if done.returncode != 0:
        detail = (done.stderr.strip().splitlines() or ["exit %d" % done.returncode])[-1]
        return None, detail[:160]
    words = done.stdout.split()
    if len(words) != 2 or not all(it.isascii() and it.isdigit() for it in words):
        raise Failed("%s printed %r under perf, and not its time and checksum" % (name, " ".join(words)[:200]))
    if int(words[1]) != expected:
        raise Failed("%s gave the checksum %s under perf, and not %d" % (name, words[1], expected))
    counts = parse_perf_stat(done.stderr)
    if not counts:
        return None, "no supported perf counters"
    return counts, None


def sample(program, name, with_rusage=False):
    """The nanoseconds per operation of one run, whose checksum has to be right."""
    _, turns, operations, expected, _, _ = WORKLOADS[name]
    if with_rusage:
        stdout, rss_kb = run_with_rusage([str(program), str(turns)], SECONDS_RUNNING, name)
    else:
        stdout, rss_kb = run([str(program), str(turns)], SECONDS_RUNNING, name), None
    words = stdout.split()
    if len(words) != 2 or not all(it.isascii() and it.isdigit() for it in words):
        raise Failed("%s printed %r, and not its time and checksum" % (name, " ".join(words)[:200]))
    if int(words[1]) != expected:
        raise Failed("%s gave the checksum %s, and not %d: the program is compiled wrongly, or it was "
                     "changed" % (name, words[1], expected))
    ns_per_op = int(words[0]) / (turns * operations)
    return (ns_per_op, rss_kb) if with_rusage else ns_per_op


def measure(programs, samples, seed, collect_rusage=False):
    """{name: [ns per operation]} (and optional `{name: max_rss_kb}` when `collect_rusage=True`).
    The first round is thrown away, and each has an order of its own, so that what the machine does
    for a while falls on every workload."""
    chance = random.Random(seed)
    times = {name: [] for name in programs}
    peak_rss = {name: None for name in programs}
    for turn in range(samples + 1):
        order = sorted(programs)
        chance.shuffle(order)
        for name in order:
            got = sample(programs[name], name, with_rusage=True) if collect_rusage else (sample(programs[name], name), None)
            value, rss_kb = got
            if turn > 0:
                times[name].append(value)
                if rss_kb is not None and (peak_rss[name] is None or rss_kb > peak_rss[name]):
                    peak_rss[name] = rss_kb
    return (times, peak_rss) if collect_rusage else times


def summary(times):
    ordered = sorted(times)
    low, middle, high = quantiles(ordered, n=4, method="inclusive")
    p95_idx = min(len(ordered) - 1, math.ceil(0.95 * len(ordered)) - 1)
    avg = mean(ordered)
    cv = (stdev(ordered) / avg * 100.0) if (len(ordered) >= 2 and avg > 0) else 0.0
    return {
        "median": round(middle, 4),
        "low": round(low, 4),
        "high": round(high, 4),
        "min": round(ordered[0], 4),
        "p95": round(ordered[p95_idx], 4),
        "cv_pct": round(cv, 4),
    }


def compare(new, old, threshold):
    """What `new` is beside `old`, two summaries. A change counts if the median moved by more than
    `threshold` percent and the middle halves of the samples are apart; a move of the median alone is
    inconclusive."""
    change = (new["median"] / old["median"] - 1) * 100
    if abs(change) <= threshold:
        return change, "same"
    if change > 0:
        return change, "slower" if new["low"] > old["high"] else "inconclusive"
    return change, "faster" if new["high"] < old["low"] else "inconclusive"


def processor():
    """The processor's name, which decides whether two results may be compared."""
    try:
        if sys.platform == "darwin":
            return subprocess.run(["sysctl", "-n", "machdep.cpu.brand_string"], capture_output=True,
                                  text=True, check=True).stdout.strip()
        for line in Path("/proc/cpuinfo").read_text(encoding="utf-8").splitlines():
            if line.startswith("model name"):
                return line.partition(":")[2].strip()
    except (OSError, subprocess.CalledProcessError):
        pass
    return platform.processor() or platform.machine()


def read_baseline(file):
    try:
        data = json.loads(Path(file).read_text(encoding="utf-8"))
        good = data["format"] == FORMAT and type(data["machine"]) is str and all(
            0 < it["low"] <= it["median"] <= it["high"] for it in data["workloads"].values())
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        raise Failed("%s is not a baseline: %s" % (file, e))
    if not good:
        raise Failed("%s is not a baseline of format %d" % (file, FORMAT))
    return data


def _fmt_opt_int(value):
    """Format an optional integer for Markdown output, or `n/a` when absent."""
    return str(value) if value is not None else "n/a"


def report(result, baseline, threshold):
    """The table, in Markdown, and the workloads that are slower."""
    lines = ["Machine: %s, %s. Compiler: %s. Flags: `%s`. %d samples." % (
        result["machine"], result["system"], result["compiler"], " ".join(result["flags"]),
        result["samples"]), ""]
    slower = []
    same_machine = baseline is not None and all(
        baseline.get(key) == result[key] for key in ("machine", "system", "flags"))
    if baseline is not None and not same_machine:
        lines += ["The baseline is of another machine or other flags (%s, %s, `%s`), so nothing is compared."
                  % (baseline["machine"], baseline.get("system"), " ".join(baseline.get("flags") or [])), ""]
    lines += ["| Workload | ns per operation | Middle half | p95 | CV% | Baseline | Change |",
              "|---|---:|---|---:|---:|---:|---|"]
    for name, new in result["workloads"].items():
        old = baseline["workloads"].get(name) if same_machine else None
        p95 = "%.3f" % new["p95"] if "p95" in new else "n/a"
        cv = "%.1f%%" % new["cv_pct"] if "cv_pct" in new else "n/a"
        cells = ["", "not compared"]
        if old:
            old_sha = old.get("source_sha256")
            new_sha = new.get("source_sha256")
            if old_sha and new_sha and old_sha != new_sha:
                cells = ["%.3f" % old["median"], "workload changed, not compared"]
            else:
                change, verdict = compare(new, old, threshold)
                cells = ["%.3f" % old["median"], "%+.1f%%, %s" % (change, verdict)]
                if verdict == "slower":
                    slower.append(name)
        lines.append("| %s | %.3f | %.3f to %.3f | %s | %s | %s | %s |" % (
            name, new["median"], new["low"], new["high"], p95, cv, *cells))
    has_extra = any(
        any(k in data for k in ("size_bytes", "text_bytes", "max_rss_kb", "instructions", "branches", "branch_misses"))
        for data in result["workloads"].values())
    if has_extra:
        lines += ["", "| Workload | Binary (B) | .text (B) | Peak RSS (KiB) | Instructions | Branches | Branch misses |",
                  "|---|---:|---:|---:|---:|---:|---:|"]
        for name, data in result["workloads"].items():
            lines.append("| %s | %s | %s | %s | %s | %s | %s |" % (
                name,
                _fmt_opt_int(data.get("size_bytes")),
                _fmt_opt_int(data.get("text_bytes")),
                _fmt_opt_int(data.get("max_rss_kb")),
                _fmt_opt_int(data.get("instructions")),
                _fmt_opt_int(data.get("branches")),
                _fmt_opt_int(data.get("branch_misses")),
            ))
    if result.get("perf_skipped"):
        lines += ["", "perf: [SKIP] %s" % result["perf_skipped"]]
    return "\n".join(lines), slower


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("package", type=Path, help="the folder with `rattle` and `std/`")
    parser.add_argument("workload", nargs="*", help="the workloads to run (default: all)")
    parser.add_argument("--target", help="the compiler's --target, if its default is another system")
    parser.add_argument("--compiler", default="not named", help="what to call the compiler in the "
                        "result, such as its commit")
    parser.add_argument("--samples", type=int, default=25, help="samples per workload (default: 25)")
    parser.add_argument("--threshold", type=float, default=10.0, help="the percentage that the median "
                        "may move (default: 10)")
    parser.add_argument("--baseline", type=Path, help="a result to compare with")
    parser.add_argument("--save", type=Path, help="write the result to this file")
    parser.add_argument("--seed", type=int, default=1, help="of the order of the runs (default: 1)")
    parser.add_argument("--perf", action="store_true", help="also collect optional `perf stat` user "
                        "counters (`[SKIP]` if unavailable or blocked)")
    args = parser.parse_args(argv)
    names = args.workload or list(WORKLOADS)
    unknown = sorted(set(names) - set(WORKLOADS))
    if unknown:
        parser.error("no workload %s; there are %s" % (", ".join(unknown), ", ".join(WORKLOADS)))
    if args.samples < 5:
        parser.error("--samples has to be 5 or more")
    if not 0 < args.threshold:
        parser.error("--threshold has to be more than 0")
    perf_skipped = None
    try:
        package = args.package.resolve()
        for file in ("rattle", "std/std.rti"):
            if not (package / file).is_file():
                raise Failed("%s has no %s" % (package, file))
        baseline = read_baseline(args.baseline) if args.baseline else None
        with tempfile.TemporaryDirectory() as folder:
            programs = {}
            sizes = {}
            for name in dict.fromkeys(names):
                programs[name] = Path(folder) / name
                run(build_command(package, name, programs[name], args.target), SECONDS_BUILDING,
                    "the build of %s" % name)
                sizes[name] = binary_sizes(programs[name])
            times, peak_rss = measure(programs, args.samples, args.seed, collect_rusage=True)
            perf_counts = {}
            if args.perf:
                for name in programs:
                    counts, skip_reason = sample_perf(programs[name], name)
                    if skip_reason is not None:
                        perf_skipped = skip_reason
                        print("bench: [SKIP] perf stat: %s" % skip_reason, file=sys.stderr)
                        break
                    perf_counts[name] = counts
    except Failed as e:
        print("bench: %s" % e, file=sys.stderr)
        return 2
    workloads = {}
    for name in times:
        entry = summary(times[name])
        entry["source_sha256"] = source_sha256(name)
        entry.update(sizes[name])
        if peak_rss.get(name) is not None:
            entry["max_rss_kb"] = peak_rss[name]
        if name in perf_counts:
            entry.update(perf_counts[name])
        workloads[name] = entry
    result = {
        "format": FORMAT, "machine": processor(), "system": "%s %s" % (platform.system(), platform.machine()),
        "compiler": args.compiler, "flags": FLAGS, "samples": args.samples,
        "workloads": workloads}
    if perf_skipped is not None:
        result["perf_skipped"] = perf_skipped
    text, slower = report(result, baseline, args.threshold)
    print(text)
    if args.save:
        args.save.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8", newline="\n")
    if slower:
        print("bench: slower than the baseline: %s" % ", ".join(slower), file=sys.stderr)
    return 1 if slower else 0


if __name__ == "__main__":
    sys.exit(main())
