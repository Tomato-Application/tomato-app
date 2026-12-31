import unittest
from unittest.mock import patch

from gateway.server import verify_admin_token


class GatewayAuthorizationTests(unittest.TestCase):
    @patch("gateway.server.jwks_client")
    @patch("gateway.server.jwt.decode")
    def test_accepts_valid_federated_admin_id_token(self, decode, jwks):
        jwks.return_value.get_signing_key_from_jwt.return_value.key = "public-key"
        decode.return_value = {
            "sub": "admin-subject",
            "token_use": "id",
            "cognito:groups": ["us-east-1_NYqK3xkbc_TomatoIdentityCenter"],
            "identities": [{
                "providerName": "TomatoIdentityCenter",
                "providerType": "SAML",
            }],
        }
        claims = verify_admin_token("signed-token")
        self.assertEqual(claims["sub"], "admin-subject")
        decode.assert_called_once()

    @patch("gateway.server.jwks_client")
    @patch("gateway.server.jwt.decode")
    def test_rejects_non_admin_group(self, decode, jwks):
        jwks.return_value.get_signing_key_from_jwt.return_value.key = "public-key"
        decode.return_value = {
            "sub": "other-subject",
            "token_use": "id",
            "cognito:groups": ["some-other-group"],
            "identities": [{
                "providerName": "TomatoIdentityCenter",
                "providerType": "SAML",
            }],
        }
        with self.assertRaises(PermissionError):
            verify_admin_token("signed-token")

    @patch("gateway.server.jwks_client")
    @patch("gateway.server.jwt.decode")
    def test_rejects_other_identity_provider(self, decode, jwks):
        jwks.return_value.get_signing_key_from_jwt.return_value.key = "public-key"
        decode.return_value = {
            "sub": "other-subject",
            "token_use": "id",
            "cognito:groups": ["us-east-1_NYqK3xkbc_TomatoIdentityCenter"],
            "identities": [{
                "providerName": "OtherProvider",
                "providerType": "SAML",
            }],
        }
        with self.assertRaises(PermissionError):
            verify_admin_token("signed-token")

    def test_rejects_oversized_token_before_jwks_lookup(self):
        with self.assertRaises(ValueError):
            verify_admin_token("x" * 17000)


if __name__ == "__main__":
    unittest.main()
