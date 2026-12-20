"""Interactive one-time setup for an individual Linq shared line on macOS.

Use the installed Icarus venv with -IB in a private Terminal. The HTTPS flow
mirrors @linqapp/cli 2.8.1 dist/lib/auth-flow.js, dist/commands/init.js and
dist/commands/contacts/add.js. No CLI profile, token output or clipboard copy.
"""
import getpass
import hmac
import http.client
import json
import os
from pathlib import Path
import re
import secrets
import ssl
import sys
import warnings

import certifi

sys.path.insert(0,str(Path(__file__).resolve().parent))
import provider
import vault


_ACCOUNT = "/cli/account-info"
_OTP = "/cli/send-otp"
_VERIFY = "/cli/verify-code"
_CREATE = "/cli/signup"
_ADD = "/cli/contacts/add"
_PHONE = re.compile(r"\+[1-9][0-9]{6,14}")
_ID = re.compile(r"[a-zA-Z0-9_-]{1,128}")
_TOKEN = re.compile(r"[!-~]{12,4096}")
_EMAIL = re.compile(r"[A-Za-z0-9._%+'-]{1,64}@[a-zA-Z0-9-]+(?:\.[a-zA-Z0-9-]+)+")
_LIMIT = 65536


class SetupError(Exception):
    """Only static, locally defined guidance goes to the terminal."""


def _need(ok,message="Linq could not confirm the required account configuration."):
    if not ok:
        raise SetupError(message)


def _hidden(prompt):
    # Never allow getpass to silently fall back to echoed stdin.
    with warnings.catch_warnings():
        warnings.simplefilter("error",getpass.GetPassWarning)
        return getpass.getpass(prompt+" (hidden) ").strip()


def _api(route,body=None,*,token=None):
    """A fixed-origin, bounded request with redirects, telemetry and retries disabled."""
    _need(route in {_ACCOUNT,_OTP,_VERIFY,_CREATE,_ADD})
    _need((route in {_ACCOUNT,_ADD}) == (token is not None))
    _need((route == _ACCOUNT) == (body is None))
    headers={"Content-Type":"application/json","Accept":"application/json"}
    if token is not None:
        _need(type(token) is str and _TOKEN.fullmatch(token))
        headers["Authorization"]="Bearer "+token
    data=json.dumps(body,separators=(",",":")).encode() if body is not None else None
    ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.load_verify_locations(cafile=certifi.where())
    connection=http.client.HTTPSConnection(provider._CONTACTS,context=ctx,timeout=20)
    try:
        connection.set_debuglevel(0)
        connection.request("GET" if body is None else "POST",route,body=data,headers=headers)
        response=connection.getresponse()
        _need(response.status in ((200,) if body is None else (200,201)),
              "Linq declined the request. Check your account or verification code before retrying.")
        raw=response.read(_LIMIT+1)
        _need(0<len(raw)<=_LIMIT)
        return provider._decode(raw)
    finally:
        connection.close()


def _new():
    email=_hidden("Email for a new Linq account").lower()
    name=_hidden("Name for Linq")
    _need(len(email)<=254 and _EMAIL.fullmatch(email) and 1<=len(name)<=100 and name.isprintable(),
          "Use a valid email and name.")
    _need(input("Type CREATE to request a signup email and enroll a new shared line ").strip()=="CREATE",
          "Setup cancelled.")
    session=_api(_OTP,{"email":email}).get("sessionId")
    _need(type(session) is str and 1<=len(session)<=1024 and session.isprintable())
    code=_hidden("Six-digit code from Linq")
    _need(re.fullmatch(r"[0-9]{6}",code),"Use the six-digit code from Linq.")
    verified=_api(_VERIFY,{"sessionId":session,"code":code})
    _need(verified.get("needsSignup") is True,
          "A new signup was not authorized. Existing users should choose existing.")
    signup=verified.get("signupToken")
    _need(type(signup) is str and _TOKEN.fullmatch(signup))
    account=_api(_CREATE,{"signupToken":signup,"name":name})
    return account.get("token"),account


