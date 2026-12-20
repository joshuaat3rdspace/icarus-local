"""Synthetic signup and credential import. Never call Linq or Keychain."""
import contextlib
import getpass
import io
import json
from pathlib import Path
import ssl
import sys
import unittest
from unittest.mock import Mock,call,patch
import warnings

sys.path.insert(0,str(Path(__file__).resolve().parent))
import enroll as e


TOKEN = "synthetic-key-for-test-only"
OWNER = "+12025550101"
LINE = "+12025550102"
OTHER = "+12025550103"
EMAIL = "case@example.invalid"
NAME = "Local Test"
ORG = "synthetic-org"
PARTNER = "synthetic-partner"
CONTACT = {"contactPhone":OWNER}
ACCOUNT = dict(orgId=ORG,partnerId=PARTNER,accountInfo=dict(
    accountLabel="Shared",phones=[dict(phoneNumber=LINE)]))
NUMBER = dict(phone_number=LINE,line_type="iMessage",line_status="ACTIVE")
NUMBERS = dict(phone_numbers=[NUMBER])
EMPTY = dict(subscriptions=[])


class Setup(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("socket.getaddrinfo",side_effect=AssertionError("No DNS")))
        self.vault=self.enterContext(patch.object(e,"vault"))
        self.vault.exists.return_value=False
        self.vault.open_sealed.side_effect=lambda:self.vault.seal.call_args.args[0]
        self.api=self.enterContext(patch.object(e,"_api"))
        self.request=self.enterContext(patch.object(e.provider.Provider,"_request"))
        self.inputs=self.enterContext(patch("builtins.input"))
        self.hidden=self.enterContext(patch.object(getpass,"getpass"))
        self.stream=io.StringIO()
        self.enterContext(contextlib.redirect_stdout(self.stream))
        self.enterContext(contextlib.redirect_stderr(self.stream))
        self.existing()

    def existing(self):
        self.inputs.side_effect=["existing","ENROLL"]
        self.hidden.side_effect=[OWNER,OWNER,LINE,TOKEN]
        self.api.side_effect=[ACCOUNT]
        contacts={"contacts":[CONTACT]}
        self.request.side_effect=[NUMBERS,EMPTY,contacts,contacts,NUMBERS,EMPTY]

    def new(self):
        self.inputs.side_effect=["new","ENROLL","CREATE"]
        self.hidden.side_effect=[OWNER,OWNER,EMAIL,NAME,"123456"]
        self.api.side_effect=[{"sessionId":"synthetic-id"},
            {"needsSignup":True,"signupToken":"synthetic-approval"},
            dict(ACCOUNT,token=TOKEN),ACCOUNT,CONTACT]
        self.request.side_effect=[NUMBERS,EMPTY,{"contacts":[]},{"contacts":[CONTACT]},NUMBERS,EMPTY]

    def check_sealed(self):
        self.vault.seal.assert_called_once()
        stored=json.loads(self.vault.seal.call_args.args[0])
        self.assertEqual(len(bytes.fromhex(stored.pop("key"))),32)
        self.assertEqual(stored,dict(owner=OWNER,line=LINE,token=TOKEN,org=ORG,partner=PARTNER))
        self.vault.open_sealed.assert_called_once()
        for value in (OWNER,LINE,TOKEN,ORG,PARTNER,EMAIL,NAME,"123456","synthetic-approval"):
            self.assertNotIn(value,self.stream.getvalue())

    def test_new_consent_otp_verified_identity_only_one_add(self):
        self.new()
        e.enroll()
        self.assertEqual(self.api.call_args_list,[
            call(e._OTP,{"email":EMAIL}),
            call(e._VERIFY,{"sessionId":"synthetic-id","code":"123456"}),
            call(e._CREATE,{"signupToken":"synthetic-approval","name":NAME}),
            call(e._ACCOUNT,token=TOKEN),
            call(e._ADD,{"orgId":ORG,"contactPhone":OWNER},token=TOKEN)])
        self.check_sealed()

    def test_existing_contact_is_verified_without_mutation(self):
        e.enroll()
        self.api.assert_called_once_with(e._ACCOUNT,token=TOKEN)
        self.assertEqual(self.request.call_count,6)
        self.check_sealed()

    def test_no_overwrite_no_echo_and_no_implicit_consent(self):
        self.vault.exists.return_value=True
        self.assertRaises(e.SetupError,e.enroll)
        self.inputs.assert_not_called()
        self.vault.exists.return_value=False
        self.hidden.side_effect=lambda *_:warnings.warn("fallback",getpass.GetPassWarning)
        self.assertRaises(getpass.GetPassWarning,e.enroll)
        self.new()
        self.inputs.side_effect=["new","ENROLL",""]
        self.assertRaises(e.SetupError,e.enroll)
        self.existing()
        self.hidden.side_effect=[OWNER,OTHER]
        self.assertRaises(e.SetupError,e.enroll)
        self.api.assert_not_called()
        self.request.assert_not_called()
        self.vault.seal.assert_not_called()

    def test_account_mismatch_aborts_before_contact(self):
        for bad in (dict(ACCOUNT,orgId="bad&org"),dict(ACCOUNT,partnerId=None),
                    dict(ACCOUNT,accountInfo=dict(accountLabel="Paid",phones=[dict(phoneNumber=LINE)])),
                    dict(ACCOUNT,accountInfo=dict(accountLabel="Shared",phones=[])),
                    dict(ACCOUNT,accountInfo=dict(accountLabel="Shared",phones=[dict(phoneNumber=OTHER)]))):
            self.existing()
            self.api.side_effect=[bad]
            self.assertRaises(e.SetupError,e.enroll)
        self.request.assert_not_called()
        self.vault.seal.assert_not_called()

    def test_unexpected_owner_line_or_subscriptions_fail_closed(self):
        for replies in ([dict(phone_numbers=[])],[dict(phone_numbers=[NUMBER,NUMBER])],
                        [dict(phone_numbers=[dict(NUMBER,line_type="SMS")])],
                        [dict(phone_numbers=[dict(NUMBER,line_status="FLAGGED")])],
                        [NUMBERS,dict(subscriptions=[{}])],[NUMBERS,dict(EMPTY,next_cursor="more")],
                        [NUMBERS,EMPTY,dict(contacts=[CONTACT,CONTACT])],
                        [NUMBERS,EMPTY,dict(contacts=[dict(contactPhone=OTHER)])],
                        [NUMBERS,EMPTY,dict(contacts=[CONTACT]),dict(contacts=[])],
                        [NUMBERS,EMPTY,dict(contacts=[CONTACT]),dict(contacts=[CONTACT]),
                         NUMBERS,dict(subscriptions=[{}])]):
            self.existing()
            self.api.reset_mock()
            self.request.side_effect=replies
            with self.assertRaises((e.SetupError,e.provider.Error)):
                e.enroll()
            self.api.assert_called_once_with(e._ACCOUNT,token=TOKEN)
        self.vault.seal.assert_not_called()

    def test_bad_verification_never_creates_an_account(self):
        self.new()
        self.api.side_effect=[{"sessionId":"synthetic-id"},{"needsSignup":False}]
        self.assertRaises(e.SetupError,e.enroll)
        self.assertEqual(self.api.call_count,2)
        self.request.assert_not_called()
        self.vault.seal.assert_not_called()

    def test_atomic_readback_and_diagnostics(self):
        self.vault.open_sealed.side_effect=lambda:b"wrong"
        self.assertRaises(e.SetupError,e.enroll)
        with (patch.object(e.sys,"argv",["enroll.py"]),patch.object(e.sys,"platform","darwin"),
              patch.object(e.sys,"flags",Mock(isolated=True)),patch.object(e.os,"geteuid",return_value=501),
              patch.object(e.os,"umask"),patch.object(e.sys.stdin,"isatty",return_value=True),
              patch.object(self.stream,"isatty",return_value=True),
              patch.object(e,"enroll",side_effect=ValueError(TOKEN))):
            self.assertEqual(e.main(),1)
        self.assertNotIn(TOKEN,self.stream.getvalue())


