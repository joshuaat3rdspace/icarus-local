"""Owner-only schedule, inbox metadata and separately approved Apple Mail sends.

Only the signed listener dispatches run(). The same local app handles interactive
permission setup and subsequent background checks, so macOS sees one identity.
A fresh challenge from that process must be signed by the enrolled bridge. Only
the public verification key is compiled in. The user's search string never
leaves Python. The private report is for display, never tool/model input.
Only send_mail() may submit an exact approved message. No action from a
report, model response or inbox record is ever parsed as an approval here.
"""
import base64
import ctypes
from datetime import date, datetime, time, timedelta
import hashlib
import hmac
import json
import math
import os
from pathlib import Path
import plistlib
import re
import secrets
import socket
import stat
import subprocess
import tempfile
import unicodedata

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import vault

ROOT = Path.home()/".local/share/icarus/linq"
NAME = "Icarus Organizer"
BUNDLE = "local.icarus.organizer"
_LIMIT = 1024*1024
_KINDS = ("mail", "calendar")

_SWIFT = r'''
import AppKit
import CryptoKit
import EventKit
import Carbon
import Security

typealias ResultObject = [String:Any]
let denied = ["state":"denied"]
let unavailable = ["state":"unavailable"]

// No dates, names or other personal information in command-line arguments.
// Never attach to an app of the same name running from another location.
func mail(_ request:Request) -> ResultObject {
    let grant=request.grant
    let identity = "com.apple.mail"
    let apps = NSRunningApplication.runningApplications(withBundleIdentifier: identity)
    guard apps.count == 1, let target = apps.first,
          target.bundleURL?.path == "/System/Applications/Mail.app"
    else { return ["state":"closed"] }
    let d = NSAppleEventDescriptor(processIdentifier: target.processIdentifier)
    let check = withExtendedLifetime(d) {
        AEDeterminePermissionToAutomateTarget(d.aeDesc!, typeWildCard, typeWildCard, grant)
    }
    guard check == noErr else { return denied }
    if grant { return ["state":"authorized"] }
    if request.kind == "senders" || request.kind == "submit" {
        return outgoing(request)
    }
    // Fixed script. Only metadata, no body, recipients, attachments or writes.
    let script = NSAppleScript(source: """
      with timeout of 15 seconds
        tell application id "com.apple.mail"
          if (count of accounts) is 0 then return missing value
          set boxItems to inbox
          set n to (count of messages of boxItems)
          if n = 0 then return {0, {}}
          set lastItem to n
          if lastItem > 100 then set lastItem to 100
          set entries to {}
          repeat with i from 1 to lastItem
            set m to message i of boxItems
            set end of entries to {subject of m, sender of m, read status of m, date received of m}
          end repeat
          return {n, entries}
        end tell
      end timeout
      """)
    var err: NSDictionary?
    guard let result = script?.executeAndReturnError(&err), err == nil,
          result.numberOfItems == 2, let count = result.atIndex(1)?.int32Value,
          let rows = result.atIndex(2), rows.numberOfItems == min(Int(count),100)
    else { return unavailable }
    var data: [ResultObject] = []
    for i in 0..<rows.numberOfItems {
        guard let row = rows.atIndex(i+1), row.numberOfItems == 4,
              let read = row.atIndex(3)?.booleanValue, let stamp = row.atIndex(4)?.dateValue
        else { return unavailable }
        data.append(["subject":String((row.atIndex(1)?.stringValue ?? "").prefix(240)),
                     "sender":String((row.atIndex(2)?.stringValue ?? "").prefix(120)),
                     "read":read, "date":stamp.timeIntervalSince1970])
    }
    return ["state":"ok","rows":data,"total":count]
}

// The literal script is fixed at build time. Only Apple event descriptors
// carry the four approved values. Nothing is interpreted as AppleScript.
let accountSource = """
tell application id "com.apple.mail"
  if (always cc myself) or (always bcc myself) then return missing value
  set approvedAddresses to {}
  repeat with mailAccount in every account
    if (enabled of mailAccount) then
      set approvedAddresses to approvedAddresses & (email addresses of mailAccount)
    end if
  end repeat
  return approvedAddresses
end tell
"""

let submissionSource = """
on submitexact(chosenAddress, targetAddress, approvedSubject, approvedBody)
  with timeout of 15 seconds
    tell application id "com.apple.mail"
      if (always cc myself) or (always bcc myself) then return false
      set newDraft to make new outgoing message with properties {visible:false, sender:chosenAddress, subject:approvedSubject}
      if message signature of newDraft is not missing value then set message signature of newDraft to missing value
      set content of newDraft to approvedBody
      tell newDraft to make new to recipient at end of to recipients with properties {address:targetAddress}
      if (count of to recipients of newDraft) is not 1 then return false
      if (count of cc recipients of newDraft) is not 0 then return false
      if (count of bcc recipients of newDraft) is not 0 then return false
      if (count of attachments of content of newDraft) is not 0 then return false
      if message signature of newDraft is not missing value then return false
      set actualSender to extract address from (sender of newDraft)
      set actualTo to address of first to recipient of newDraft
      set actualSubject to subject of newDraft
      set actualBody to (content of newDraft) as text
      considering case, diacriticals, hyphens, punctuation, white space
        if actualSender is not chosenAddress or actualTo is not targetAddress then return false
        if actualSubject is not approvedSubject then return false
        if actualBody is not approvedBody and actualBody is not (approvedBody & linefeed) and actualBody is not (approvedBody & return) then return false
      end considering
      if (always cc myself) or (always bcc myself) or (visible of newDraft) then return false
      return send newDraft
    end tell
  end timeout
end submitexact
"""

func outgoing(_ request:Request) -> ResultObject {
    var err:NSDictionary?
    guard let accounts=NSAppleScript(source:accountSource)?.executeAndReturnError(&err),
          err==nil, accounts.numberOfItems>0, accounts.numberOfItems<=128 else {return unavailable}
    let ids=(1...accounts.numberOfItems).compactMap { accounts.atIndex($0)?.stringValue }
    guard ids.count==accounts.numberOfItems else {return unavailable}
    if request.kind=="senders" {return ["state":"ok","addresses":ids]}
    guard let fields=request.fields, fields.count==4, ids.filter({$0==fields[0]}).count==1,
          let script=NSAppleScript(source:submissionSource) else {return unavailable}
    let args=NSAppleEventDescriptor.list()
    for (idx,field) in fields.enumerated() {
        args.insert(NSAppleEventDescriptor(string:field),at:idx+1)
    }
    let e=NSAppleEventDescriptor(eventClass:AEEventClass(kASAppleScriptSuite),
        eventID:AEEventID(kASSubroutineEvent),targetDescriptor:nil,
        returnID:AEReturnID(kAutoGenerateReturnID),transactionID:AETransactionID(kAnyTransactionID))
    e.setParam(NSAppleEventDescriptor(string:"submitexact"),forKeyword:AEKeyword(keyASSubroutineName))
    e.setParam(args,forKeyword:AEKeyword(keyDirectObject))
    let accepted=script.executeAppleEvent(e,error:&err)
    guard err==nil, accepted.booleanValue else {return unavailable}
    return ["state":"submitted"]
}

func calendar(_ grant: Bool, _ a: Int, _ b: Int) -> ResultObject {
    if grant && EKEventStore.authorizationStatus(for: .event) == .notDetermined {
        let store = EKEventStore()
        let finished = DispatchSemaphore(value: 0)
        store.requestFullAccessToEvents { _,_ in finished.signal() }
        if finished.wait(timeout:.now()+70) != .success { return unavailable }
        withExtendedLifetime(store) {}
    }
    guard EKEventStore.authorizationStatus(for: .event) == .fullAccess else { return denied }
    if grant { return ["state":"authorized"] }
    guard a > 0, b > a, b-a <= 32*86400 else { return unavailable }
    let store = EKEventStore()
    guard !store.calendars(for:.event).isEmpty else { return unavailable }
    let pred = store.predicateForEvents(withStart:Date(timeIntervalSince1970:Double(a)),
                 end:Date(timeIntervalSince1970:Double(b)),calendars:nil)
    let events = store.events(matching:pred).filter { $0.status != .canceled }
    guard events.count <= 500 else { return ["state":"large"] }
    var rows: [ResultObject] = []
    for event in events {
        guard let start = event.startDate, let end = event.endDate else { return unavailable }
        rows.append(["title":String((event.title ?? "").prefix(200)),
                     "start":start.timeIntervalSince1970,"end":end.timeIntervalSince1970,
                     "busy":event.availability != .free, "all":event.isAllDay])
    }
    return ["state":"ok","rows":rows]
}

struct Request: Decodable {
    let kind:String
    let grant:Bool
    let start:Int
    let end:Int
    let fields:[String]?
}

func serve() throws {
    guard let token=CommandLine.arguments.last, token.count==24,
          token.allSatisfy({$0.isHexDigit}) else { return }
    let path = Bundle.main.bundleURL.deletingLastPathComponent().appendingPathComponent("q"+token).path
    var addr = sockaddr_un()
    let length = MemoryLayout<sockaddr_un>.size
    guard path.utf8.count < MemoryLayout.size(ofValue:addr.sun_path) else { return }
    addr.sun_len = UInt8(length)
    addr.sun_family = sa_family_t(AF_UNIX)
    withUnsafeMutableBytes(of:&addr.sun_path) { $0.copyBytes(from:path.utf8) }
    let fd = socket(AF_UNIX,SOCK_STREAM,0)
    guard fd >= 0 else { return }
    let channel = FileHandle(fileDescriptor:fd,closeOnDealloc:true)
    defer { try? channel.close() }
    guard withUnsafePointer(to:&addr, { ptr in
        ptr.withMemoryRebound(to:sockaddr.self,capacity:1) { connect(fd,$0,socklen_t(length)) }
    }) == 0 else { return }
    var challenge=[UInt8](repeating:0,count:32)
    guard SecRandomCopyBytes(kSecRandomDefault,32,&challenge)==errSecSuccess else { return }
    try channel.write(contentsOf:Data(challenge))
    var packet=Data()
    while let part = try channel.read(upToCount:512), !part.isEmpty {
        packet.append(part)
        guard packet.count <= 8192 else { return }
    }
    guard packet.count > 64, let pub=Data(base64Encoded:"%%PUBLIC%%") else { return }
    let key=try Curve25519.Signing.PublicKey(rawRepresentation:pub)
    let payload=packet.dropFirst(64)
    guard key.isValidSignature(packet.prefix(64),for:Data(challenge)+payload) else { return }
    let request=try JSONDecoder().decode(Request.self,from:payload)
    let result:ResultObject
    switch request.kind {
    case "health": result = ["state":"ready"]
    case "calendar": result = calendar(request.grant,request.start,request.end)
    case "mail","senders","submit": result = mail(request)
    default: return
    }
    try channel.write(contentsOf:JSONSerialization.data(withJSONObject:result))
}
signal(SIGPIPE,SIG_IGN)
alarm(85)
try? serve()
'''


