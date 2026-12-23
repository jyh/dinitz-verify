#!/usr/bin/env python3
"""Asks two questions of the compiled files that a green `lake build` does not answer.

1. On which axioms does each declaration rest, whether or not an audit names it? (scripts/axiom_walk.lean)
2. Does Lean's kernel take every declaration when it reads the compiled file again? (`leanchecker`, which comes with Lean.) It is
   the same kernel as the build's, not a second one; an option of a file can add a declaration that the build never gave to it.

  lake build && python3 scripts/check_compiled.py FILE.lean...      `--sorry NAME`: this one is meant to rest on `sorryAx`, and must
  python3 scripts/check_compiled.py --self-test                     small modules with one fault each; every fault must be found

What it does not see: an `example` (Lean stores none); a fault in the compiled files of mathlib or of Lean, which are believed;
and whether a statement says what a reader takes it to say.
"""
import json
import os
import pathlib
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
USUAL = "propext, Classical.choice, Quot.sound"


def run(args, env=None):
    return subprocess.run(args, cwd=ROOT, env=env, capture_output=True, text=True)


def check(files, meant=(), prefix=("lake", "env"), env=None):
    """The problems found in the compiled files of `files`; `meant` names the declarations that are to rest on `sorryAx`."""
    bad = []
    said = run([*prefix, "lean", "--run", "scripts/axiom_walk.lean", *files], env)
    if said.returncode:
        return [f"the walk for axioms did not run: {(said.stdout + said.stderr).strip()[-1500:]}"]
    walk = json.loads(said.stdout)
    if walk["modules"] != len(files) or not walk["constants"]:
        bad.append(f"the walk saw {walk['modules']} of {len(files)} files and {walk['constants']} declarations")
    if walk["missing"]:
        bad.append(f"the walk could not find {walk['missing'][:3]}")
    found = [(name, axiom) for axiom, resting in walk["axioms"].items() for name, _ in resting]
    bad += [f"{name} rests on {axiom}" for name, axiom in found if not (axiom == "sorryAx" and name in meant)]
    bad += [f"{name} is meant to rest on sorryAx and does not" for name in meant if (name, "sorryAx") not in found]
    modules = [f.removesuffix(".lean").replace("/", ".") for f in files]
    again = run([*prefix, "leanchecker", "-v", *modules], env)
    if again.returncode:
        bad.append(f"the kernel does not take every declaration again: {(again.stdout + again.stderr).strip()[-1500:]}")
    bad += [f"the kernel was not given {m} again" for m in modules if f"replaying {m}" not in again.stdout.splitlines()]
    if not bad:
        print(f"{', '.join(files)}: {walk['constants']} declarations; the kernel takes each one again; none rests on an axiom beyond {USUAL}"
              + (f", but for {', '.join(meant)}, which is meant to rest on sorryAx" if meant else ""))
    return bad


FORGED = ("import Lean\nopen Lean\nset_option debug.skipKernelTC true in\nrun_cmd Elab.Command.liftCoreM <| addDecl <| .thmDecl "
          "{ name := `forged, levelParams := [], type := mkConst ``False, value := mkConst ``True.intro }\n")
QUIET = "set_option warn.sorry false in\ntheorem quiet : (1 : Nat) = 2 := sorry\n"
ARMS = [  # name, text, meant, the problems that must be found and no other
    ("Clean", "theorem clean (p : Prop) : p ∨ ¬p := Classical.em p\n", (), []),
    ("Axiom", "axiom bad : (1 : Nat) = 2\n", (), ["bad rests on bad"]),
    ("Native", "theorem native : (10 : Nat) < 20 := by native_decide\n", (), ["native rests on native._", "native._"]),
    ("Quiet", QUIET, (), ["quiet rests on sorryAx"]),
    ("Meant", QUIET, ("quiet",), []),
    ("Spent", "theorem quiet : (1 : Nat) = 1 := rfl\n", ("quiet",), ["quiet is meant to rest on sorryAx and does not"]),
    ("Forged", FORGED, (), ["the kernel does not take every declaration again"]),
]


def self_test():
    red = 0
    with tempfile.TemporaryDirectory() as tmp:
        env = {**os.environ, "LEAN_PATH": tmp}
        for name, text, meant, want in ARMS:
            src = pathlib.Path(tmp, name + ".lean")
            src.write_text(text, encoding="utf-8")
            made = run(["lean", f"--root={tmp}", "-o", str(src.with_suffix(".olean")), str(src)], env)
            bad = check([name + ".lean"], meant, (), env) if made.returncode == 0 else [made.stdout + made.stderr]
            ok = len(bad) == len(want) and all(any(b.startswith(w) for b in bad) for w in want)
            red += not ok
            print(("ok    " if ok else "FAIL  ") + name + ("" if ok else f": {bad}"))
    print(f"self-test: {len(ARMS) - red} of {len(ARMS)}")
    return 1 if red else 0


def main(args):
    if args == ["--self-test"]:
        return self_test()
    files, meant = [], []
    while args:
        a = args.pop(0)
        if a == "--sorry" and args:
            meant.append(args.pop(0))
        elif a.endswith(".lean"):
            files.append(a)
        else:
            sys.exit(__doc__)
    if not files:
        sys.exit(__doc__)
    bad = check(files, meant)
    for b in bad:
        print(f"PROBLEM: {b}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
