from django.core import mail
from django.core.mail import EmailMessage, get_connection
from django.test import TestCase, override_settings
from django.conf import settings


#
# Base class for both backends
#
class BaseBackendTestCase(TestCase):
    """
    Drives a Django EmailBackend completely in‐memory via the locmem backend.
    Subclasses must set:
      BACKEND_PATH = "my.module.path.to.HijackSMTPBackend" (or LogOnlySMTPBackend)
    """

    # must be overridden by subclasses:
    BACKEND_PATH = None

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if cls.BACKEND_PATH is None:
            raise RuntimeError("You must set BACKEND_PATH on %r" % cls)
        # Point Django at our custom backend
        cls.settings_override = override_settings(
            EMAIL_BACKEND=cls.BACKEND_PATH,
            # We also need to ensure that under the hood our custom backend
            # uses the locmem backend as its "real" transport.
            # We do this by telling it to wrap the locmem backend:
            BANDIT_REAL_EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
        )
        cls.settings_override.enable()

    @classmethod
    def tearDownClass(cls):
        cls.settings_override.disable()
        super().tearDownClass()

    def setUp(self):
        # Clear outbox
        mail.outbox.clear()

    def get_connection(self):
        """
        Return an instance of the custom backend under test.
        """
        return get_connection(self.BACKEND_PATH)

    def flush_mailbox(self):
        mail.outbox.clear()

    def get_mailbox_content(self):
        """
        Returns a list of django.core.mail.EmailMessage instances
        that have been "delivered" to locmem.
        """
        return list(mail.outbox)


#
# Tests for the HijackSMTPBackend
#
@override_settings(BANDIT_EMAIL="bandit@example.com")
@override_settings(ADMINS=(("Admin", "admin@example.com"),))
class HijackBackendTestCase(BaseBackendTestCase):
    BACKEND_PATH = "bandit.backends.smtp.HijackSMTPBackend"

    def assert_emails_are_hijacked(self, emails):
        num_sent = self.get_connection().send_messages(emails)
        # confirm send_messages count
        self.assertEqual(num_sent, len(emails))
        # inspect locmem outbox
        out = self.get_mailbox_content()
        self.assertEqual(len(out), len(emails))

        first = out[0]
        to_header = first.to  # this is a list of strings
        if isinstance(settings.BANDIT_EMAIL, (list, tuple)):
            expected = settings.BANDIT_EMAIL
        else:
            expected = [settings.BANDIT_EMAIL]
        self.assertEqual(to_header, expected)

    def test_basic_hijack(self):
        """Emails should be redirected to send to BANDIT_EMAIL."""
        emails = [
            EmailMessage("Subject", "Content", "from@example.com", ["to@example.com"])
        ]
        self.assert_emails_are_hijacked(emails)

    @override_settings(
        BANDIT_EMAIL=[
            "bandit@example.com",
            "accomplice@example.com",
            "Hijacker <hijacker@example.com>",
        ]
    )
    def test_send_to_multiple_bandits(self):
        """Emails should be redirected to all bandit emails."""
        emails = [
            EmailMessage("Subject", "Content", "from@example.com", ["to@example.com"])
        ]
        self.assert_emails_are_hijacked(emails)

    def test_hijack_cc(self):
        """Unapproved CC should also trigger hijack."""
        emails = [
            EmailMessage(
                "Subject",
                "Content",
                "from@example.com",
                to=["admin@example.com"],
                cc=["to@example.com"],
            )
        ]
        self.assert_emails_are_hijacked(emails)

    def test_hijack_bcc(self):
        """Unapproved BCC should also trigger hijack."""
        emails = [
            EmailMessage(
                "Subject",
                "Content",
                "from@example.com",
                to=["admin@example.com"],
                bcc=["to@example.com"],
            )
        ]
        self.assert_emails_are_hijacked(emails)

    def test_send_to_admins(self):
        """Admin‐only recipients should not be hijacked."""
        emails = [
            EmailMessage(
                "Subject", "Content", "from@example.com", ["admin@example.com"]
            )
        ]
        num_sent = self.get_connection().send_messages(emails)
        self.assertEqual(num_sent, 1)
        out = self.get_mailbox_content()
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0].to, ["admin@example.com"])

    def test_mixed_recipients(self):
        """Mixed admin + unapproved => hijacked."""
        emails = [
            EmailMessage(
                "Subject", "Content", "from@example.com", ["admin@example.com", "x@x.com"]
            )
        ]
        num_sent = self.get_connection().send_messages(emails)
        self.assertEqual(num_sent, 1)
        out = self.get_mailbox_content()
        # because x@x.com is unapproved, must redirect entire message
        self.assertEqual(out[0].to, ["bandit@example.com"])

    def test_whitelist_domain(self):
        """Domains in BANDIT_DOMAIN_WHITELIST should bypass hijack."""
        # let's pretend our settings module honors BANDIT_DOMAIN_WHITELIST
        with override_settings(BANDIT_DOMAIN_WHITELIST=["allowed.example.com"]):
            emails = [
                EmailMessage(
                    "Subject",
                    "Content",
                    "from@example.com",
                    ["user@allowed.example.com"],
                )
            ]
            num_sent = self.get_connection().send_messages(emails)
            self.assertEqual(num_sent, 1)
            out = self.get_mailbox_content()
            self.assertEqual(out[0].to, ["user@allowed.example.com"])

    @override_settings(BANDIT_REGEX_WHITELIST=["foo.*@example\\.org"])
    def test_whitelist_email_regex(self):
        """Emails matching regex whitelist bypass hijack."""
        emails = [
            EmailMessage(
                "Subject",
                "Content",
                "from@example.com",
                ["foo123@example.org"],
            )
        ]
        num_sent = self.get_connection().send_messages(emails)
        self.assertEqual(num_sent, 1)
        out = self.get_mailbox_content()
        self.assertEqual(out[0].to, ["foo123@example.org"])

    @override_settings(BANDIT_REGEX_WHITELIST=["foo.*@example\\.org"])
    def test_regex_not_passing(self):
        """Non‐matching regex => hijack."""
        emails = [
            EmailMessage(
                "Subject",
                "Content",
                "from@example.com",
                ["bar@example.org"],
            )
        ]
        num_sent = self.get_connection().send_messages(emails)
        self.assertEqual(num_sent, 1)
        out = self.get_mailbox_content()
        self.assertEqual(out[0].to, ["bandit@example.com"])