def _require(value):
    if not value:
        raise ValueError("Organizer unavailable")


def _signer():
    secret = bytes.fromhex(json.loads(vault.open_sealed())["key"])
    _require(len(secret)==32)
    return Ed25519PrivateKey.from_private_bytes(
        hmac.digest(secret, b"icarus-organizer-request-signing-v1", "sha256"))


def _private(folder):
    st = folder.stat()
    _require(folder.resolve()==folder and stat.S_ISDIR(st.st_mode) and
             st.st_uid==os.getuid() and st.st_mode & 0o077 == 0)


def _run_cmd(args, timeout=10):
    return subprocess.run(args, cwd=ROOT, env={"HOME":str(Path.home()),"PATH":"/usr/bin:/bin",
                          "LANG":"en_US.UTF-8"}, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL, shell=False, close_fds=True, timeout=timeout,
                          check=True, umask=0o077)


def _identity(key):
    pub = base64.b64encode(key.public_key().public_bytes_raw()).decode()
    source = _SWIFT.replace("%%PUBLIC%%",pub)
    info = plistlib.dumps(dict(CFBundleIdentifier=BUNDLE,CFBundleExecutable="organizer",
        CFBundleName=NAME, CFBundleDisplayName=NAME, CFBundlePackageType="APPL",
        CFBundleVersion="1", LSUIElement=True, LSMinimumSystemVersion="14.0",
        NSAppleEventsUsageDescription="Search inbox headers and submit a specific email only after your approval.",
        NSCalendarsFullAccessUsageDescription="Read calendar events locally to check your availability."))
    return source,info,hashlib.sha256(source.encode()+info).hexdigest()


