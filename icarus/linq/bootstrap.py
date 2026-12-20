"""Install only the locked relay dependency, in a private working directory."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

HOME=Path.home()
ROOT=HOME/".local/share/icarus/linq"
SOURCE=Path(__file__).resolve().parent
NODE="/opt/homebrew/bin/node"
NPM="/opt/homebrew/bin/npm"
NAMES=("package.json","package-lock.json")


def require(test):
    if not test: raise ValueError("Check the base installation, tools, ownership or conflicting relay files.")


def verify(folder):
    require(folder.resolve()==folder and folder.stat().st_uid==os.getuid() and not folder.stat().st_mode & 0o077)
    for name in NAMES:
        path=folder/name
        require(path.resolve()==path and json.loads(path.read_bytes())==json.loads((SOURCE/"client"/name).read_bytes()))
    cli=folder/"node_modules/@linqapp/cli"
    require(cli.resolve()==cli and json.loads((cli/"package.json").read_bytes())["version"]=="2.8.1")
    digest=hashlib.sha256((cli/"dist/commands/webhooks/listen.js").read_bytes()).hexdigest()
    require(digest=="a6f95759ea450158b4bb132224ca0efb33f6b0673b2fa80e60a441bc70777e97")


def stage(root):
    os.umask(0o077)
    require(root.resolve()==root)
    root.mkdir(mode=0o700,exist_ok=True)
    require(root.stat().st_uid==os.getuid() and not root.stat().st_mode & 0o077)
    env={"PATH":"/opt/homebrew/bin:/usr/bin:/bin","LANG":"en_US.UTF-8","HOME":str(root)}
    for command,minimum in ((NODE,22),(NPM,10)):
        value=subprocess.check_output([command,"--version"],cwd=root,env=env,timeout=20,text=True)
        require(int(value.strip().lstrip("v").split(".")[0])>=minimum)
    (root/"cli-home").mkdir(mode=0o700,exist_ok=True)
    client=root/"client"
    if not os.path.lexists(client):
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            build=Path(tmp)/"build"
            build.mkdir(mode=0o700)
            env.update(HOME=tmp,NPM_CONFIG_USERCONFIG="/dev/null",NPM_CONFIG_GLOBALCONFIG=str(Path(tmp)/"global.npmrc"),
                       NPM_CONFIG_CACHE=str(Path(tmp)/"cache"),NPM_CONFIG_UPDATE_NOTIFIER="false")
            for name in NAMES:
                shutil.copyfile(SOURCE/"client"/name,build/name)
            lock=json.loads((build/"package-lock.json").read_bytes())
            require(all(not k or (value.get("resolved","").startswith("https://registry.npmjs.org/") and
                                  value.get("integrity","").startswith("sha512-"))
                        for k,value in lock["packages"].items()))
            subprocess.run([NPM,"ci","--omit=dev","--ignore-scripts","--no-fund","--no-audit",
                            "--registry=https://registry.npmjs.org"],check=True,cwd=build,env=env,timeout=300)
            verify(build)
            require(not os.path.lexists(client))
            build.rename(client)
    verify(client)


if __name__=="__main__":
    require((ROOT.parent/"venv/bin/python").exists() and (HOME/".local/bin/icarus").exists())
    stage(ROOT)
    print("Verified private Linq relay. No account, subscription or pairing created.")
