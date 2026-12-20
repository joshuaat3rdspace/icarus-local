"""One local generic password in the default macOS keychain.

The item stays out of program arguments, environments and application files.
Use the same trusted Python executable for provisioning and reading. Keychain
ACLs identify the executable, so another script running as the same user with
that interpreter may have access. Keep this user and its software trusted.
"""
from contextlib import ExitStack, contextmanager
import ctypes as c
import sys
import threading

_SERVICE = b"local.icarus.linq.v1"
_ACCOUNT = b"icarus-linq"
_MISSING = -25300
_DUPLICATE = -25299
_MAX = 8192
_LOCK = threading.Lock()
_PTR, _INDEX, _STATUS = c.c_void_p, c.c_long, c.c_int32
_UTF8 = 0x08000100


class VaultError(RuntimeError):
    """Keychain unavailable, locked, ambiguous or refusing access."""


def _checked(status):
    if status == _DUPLICATE:
        raise VaultError("Icarus Linq credential already exists. Refusing to overwrite.")
    if status == _MISSING:
        raise VaultError("Icarus Linq credential is missing.")
    if status:
        raise VaultError("Keychain unavailable or access denied.")


def _function(framework, name, result, *args):
    fn = getattr(framework, name)
    fn.restype, fn.argtypes = result, args
    return fn


@contextmanager
def _noninteractive(security):
    # SecItem UI options alone do not reliably suppress legacy login-keychain
    # dialogs. Serialize these process-local changes and restore the prior state.
    get = _function(security, "SecKeychainGetUserInteractionAllowed", _STATUS, c.POINTER(c.c_ubyte))
    set_ui = _function(security, "SecKeychainSetUserInteractionAllowed", _STATUS, c.c_ubyte)
    previous = c.c_ubyte()
    _checked(get(c.byref(previous)))
    _checked(set_ui(0))
    try:
        yield
    finally:
        _checked(set_ui(previous.value))


def _operation(action, payload=None):
    if sys.platform != "darwin":
        raise VaultError("Icarus Linq requires macOS Keychain.")
    try:
        with _LOCK:
            return _keychain(action, payload)
    except VaultError:
        raise
    except Exception:
        raise VaultError("Could not complete the Keychain operation.") from None


def _keychain(action, payload):
    sec = c.CDLL("/System/Library/Frameworks/Security.framework/Security")
    cf = c.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
    release = _function(cf, "CFRelease", None, _PTR)
    make_str = _function(cf, "CFStringCreateWithCString", _PTR, _PTR, c.c_char_p, c.c_uint32)
    make_dict = _function(cf, "CFDictionaryCreateMutable", _PTR, _PTR, _INDEX, _PTR, _PTR)
    put = _function(cf, "CFDictionarySetValue", None, _PTR, _PTR, _PTR)
    make_array = _function(cf, "CFArrayCreate", _PTR, _PTR, c.POINTER(_PTR), _INDEX, _PTR)
    keychain = _function(sec, "SecKeychainCopyDefault", _STATUS, c.POINTER(_PTR))
    find = _function(sec, "SecItemCopyMatching", _STATUS, _PTR, c.POINTER(_PTR))

    with _noninteractive(sec), ExitStack() as owned:
        def keep(ref):
            if not ref:
                raise VaultError("Invalid Keychain response.")
            owned.callback(release, ref)
            return ref

        # NULL callbacks borrow all keys and values. Keep every CoreFoundation
        # allocation alive until the synchronous Security call finishes.
        def add(key, value):
            put(query, _PTR.in_dll(sec, key), value)

        current = _PTR()
        _checked(keychain(c.byref(current)))
        keep(current)
        query = keep(make_dict(None, 0, None, None))
        add("kSecClass", _PTR.in_dll(sec, "kSecClassGenericPassword"))
        add("kSecAttrService", keep(make_str(None, _SERVICE, _UTF8)))
        add("kSecAttrAccount", keep(make_str(None, _ACCOUNT, _UTF8)))
        add("kSecUseAuthenticationUI", _PTR.in_dll(sec, "kSecUseAuthenticationUIFail"))
        if action == "add":
            add("kSecUseKeychain", current)
            data = _function(cf, "CFDataCreate", _PTR, _PTR, c.c_char_p, _INDEX)
            add("kSecValueData", keep(data(None, payload, len(payload))))
            insert = _function(sec, "SecItemAdd", _STATUS, _PTR, c.POINTER(_PTR))
            _checked(insert(query, None))
            return None

        add("kSecMatchSearchList", keep(make_array(None, c.byref(current), 1, None)))
        if action == "exists":
            status = find(query, None)
            if status == _MISSING:
                return False
            _checked(status)
            return True
        if action == "read":
            add("kSecReturnData", _PTR.in_dll(cf, "kCFBooleanTrue"))
            output = _PTR()
            _checked(find(query, c.byref(output)))
            keep(output)
            kind = _function(cf, "CFGetTypeID", c.c_ulong, _PTR)
            data_kind = _function(cf, "CFDataGetTypeID", c.c_ulong)
            if kind(output) != data_kind():
                raise VaultError("Unexpected Keychain object.")
            length = _function(cf, "CFDataGetLength", _INDEX, _PTR)(output)
            pointer = _function(cf, "CFDataGetBytePtr", _PTR, _PTR)(output)
            if not 1 <= length <= _MAX or not pointer:
                raise VaultError("Invalid Keychain item size.")
            return c.string_at(pointer, length)
        if action == "remove-fixture" and _SERVICE.startswith(b"local.icarus.linq.test."):
            _checked(_function(sec, "SecItemDelete", _STATUS, _PTR)(query))
            return None
        raise VaultError("Unsupported Keychain operation.")


def seal(data: bytes) -> None:
    """Store once. SecItemAdd atomically rejects an existing identity."""
    if type(data) is not bytes or not 1 <= len(data) <= _MAX:
        raise ValueError("Expected 1 to 8192 bytes.")
    _operation("add", data)


def open_sealed() -> bytes:
    return _operation("read")


def exists() -> bool:
    """Return False only for an absent item. Access errors must stop setup."""
    return _operation("exists")