def _app():
    return ROOT/(NAME+".app")


def _fingerprint(exe,mark):
    return b"organizer-executable:v1:"+mark.encode()+hashlib.sha256(exe.read_bytes()).digest()


def _validate(key):
    _private(ROOT)
    app=_app()
    _private(app)
    _,info,mark=_identity(key)
    exe=app/"Contents/MacOS/organizer"
    _require(exe.resolve()==exe and exe.stat().st_uid==os.getuid()
             and not exe.stat().st_mode & 0o022)
    _require((app/"Contents/Info.plist").read_bytes()==info)
    _require((app/"Contents/Resources/source").read_text()==mark)
    key.public_key().verify((ROOT/"organizer.signature").read_bytes(),_fingerprint(exe,mark))
    _run_cmd(["/usr/bin/codesign","--verify","--strict",str(app)])
    return exe


def prepare():
    """One-time private build. No contacts, events, permissions or network requests."""
    _private(ROOT)
    key=_signer()
    if _app().exists() or _app().is_symlink():
        _validate(key)
        return
    source,info,mark=_identity(key)
    with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
        stage=Path(tmp)
        src=stage/"main.swift"
        src.write_text(source)
        app=stage/_app().name
        app.mkdir(mode=0o700)
        files=app/"Contents"
        (files/"MacOS").mkdir(parents=True)
        (files/"Resources").mkdir()
        (files/"Info.plist").write_bytes(info)
        (files/"Resources/source").write_text(mark)
        _run_cmd(["/usr/bin/xcrun","swiftc","-swift-version","5","-target",
                  os.uname().machine+"-apple-macosx14.0",str(src),"-o",str(files/"MacOS/organizer")],180)
        entitlements=stage/"entitlements.plist"
        entitlements.write_bytes(plistlib.dumps({"com.apple.security.automation.apple-events": True,
                          "com.apple.security.personal-information.calendars": True}))
        _run_cmd(["/usr/bin/codesign","-s","-","--options","runtime","--timestamp=none",
                  "--entitlements",str(entitlements),str(app)])
        signature=key.sign(_fingerprint(files/"MacOS/organizer",mark))
        _require(not _app().exists() and not _app().is_symlink())
        with (ROOT/"organizer.signature").open("xb") as witness:
            os.fchmod(witness.fileno(),0o600)
            witness.write(signature)
        app.rename(_app())
    _validate(key)