def _identity(account):
    org,partner=account.get("orgId"),account.get("partnerId")
    info=account.get("accountInfo")
    _need(type(org) is str and _ID.fullmatch(org) and type(partner) is str and _ID.fullmatch(partner))
    _need(type(info) is dict and info.get("accountLabel")=="Shared",
          "This installer supports only a dedicated personal account with a shared Linq line.")
    phones=info.get("phones")
    _need(type(phones) is list and len(phones)==1 and type(phones[0]) is dict)
    line=phones[0].get("phoneNumber")
    _need(type(line) is str and _PHONE.fullmatch(line))
    return org,partner,line


def _preflight(p,line):
    numbers=p._request("/api/partner/v3/phone_numbers")
    rows=numbers.get("phone_numbers")
    _need(type(rows) is list and len(rows)==1 and not numbers.get("next_cursor")
          and type(rows[0]) is dict and rows[0].get("phone_number")==line
          and rows[0].get("line_status")=="ACTIVE" and rows[0].get("line_type")=="iMessage",
          "Setup requires exactly one active iMessage line.")
    hooks=p._request("/api/partner/v3/webhook-subscriptions")
    _need(hooks.get("subscriptions")==[] and not hooks.get("next_cursor"),
          "Existing webhook subscriptions detected. Use a separate account.")


def enroll():
    _need(not vault.exists(),"An Icarus Linq Keychain item already exists. It was not replaced.")
    print("Use a separate personal Linq account with one shared line and no webhooks.")
    print("Linq processes the texts. Do not send confidential information. Messaging requires internet.")
    mode=input("Type new to sign up or existing to use a dedicated Linq API token ").strip()
    _need(mode in ("new","existing"),"Setup cancelled.")
    owner=_hidden("Your iPhone number including + and country code")
    _need(_PHONE.fullmatch(owner) and owner==_hidden("Repeat your iPhone number"),
          "Use matching international phone numbers including + and country code.")
    _need(input("Type ENROLL to add this phone as the sole contact if the list is empty ").strip()=="ENROLL",
          "Setup cancelled.")
    if mode=="new":
        token,created=_new()
    else:
        expected=_hidden("Linq line number including + and country code")
        _need(_PHONE.fullmatch(expected) and expected!=owner,"Use the separate Linq line number.")
        token=_hidden("API token for that dedicated Linq account")
    _need(type(token) is str and _TOKEN.fullmatch(token),"A valid Linq token is required.")
    org,partner,line=_identity(_api(_ACCOUNT,token=token))
    if mode=="new":
        _need(_identity(created)==(org,partner,line))
    else:
        _need(line==expected,"Token and expected line do not match.")
    _need(owner!=line,"The iPhone and Linq line must be different.")
    p=provider.Provider(token,owner,line)
    _preflight(p,line)
    result=p._request("/cli/contacts?orgId="+org,contacts=True)
    _need(not result.get("next_cursor"))
    contacts=result.get("contacts")
    if contacts==[]:
        added=_api(_ADD,{"orgId":org,"contactPhone":owner},token=token)
        _need(added.get("contactPhone")==owner)
    else:
        _need(type(contacts) is list and len(contacts)==1 and type(contacts[0]) is dict
              and contacts[0].get("contactPhone")==owner,
              "The existing contact list does not match this owner. No contacts were changed.")
    _need(p.check_contacts(org) is True)
    _preflight(p,line)
    payload=json.dumps(dict(token=token,org=org,partner=partner,line=line,owner=owner,
                            key=secrets.token_hex(32)),separators=(",",":")).encode()
    vault.seal(payload)
    _need(hmac.compare_digest(vault.open_sealed(),payload),
          "Keychain readback failed. Check the item locally before retrying.")
    print("Enrollment verified in the login Keychain. Continue with installation, start, check and pair.")


def main():
    os.umask(0o077)
    if (sys.platform!="darwin" or os.geteuid()==0 or len(sys.argv)!=1 or not sys.flags.isolated
            or not all(stream.isatty() for stream in (sys.stdin,sys.stdout,sys.stderr))):
        print("Run enroll.py without arguments using the Icarus Python with -IB in a private Mac Terminal.")
        return 1
    try:
        enroll()
        return 0
    except SetupError as error:
        print(str(error))
    except (Exception,KeyboardInterrupt):
        print("Enrollment stopped. Verify Linq and login Keychain status before retrying.")
    print("If an account was already created, recover its token in the Linq dashboard and use existing.")
    return 1


if __name__=="__main__":
    sys.exit(main())
