#!/usr/bin/env python3
"""Gives every theorem of the compiled files to a second kernel: nanoda, a checker for Lean's proofs that others wrote, in Rust.

  python3 scripts/second_kernel.py LEAN4EXPORT NANODA FILE.lean...

lean4export writes a theorem with all that it uses, down to the axioms; nanoda checks each of these declarations and allows no axiom
beyond the three below. Before that, nanoda must take a clean theorem and refuse three others: one on an axiom of its own, one with
`sorry`, and one whose proof Lean's kernel was never given.

What it does not say: that a statement means what a reader takes it to mean, or that the export is a true copy of the compiled file.
"""
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile

from check_compiled import FORGED, QUIET, ROOT, run

THREE = ["propext", "Classical.choice", "Quot.sound"]
NAMES = """import Lean
open Lean
def main (mods : List String) : IO Unit := do
  initSearchPath (← findSysroot)
  let wanted := mods.toArray.map String.toName
  let env ← importModules (wanted.map fun m => { module := m }) {}
  for m in env.header.moduleNames, data in env.header.moduleData do
    if wanted.contains m then
      for c in data.constants do
        if c matches .thmInfo _ then
          unless c.name.isInternalDetail || isPrivateName c.name do IO.println c.name
"""


def second(tools, module, names, tmp, prefix=("lake", "env"), env=None):
    """(declarations that nanoda took, or 0; its last words)"""
    export, config = pathlib.Path(tmp, "export.ndjson"), pathlib.Path(tmp, "config.json")
    with open(export, "wb") as out:
        made = subprocess.run([*prefix, tools[0], module, "--", *names], cwd=ROOT, env=env, stdout=out, stderr=subprocess.PIPE, text=True)
    if made.returncode:
        return 0, f"lean4export: {made.stderr.strip()[-600:]}"
    config.write_text(json.dumps({
        "export_file_path": str(export), "use_stdin": False, "num_threads": os.cpu_count(), "permitted_axioms": THREE,
        "unpermitted_axiom_hard_error": True, "nat_extension": True, "string_extension": True,
        "pp_declars": [], "pp_to_stdout": True, "print_success_message": True}))
    said = run([tools[1], str(config)])
    words = (said.stdout + said.stderr).strip()
    took = re.search(r"^Checked (\d+) declarations with no (?:typechecker )?errors", words, re.M)
    return int(took.group(1)) if said.returncode == 0 and took else 0, words[-600:]


def main(args):
    if len(args) < 3 or not all(f.endswith(".lean") for f in args[2:]):
        sys.exit(__doc__)
    tools, files, red = [os.path.abspath(a) for a in args[:2]], args[2:], 0
    with tempfile.TemporaryDirectory() as tmp:
        env = {**os.environ, "LEAN_PATH": tmp}
        for module, name, text, taken in (("Clean", "clean", "theorem clean (p : Prop) : p ∨ ¬p := Classical.em p\n", True),
                                          ("Axiom", "uses", "axiom bad : (1 : Nat) = 2\ntheorem uses : (1 : Nat) = 2 := bad\n", False),
                                          ("Quiet", "quiet", QUIET, False), ("Forged", "forged", FORGED, False)):
            src = pathlib.Path(tmp, module + ".lean")
            src.write_text(text, encoding="utf-8")
            made = run(["lean", f"--root={tmp}", "-o", str(src.with_suffix(".olean")), str(src)], env)
            n, words = second(tools, module, [name], tmp, (), env) if made.returncode == 0 else (0, "lean: " + made.stdout + made.stderr)
            ok = (n > 0) == taken and not words.startswith(("lean: ", "lean4export: "))
            red += not ok
            print(f"{'ok    ' if ok else 'FAIL  '}{module}: {'taken' if n else 'refused'}: {words.splitlines()[-1][:200] if words else ''}")
        script = pathlib.Path(tmp, "names.lean")
        script.write_text(NAMES, encoding="utf-8")
        for f in files:
            module = f.removesuffix(".lean").replace("/", ".")
            listed = run(["lake", "env", "lean", "--run", str(script), module])
            names = listed.stdout.split()
            n, words = second(tools, module, names, tmp) if listed.returncode == 0 and names else (0, "no theorem: " + listed.stdout + listed.stderr)
            red += not n
            print(f"{f}: nanoda takes {n} declarations, the {len(names)} theorems of the file and all that they use, on the three axioms alone"
                  if n else f"PROBLEM: {f}: {words}")
    return 1 if red else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