def _exchange(kind, grant=False, start=0, end=0, *, cancelled=lambda:False,fields=None):
    key=_signer()
    exe=_validate(key)
    token=secrets.token_hex(12)
    path=ROOT/("q"+token)
    _require(len(os.fsencode(path))<104)
    body=json.dumps(dict(kind=kind,grant=grant,start=start,end=end,fields=fields)).encode()
    with socket.socket(socket.AF_UNIX) as listener:
        listener.bind(str(path))
        try:
            path.chmod(0o600)
            listener.listen(1)
            listener.settimeout(10)
            _require(not cancelled())
            _run_cmd(["/usr/bin/open","-n","-g","-j",str(_app()),"--args",token])
            conn,_=listener.accept()
            with conn:
                conn.settimeout(80 if grant else 25)
                pid=conn.getsockopt(0,2)  # Darwin SOL_LOCAL, LOCAL_PEERPID
                buf=ctypes.create_string_buffer(4096)
                _require(ctypes.CDLL("/usr/lib/libproc.dylib").proc_pidpath(pid,buf,len(buf))>0
                         and buf.value==os.fsencode(exe))
                challenge=conn.recv(32,socket.MSG_WAITALL)
                _require(len(challenge)==32 and not cancelled())
                conn.sendall(key.sign(challenge+body)+body)
                conn.shutdown(socket.SHUT_WR)
                data=bytearray()
                while part:=conn.recv(32768):
                    data.extend(part)
                    _require(len(data)<=_LIMIT and not cancelled())
                value=json.loads(data)
                _require(type(value) is dict)
                return value
        finally:
            path.unlink(missing_ok=True)


def _status(kind,state):
    label="Mail" if kind=="mail" else "Calendar"
    if state=="closed" and kind=="mail":
        return "Apple Mail must be running on the Mac."
    if state=="denied":
        return f"{label} access needs local permission. Check Icarus Organizer on the Mac."
    if state=="large":
        return "Too many events for one report. Try one date."
    return f"{label} is unavailable. Check the account and permissions on the Mac."


