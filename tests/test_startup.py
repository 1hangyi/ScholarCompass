"""Startup diagnostics without opening sockets or loading a model."""
from contextlib import redirect_stderr
import errno
import io
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import web


class StartupTests(unittest.TestCase):
    def test_busy_port_reports_requested_url_and_another_port_option(self):
        for error_number in (errno.EADDRINUSE, 10048):
            with self.subTest(errno=error_number):
                message = io.StringIO()
                with patch.object(sys, "argv", ["web.py", "--port", "8899"]), \
                        patch.object(web, "serve", side_effect=OSError(error_number, "Address already in use")), \
                        redirect_stderr(message):
                    result = web.main()
                self.assertEqual(result, 2)
                self.assertIn("127.0.0.1:8899", message.getvalue())
                self.assertIn("--port", message.getvalue())
                self.assertNotIn("Traceback", message.getvalue())

    def test_other_socket_errors_are_not_misreported_as_busy_ports(self):
        failure = OSError(errno.EACCES, "Permission denied")
        with patch.object(sys, "argv", ["web.py"]), \
                patch.object(web, "serve", side_effect=failure), \
                self.assertRaises(OSError) as raised:
            web.main()
        self.assertIs(raised.exception, failure)

    def test_normal_server_exit_reports_success(self):
        with patch.object(sys, "argv", ["web.py"]), patch.object(web, "serve") as serve:
            self.assertEqual(web.main(), 0)
        self.assertEqual(serve.call_args.args[0].port, 8877)
        self.assertIsNone(serve.call_args.args[1])


if __name__ == "__main__":
    unittest.main()
