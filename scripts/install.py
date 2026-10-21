"""Link the project into Hermes, back up and configure one private Bale bot.

No token command-line argument. Read a protected env file or prompt via getpass.
This installer does not start services or send messages.
"""
import argparse
from datetime import datetime, timezone
from getpass import getpass
import os
from pathlib import Path
import shutil
import tempfile
import sys
sys.path.insert(0,str(Path.home()/".hermes/hermes-agent"))
try:
    import hermes_yaml as yaml
except ImportError:
    import yaml
from dotenv import dotenv_values


def atomic_write(path, content, mode=0o600):
    fd, tmp = tempfile.mkstemp(prefix=path.name+".", dir=path.parent)
    try:
        with os.fdopen(fd,"w") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(tmp,mode)
        os.replace(tmp,path)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)


def install(home, owner, token_source=None):
    if not owner.isascii() or not owner.isdigit() or int(owner)<=0:
        raise ValueError("Owner ID must be a positive numeric Bale ID")
    source=Path(__file__).resolve().parents[1]/"bale_gateway"
    dest=home/"plugins/bale-gateway"
    if dest.is_symlink() or dest.exists():
        if dest.resolve()!=source:
            raise ValueError(f"Existing plugin at {dest}; refusing to replace it")
    config_path, env_path = home/"config.yaml",home/".env"
    if config_path.is_symlink() or env_path.is_symlink():
        raise ValueError("Resolve symlinked Hermes config/env files before using this installer")
    config=yaml.safe_load(config_path.read_text()) if config_path.exists() else {}
    config=config or {}
    current=dotenv_values(env_path,interpolate=False) if env_path.exists() else {}
    if token_source:
        values=dotenv_values(token_source,interpolate=False)
        token=values.get("BALE_BOT_TOKEN") or values.get("TELEGRAM_BOT_TOKEN") or ""
    else:
        token=current.get("BALE_BOT_TOKEN") or getpass("Bale bot token: ")
    if not token or ":" not in token or not token.split(":",1)[0].isdigit() or any(c.isspace() for c in token) or any(c in token for c in "'\"\\"):
        raise ValueError("The supplied env file does not contain a valid-looking Bale bot token")
    config.setdefault("plugins",{}).setdefault("enabled",[])
    enabled=config["plugins"]["enabled"]
    if not isinstance(enabled,list): raise ValueError("plugins.enabled must be a list")
    if "bale-gateway" not in enabled: enabled.append("bale-gateway")
    disabled=config["plugins"].get("disabled",[])
    if isinstance(disabled,list) and "bale-gateway" in disabled: disabled.remove("bale-gateway")
    config.setdefault("platforms",{})["bale"]={
        "enabled":True,"allow_from":[owner],"allow_admin_from":[owner],
        "unauthorized_dm_behavior":"ignore","gateway_restart_notification":False,
        "home_channel":{"platform":"bale","chat_id":owner,"name":"Owner"},
    }
    lines=env_path.read_text().splitlines() if env_path.exists() else []
    import re
    pattern=re.compile(r"^\s*(?:export\s+)?(?:BALE_BOT_TOKEN|BALE_ALLOWED_USERS)\s*=")
    lines=[line for line in lines if not pattern.match(line)]
    env_text="\n".join(lines).rstrip()+f"\nBALE_BOT_TOKEN={token}\nBALE_ALLOWED_USERS={owner}\n"
    yaml_text=yaml.safe_dump(config,allow_unicode=True,sort_keys=False)
    home.mkdir(parents=True,exist_ok=True)
    backup=home/"backups"/("bale-gateway-install-"+datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ"))
    backup.mkdir(parents=True,mode=0o700)
    for p in [config_path,env_path]:
        if p.exists():
            target=backup/p.name
            shutil.copy2(p,target)
            target.chmod(0o600)
    dest.parent.mkdir(parents=True,exist_ok=True)
    created_link=not dest.exists()
    if created_link:dest.symlink_to(source,target_is_directory=True)
    try:
        atomic_write(env_path,env_text)
        atomic_write(config_path,yaml_text)
    except BaseException:
        for path in [config_path,env_path]:
            saved=backup/path.name
            if saved.exists(): atomic_write(path,saved.read_text())
            elif path.exists(): path.unlink()
        if created_link: dest.unlink(missing_ok=True)
        raise
    print(f"Plugin installed: {dest}")
    print(f"Backup: {backup}")
    print(f"Owner ID: {owner}")
    print("Gateway configured; service has not been started by this installer.")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hermes-home",type=Path,default=Path.home()/".hermes")
    parser.add_argument("--owner-id",required=True)
    parser.add_argument("--token-env-file",type=Path)
    args=parser.parse_args()
    install(args.hermes_home.resolve(),args.owner_id,args.token_env_file)