def authorize(kind):
    """Foreground-only macOS prompt. Never called by run()."""
    if kind not in _KINDS or not (os.isatty(0) and os.isatty(1)):
        return "Run this permission command in Terminal on the Mac."
    try:
        state=_exchange(kind,True)["state"]
        if state=="authorized":
            return ("Mac permission verified for "+kind+". Use a phone query to check the account.")
        return _status(kind,state)
    except Exception:
        return _status(kind,"error")


def _clean(value):
    _require(type(value) is str)
    return " ".join("".join(c if c.isprintable() else " " for c in value).split())[:240]


def _stamp(seconds):
    _require(type(seconds) in (int,float) and math.isfinite(seconds))
    return datetime.fromtimestamp(seconds)


def _text(value):
    return unicodedata.normalize("NFKC",value).casefold()


def _mail(data,query):
    total,rows=data["total"],data["rows"]
    _require(type(total) is int and 0<=total<=2**31 and type(rows) is list and len(rows)==min(100,total))
    hits=[]
    unread=0
    for row in rows:
        subject,sender=_clean(row["subject"]),_clean(row["sender"])
        stamp=_stamp(row["date"])
        _require(type(row["read"]) is bool)
        match=not row["read"] if query=="unread" else query in _text(sender+" "+subject)
        if match:
            unread+=int(not row["read"])
            flag="read" if row["read"] else "unread"
            hits.append(f"{stamp:%Y-%m-%d %H:%M}  {flag}  {sender}  {subject}")
    status=f"Apple Mail inbox. {len(hits)} matches, {unread} unread among matches. Checked {len(rows)} headers"
    status+=f" of {total}." if total>len(rows) else "."
    return status,hits


def _interval(query,now):
    if query in ("today","tomorrow"):
        day=now.date()+timedelta(days=int(query=="tomorrow"))
        term=""
    elif re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}",query):
        day=date.fromisoformat(query)
        _require(abs((day-now.date()).days)<=365)
        term=""
    else:
        day=now.date()
        term=query
    start=datetime.combine(day,time())
    end=start+timedelta(days=30 if term else 1)
    return start,end,term


def _windows(day,now,busy):
    left=max(day.replace(hour=9),now)
    close=day.replace(hour=17)
    spans=[]
    for a,b in sorted(busy)+[(close,close)]:
        end=min(a,close)
        start=left.replace(second=0,microsecond=0)
        if start<left:
            start+=timedelta(minutes=1)
        if end-start>=timedelta(minutes=30):
            spans.append(f"{start:%H:%M}-{end:%H:%M}")
        left=max(left,b)
        if left>=close:
            break
    return ", ".join(spans[:4])+(" and more" if len(spans)>4 else "") if spans else "none"


def _calendar(data,start,end,term,now):
    rows=data["rows"]
    _require(type(rows) is list and len(rows)<=500)
    hits,busy=[],[]
    for row in rows:
        title=_clean(row["title"])
        a,b=_stamp(row["start"]),_stamp(row["end"])
        _require(a<=b and type(row["busy"]) is bool and type(row["all"]) is bool)
        if a>=end or b<start or term not in _text(title):
            continue
        if row["busy"] and a<b:
            busy.append((a,b))
        flag="busy" if row["busy"] else "free"
        when=f"{a:%Y-%m-%d %H:%M} to {b:%Y-%m-%d %H:%M}"
        hits.append(f"{when}  {flag}  {title}")
    if term:
        status=f"Apple Calendar. {len(hits)} title matches over 30 days including today."
    else:
        status=(f"Apple Calendar, {start:%a %b %d} on the Mac. {len(hits)} events. "
                f"Open blocks of 30+ minutes within 09:00-17:00, excluding past time: "
                f"{_windows(start,now,busy)}.")
    return status,sorted(hits)


