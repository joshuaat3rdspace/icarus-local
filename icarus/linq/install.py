"""Stage the reviewed local service. Does not sign up, grant consent or pair devices."""
import argparse
import hashlib
import os
from pathlib import Path
import plistlib
import re
import subprocess
import sys
import tempfile

HOME=Path.home()
ROOT=HOME/".local/share/icarus/linq"
PYTHON=ROOT.parent/"venv/bin/python"
SOURCE=Path(__file__).resolve().parent
LABEL="local.icarus.linq"
AGENT=HOME/"Library/LaunchAgents"/(LABEL+".plist")
LINK=HOME/".local/bin/icarus-text"
FILES=("inbox.py","provider.py","relay.mjs","relay_owner.py","service.py","transport.py","vault.py","worker.py",
       "actions.py","assistant.py","desktop.py","organizer.py","phone_mcp.py","phone_store.py",
       "project.py","research.py","review.py","suites.py","brain.py","natural.py",
       "requests_local.py","media_jobs.py","diagnostics.py","conversation.py","standby.py","thread_chat.py",
       "profile_policy.py","reading_context.py","briefing.py","report_followup.py",
       "agent_acp.py","agent_files.py","agent_session.py","agent_checks.py","agent_intent.py","intent_choice.py",
       "public_reference.py")
SHARED=("local_memory.py","web_proxy.py","connectors.py","ergo_mcp.py","mac_status.py","mac_checks.py",
        "storage_audit.py","linked_usage.py","download_summary.py",
        "maintenance.py","download_trash.py","cache_service.py","runtime.py","terminal.py","voice.py")


def check(condition):
    if not condition: raise RuntimeError("Unverified or conflicting installation. Existing files preserved.")


def put(dest,data,mode):
    with tempfile.NamedTemporaryFile(dir=dest.parent,delete=False) as f:
        f.write(data)
        os.fchmod(f.fileno(),mode)
    os.replace(f.name,dest)


def check_cli():
    """Probe the launcher actually used by the listener, before writing anything."""
    cli=HOME/".local/bin/icarus"
    target=cli.resolve(strict=True)
    for path in (cli.parent,target.parent,target):
        info=path.stat()
        check(info.st_uid==os.getuid() and not info.st_mode&0o022)
    check(target.is_file() and os.access(target,os.X_OK))
    for args,feature in [(["handoff","--help"],b"--discover"),(["--help"],b"thread")]:
        result=subprocess.run([str(cli),*args],timeout=15,stdin=subprocess.DEVNULL,
                capture_output=True,cwd=HOME,env=dict(HOME=str(HOME),LANG="en_US.UTF-8",
                PATH="/usr/bin:/bin",ICARUS_NO_MEMORY="1"))
        if result.returncode or feature not in result.stdout:
            raise RuntimeError("Update the local Icarus CLI from the same reviewed checkout first. "
                               "This bridge requires handoff --dialog --discover and thread.")


def install(suite_root=None):
    os.umask(0o077)
    check_cli()
    check(ROOT.resolve()==ROOT and ROOT.stat().st_uid==os.getuid() and not ROOT.stat().st_mode&0o077)
    check(PYTHON.is_file() and (ROOT/"client/node_modules/@linqapp/cli").is_dir())
    check(AGENT.parent.resolve()==AGENT.parent and LINK.parent.resolve()==LINK.parent)
    check(not AGENT.is_symlink() and not LINK.is_symlink())
    if AGENT.exists():
        check((ROOT/"launch.plist").is_file() and AGENT.read_bytes()==(ROOT/"launch.plist").read_bytes())
    if LINK.exists():
        check((ROOT/"launcher").is_file() and LINK.read_bytes()==(ROOT/"launcher").read_bytes())
    check(subprocess.run(["/bin/launchctl","print",f"gui/{os.getuid()}/{LABEL}"],
                         capture_output=True).returncode!=0)
    app=ROOT/"app"
    app.mkdir(exist_ok=True,mode=0o700)
    check(app.resolve()==app)
    manifest={}
    staged={}
    for f in FILES+SHARED:
        src=(SOURCE.parent if f in SHARED else SOURCE)/f
        check(src.is_file() and src.resolve()==src and not src.stat().st_mode&0o022)
        data=src.read_bytes()
        if f.endswith(".py"): compile(data,str(src),'exec')
        manifest[f]=hashlib.sha256(data).hexdigest()
        staged[f]=data
    sys.path.insert(0,str(SOURCE))
    import organizer
    if suite_root is not None:
        import suites
        # Local installer selection only. The approval cannot supply a path.
        class Root:
            def root(self,alias): return suite_root
        suites.propose(Root(),"icarus")
        put(ROOT/"suite-root",str(suite_root).encode(),0o600)
    organizer.prepare()
    with tempfile.TemporaryDirectory(dir=ROOT) as build:
        binary=Path(build)/"authorize"
        subprocess.run(["/usr/bin/swiftc",str(SOURCE/"authorize.swift"),"-o",str(binary)],
                       check=True, timeout=90)
        staged["authorize"]=binary.read_bytes()
        manifest["authorize"]=hashlib.sha256(staged["authorize"]).hexdigest()
    for f,data in staged.items():
        put(app/f,data,0o700 if f=="authorize" else 0o600)
    put(ROOT/"manifest",repr(manifest).encode(),0o600)
    launcher=b'''#!/bin/zsh -f
set -eu
umask 077
cd "$HOME/.local/share/icarus/linq"
exec /usr/bin/env -i HOME="$HOME" PATH=/usr/bin:/bin:/opt/homebrew/bin LANG=en_US.UTF-8 "$HOME/.local/share/icarus/venv/bin/python" -IB "$HOME/.local/share/icarus/linq/app/service.py" "$@"
'''
    job=plistlib.dumps(dict(Label=LABEL,ProgramArguments=[str(LINK),"serve"],WorkingDirectory=str(ROOT),
         RunAtLoad=True,KeepAlive=dict(SuccessfulExit=False),ThrottleInterval=60,ExitTimeOut=25,
         # Direct user requests need app-level scheduling while loading Muse.
         # Background scheduling can starve the model for minutes on a busy Mac.
         StandardOutPath="/dev/null",StandardErrorPath="/dev/null",Umask=63,ProcessType="Interactive"))
    put(ROOT/"launcher",launcher,0o700)
    put(LINK,launcher,0o700)
    put(ROOT/"launch.plist",job,0o600)
    put(AGENT,job,0o600)
    print("Installed icarus-text. Use start, status, check and pair.")


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--suite-root",type=Path,help="Use only the pinned, public Icarus test files here")
    parser.add_argument("--check-cli",action="store_true",help="Check CLI compatibility only")
    args=parser.parse_args()
    if args.check_cli:
        check_cli()
        print("Local CLI supports dialog, measurement discovery and thread.")
    else:
        install(args.suite_root)