class Transport(unittest.TestCase):
    def test_fixed_origin_verified_tls_no_redirect_or_retry(self):
        with patch("socket.getaddrinfo",side_effect=AssertionError("No DNS")), \
             patch.object(e.http.client,"HTTPSConnection") as https:
            conn=https.return_value
            response=conn.getresponse.return_value
            response.status=200
            response.read.return_value=b'{"sessionId":"test"}'
            e._api(e._OTP,{"email":EMAIL})
            self.assertEqual(https.call_args.args,("prod.zero-service.linqapp.com",))
            tls=https.call_args.kwargs["context"]
            self.assertTrue(tls.check_hostname)
            self.assertEqual(tls.verify_mode,ssl.CERT_REQUIRED)
            self.assertIsNone(tls.keylog_filename)
            self.assertNotIn("Authorization",conn.request.call_args.kwargs["headers"])
            conn.set_debuglevel.assert_called_with(0)
            conn.close.assert_called_once()
            for status in (301,307,401,429,500):
                response.status=status
                conn.request.reset_mock()
                self.assertRaises(e.SetupError,e._api,e._ADD,CONTACT,token=TOKEN)
                conn.request.assert_called_once()
            self.assertRaises(e.SetupError,e._api,"/bad",{})
            self.assertRaises(e.SetupError,e._api,e._ACCOUNT,token=TOKEN+"\nheader")
            response.status=200
            response.read.return_value=b'{"a":1,"a":2}'
            self.assertRaises(e.provider.Error,e._api,e._ACCOUNT,token=TOKEN)


if __name__=="__main__":
    unittest.main()