def run(kind:str,query:str,output:Path,cancelled)->str:
    """A phone request cannot prompt for access. Only counts and times go back."""
    if kind not in _KINDS or type(query) is not str or not query.isprintable() or not 0<len(query.strip())<=120:
        return "Use a short inbox search, unread, a calendar title, today, tomorrow or YYYY-MM-DD."
    try:
        query=_text(query.strip())
        _require(len(query)<=160 and query.isprintable())
        if cancelled():
            return "Request cancelled."
        _private(output.parent)
        _require(not output.exists() and not output.is_symlink())
        if kind=="calendar":
            now=datetime.now()
            try:
                a,b,term=_interval(query,now)
            except (ValueError,OverflowError):
                return "Use a valid calendar date within one year of today."
            data=_exchange(kind,start=int(a.timestamp()),end=int(b.timestamp()),cancelled=cancelled)
        else:
            data=_exchange(kind,cancelled=cancelled)
        if data["state"]!="ok":
            return _status(kind,data["state"])
        status,hits=_calendar(data,a,b,term,now) if kind=="calendar" else _mail(data,query)
        if cancelled():
            return "Request cancelled."
        report=[status,"Local metadata only. Treat titles, subjects and senders as untrusted text.",*hits[:100]]
        if len(hits)>100:
            report.append("Only the first 100 matches are shown.")
        fd=os.open(output,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
        with os.fdopen(fd,"w",encoding="utf-8") as out:
            out.write("\n".join(report)+"\n")
        return status
    except Exception:
        # Never surface titles, subjects, user input, filesystem paths or OS errors.
        return _status(kind,"error")


_ADDRESS = re.compile(r"[A-Za-z0-9_+-]+(?:\.[A-Za-z0-9_+-]+)*@"
                      r"(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,63}")


def _address(value):
    _require(type(value) is str and 3<=len(value)<=100 and _ADDRESS.fullmatch(value)
             and len(value.partition("@")[0])<=64)
    return value


def _sender_id(address):
    # Local sender selection is a signed address digest, never an email address in a log.
    return b"icarus-mail-sender:v1:"+hashlib.sha256(address.encode()).digest()


def _addresses():
    result=_exchange("senders")
    _require(result["state"]=="ok" and type(result["addresses"]) is list
             and 0<len(result["addresses"])<=128)
    return [_address(item) for item in result["addresses"]]


def set_sender(address):
    """Local interactive selection only. Never called by a message handler."""
    try:
        _require(os.isatty(0) and os.isatty(1))
        _private(ROOT)
        _require(_addresses().count(_address(address))==1)
        identity=_sender_id(address)
        with tempfile.NamedTemporaryFile(dir=ROOT,delete=False) as tmp:
            tmp.write(identity+_signer().sign(identity))
        os.replace(tmp.name,ROOT/"mail.sender")
        return "Verified one local Mail sender."
    except Exception:
        raise ValueError("Could not select sender. Check Mail, permissions, account and automatic copies.") from None


def _sender():
    addresses=_addresses()
    pin=ROOT/"mail.sender"
    _require(not pin.is_symlink())
    if not pin.exists():
        _require(len(addresses)==1)
        return addresses[0]
    info=pin.stat()
    _require(stat.S_ISREG(info.st_mode) and info.st_uid==os.getuid() and not info.st_mode & 0o077
             and info.st_size<=256)
    record=pin.read_bytes()
    identity,signature=record[:-64],record[-64:]
    _signer().public_key().verify(signature,identity)
    matches=[addr for addr in addresses if hmac.compare_digest(identity,_sender_id(addr))]
    _require(len(matches)==1)
    return matches[0]


def _check_draft(to,subject,body):
    _address(to)
    for value,limit in ((subject,60),(body,190)):
        _require(type(value) is str and 0<len(value)<=limit and value.isprintable()
                 and value==value.strip() and unicodedata.normalize("NFC",value)==value)


def prepare_mail(to,subject,body):
    """Validate the preview and return the one enabled, unambiguous sender."""
    try:
        _check_draft(to,subject,body)
        return _sender()
    except Exception:
        raise ValueError("Cannot verify draft. Check Mail, sender, permissions and automatic copies.") from None


def send_mail(sender,to,subject,body,*,cancelled=lambda:False):
    """Only after the caller consumes the exact approval. No retries, including on timeout."""
    try:
        _require(not cancelled() and _address(sender)==prepare_mail(to,subject,body))
        _require(not cancelled())
        result=_exchange("submit",fields=[sender,to,subject,body],cancelled=cancelled)
        _require(result["state"]=="submitted")
        return True
    except Exception:
        raise RuntimeError("Submission unconfirmed. Check Mail before any further action.") from None
