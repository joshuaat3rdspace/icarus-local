"""Cross-process local memory check with a temporary HOME and a real Glimmer session."""
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from runtime import ROOT, PYTHON, complete, running, environment


def main():
    with TemporaryDirectory() as tmp:
        home = Path(tmp).resolve()
        other = home / "other"
        other.mkdir()
        env = dict(environment(), HOME=str(home))
        env.pop("ICARUS_ACTIVE", None)
        def run(*args, where=home):
            return subprocess.run([PYTHON, "-IB", *args], cwd=where, env=env, check=True,
                                  capture_output=True, text=True, timeout=30).stdout
        def cli(*args):
            return run(ROOT / "icarus.py", "memory", *args)
        def fresh(where=home):
            return run("-c", "import sys;sys.path.insert(0,sys.argv[1]);import local_memory;print(local_memory.context())",
                       str(ROOT), where=where).strip()
        cli("remember", "My preferred sample fruit is kiwi.")
        uid = cli("list").split()[0]
        with running() as port:
            for fruit in ["kiwi", "papaya"]:
                if fruit != "kiwi":
                    cli("replace", uid, "My preferred sample fruit is papaya.")
                context = fresh()
                if fresh(other) or fruit not in context or (fruit == "papaya" and "kiwi" in context):
                    raise AssertionError("Scope or replacement failure")
                reply, _ = complete(port, [{"role":"system","content":"Answer preferences from notes." + context},
                                          {"role":"user","content":"What is my preferred sample fruit? Reply with one word."}])
                if fruit not in reply.get("content","").lower():
                    raise AssertionError("Model did not recall the current preference")
        cli("forget", uid)
        if fresh():
            raise AssertionError("Forgotten preference still present")
    print("PASS  Fresh processes recalled and corrected a preference, another folder stayed empty, removal verified.")


if __name__ == "__main__":
    main()