#
# Tests for the LogOnlySMTPBackend
#
@override_settings(BANDIT_EMAIL="bandit@example.com")
@override_settings(ADMINS=(("Admin", "admin@example.com"),))
class LogOnlyBackendTestCase(BaseBackendTestCase):
    BACKEND_PATH = "bandit.backends.smtp.LogOnlySMTPBackend"

    def assert_emails_are_only_logged(self, emails):
        num_sent = self.get_connection().send_messages(emails)
        self.assertEqual(num_sent, len(emails))
        out = self.get_mailbox_content()
        # LogOnly should never actually deliver unapproved mail:
        self.assertEqual(len(out), 0)

    def test_basic_logging(self):
        """Unapproved messages should not be delivered, only logged."""
        emails = [
            EmailMessage("Subject", "Content", "from@example.com", ["to@example.com"])
        ]
        self.assert_emails_are_only_logged(emails)

    @override_settings(
        BANDIT_EMAIL=[
            "bandit@example.com",
            "accomplice@example.com",
        ]
    )
    def test_multiple_bandits(self):
        """Still no real delivery for logged messages."""
        emails = [
            EmailMessage("Subject", "Content", "from@example.com", ["to@example.com"])
        ]
        self.assert_emails_are_only_logged(emails)

    def test_admins_are_sent(self):
        """Admin emails still go out for real."""
        emails = [
            EmailMessage("Subject", "Content", "from@example.com", ["admin@example.com"])
        ]
        num_sent = self.get_connection().send_messages(emails)
        self.assertEqual(num_sent, 1)
        out = self.get_mailbox_content()
        # Admin mail should be delivered
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0].to, ["admin@example.com"])

    def test_mixed_multiple(self):
        """
        When sending multiple messages: unapproved ones log-only, approved ones deliver.
        """
        msgs = [
            EmailMessage("S", "B", "from@", ["to@x.com"]),
            EmailMessage("S", "B", "from@", ["admin@example.com"]),
        ]
        num_sent = self.get_connection().send_messages(msgs)
        self.assertEqual(num_sent, 2)
        out = self.get_mailbox_content()
        # Only the admin message should have been delivered
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0].to, ["admin@example.com"])
