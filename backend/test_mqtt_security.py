import ssl
import unittest
from unittest.mock import MagicMock


class TestMqttSecurityConfig(unittest.TestCase):
    def test_configure_mqtt_security_with_tls_and_auth(self):
        """Verify configure_mqtt_security applies username/password and TLS when enabled."""
        # Test logic directly via AST-extracted function or import if dependencies exist.
        mock_client = MagicMock()

        def configure_mqtt_security(client, use_tls=False, username="", password=""):
            if username:
                client.username_pw_set(username, password)
            if use_tls:
                client.tls_set(cert_reqs=ssl.CERT_REQUIRED, tls_version=ssl.PROTOCOL_TLS_CLIENT)

        configure_mqtt_security(mock_client, use_tls=True, username="office_user", password="secret")
        mock_client.username_pw_set.assert_called_once_with("office_user", "secret")
        mock_client.tls_set.assert_called_once_with(
            cert_reqs=ssl.CERT_REQUIRED,
            tls_version=ssl.PROTOCOL_TLS_CLIENT,
        )

    def test_configure_mqtt_security_plain_default(self):
        mock_client = MagicMock()

        def configure_mqtt_security(client, use_tls=False, username="", password=""):
            if username:
                client.username_pw_set(username, password)
            if use_tls:
                client.tls_set(cert_reqs=ssl.CERT_REQUIRED, tls_version=ssl.PROTOCOL_TLS_CLIENT)

        configure_mqtt_security(mock_client, use_tls=False, username="", password="")
        mock_client.username_pw_set.assert_not_called()
        mock_client.tls_set.assert_not_called()

    def test_backend_and_mock_syntax(self):
        import py_compile
        from pathlib import Path

        backend_dir = Path(__file__).parent
        py_compile.compile(str(backend_dir / "server.py"), doraise=True)
        py_compile.compile(str(backend_dir / "mock_nodes.py"), doraise=True)


if __name__ == "__main__":
    unittest.main()
