#!/usr/bin/env python3
"""Gives every public theorem of the compiled files to a second kernel: nanoda, a checker for Lean's proofs that others wrote, in Rust.

  python3 scripts/second_kernel.py LEAN4EXPORT NANODA FILE.lean...

lean4export writes a theorem with all that it uses, down to the axioms; nanoda checks each of these declarations and allows no axiom
beyond the three below. Before that, nanoda must take a clean theorem and refuse three others, each for its own reason: one on an axiom
of its own, one with `sorry`, and one whose proof is wrong and was never given to Lean's kernel.
A theorem that is asked for and does not stand in the export is a failure too, tested in the same way: the exporter itself passes over it.

It does not reach a private theorem that no public one uses. What it does not say: that a statement means what a reader takes it to mean, or that the export is a true copy of the compiled file.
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


def theorems(export):
    """The names of the theorems in an export, by its own records: a name is the number of the name before it, and one part more."""
    names, found = {0: ""}, set()
    with open(export, encoding="utf-8") as lines:
        for line in lines:
            if '"in":' in line or '"thm":' in line:
                record = json.loads(line)
                if "in" in record:
                    part = record.get("str") or record["num"]
                    names[record["in"]] = f"{names[part['pre']]}.{part['str'] if 'str' in part else part['i']}".removeprefix(".")
                elif "thm" in record:
                    found.add(names[record["thm"]["name"]])
    return found


def second(tools, module, names, tmp, prefix=("lake", "env"), env=None):
    """(declarations that nanoda took, or 0; what it said)"""
    export, config = pathlib.Path(tmp, "export.ndjson"), pathlib.Path(tmp, "config.json")
    with open(export, "wb") as out:
        made = subprocess.run([*prefix, tools[0], module, "--", *names], cwd=ROOT, env=env, stdout=out, stderr=subprocess.PIPE, text=True)
    if made.returncode:
        return 0, f"lean4export: {made.stderr.strip()[-600:]}"
    # lean4export passes over a name that it does not find: it says so on stderr, ends with 0, and the export is short
    short = sorted({n.replace("«", "").replace("»", "") for n in names} - theorems(export))
    if short:
        return 0, f"the export has no theorem {', '.join(short)}\nlean4export: {made.stderr.strip()[-600:]}"
    config.write_text(json.dumps({
        "export_file_path": str(export), "use_stdin": False, "num_threads": os.cpu_count(), "permitted_axioms": THREE,
        "unpermitted_axiom_hard_error": True, "nat_extension": True, "string_extension": True,
        "pp_declars": [], "pp_to_stdout": True, "print_success_message": True}))
    said = run([tools[1], str(config)])
    words = (said.stdout + said.stderr).strip()
    took = re.search(r"^Checked (\d+) declarations with no (?:typechecker )?errors", words, re.M)
    return int(took.group(1)) if said.returncode == 0 and took else 0, words


def main(args):
    if len(args) < 3 or not all(f.endswith(".lean") for f in args[2:]):
        sys.exit(__doc__)
    tools, files, red = [os.path.abspath(a) for a in args[:2]], args[2:], 0
    with tempfile.TemporaryDirectory() as tmp:
        env = {**os.environ, "LEAN_PATH": tmp}
        for module, names, text, want in (
            ("Clean", ["clean"], "theorem clean (p : Prop) : p ∨ ¬p := Classical.em p\n", "declarations with no errors"),
            ("Axiom", ["uses"], "axiom bad : (1 : Nat) = 2\ntheorem uses : (1 : Nat) = 2 := bad\n", 'unpermitted axiom "bad"'),
            ("Quiet", ["quiet"], QUIET, 'unpermitted axiom "sorryAx"'),
            ("Forged", ["forged"], FORGED, "panicked at src/tc.rs:1006:71"),  # assert!(self.def_eq(u, v)) at the commit that lean.yml names
            ("Short", ["short", "missing"], "theorem short : (1 : Nat) = 1 := rfl\n", "the export has no theorem missing"),
        ):
            src = pathlib.Path(tmp, module + ".lean")
            src.write_text(text, encoding="utf-8")
            made = run(["lean", f"--root={tmp}", "-o", str(src.with_suffix(".olean")), str(src)], env)
            n, words = second(tools, module, names, tmp, (), env) if made.returncode == 0 else (0, "lean: " + made.stdout + made.stderr)
            lines = [w for w in words.splitlines() if w.strip()]
            at = next((i for i, w in enumerate(lines) if want in w), None)
            ok = at is not None and (n > 0) == (module == "Clean")
            red += not ok
            print(f"{'ok    ' if ok else 'FAIL  '}{module}: {'taken' if n else 'refused'}: {' '.join(lines[at:at + 2]) if ok else words[-600:]}")
        script = pathlib.Path(tmp, "names.lean")
        script.write_text(NAMES, encoding="utf-8")
        for f in files:
            module = f.removesuffix(".lean").replace("/", ".")
            listed = run(["lake", "env", "lean", "--run", str(script), module])
            names = listed.stdout.splitlines()
            n, words = second(tools, module, names, tmp) if listed.returncode == 0 and names else (0, "no theorem: " + listed.stdout + listed.stderr)
            red += not n
            print(f"{f}: nanoda takes {n} declarations, the {len(names)} public theorems of the file (with those that Lean made beside a definition) and all that they use, on the three axioms alone\n    these theorems stand in the export: {', '.join(names)}"
                  if n else f"PROBLEM: {f}: {words[-1500:]}")
    return 1 if red else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
