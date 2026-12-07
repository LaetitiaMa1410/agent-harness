import sys
import time
import unittest
from pathlib import Path

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa

sys.path.insert(0, str(Path(__file__).resolve().parent))
from entra_auth import EntraConfig, EntraTokenVerifier  # noqa: E402

TENANT, CLIENT = "11111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222"
CFG = EntraConfig(tenant_id=TENANT, client_id=CLIENT)
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


class FakeJwks:
    def get_signing_key_from_jwt(self, token):
        return type("K", (), {"key": KEY.public_key()})()


def token(key=KEY, **over):
    now = int(time.time())
    claims = {"iss": CFG.issuer, "aud": CLIENT, "tid": TENANT, "iat": now, "exp": now + 600, "scp": "Jobs.Run",
              "roles": ["Jobs.Operator"], "oid": "o1", "preferred_username": "dev@example.com", "azp": "cli"}
    claims.update(over)
    return jwt.encode({k: v for k, v in claims.items() if v is not None}, key, algorithm="RS256")


class VerifierTest(unittest.TestCase):
    def setUp(self):
        self.v = EntraTokenVerifier(CFG, jwks_client=FakeJwks())

    def test_valid_token(self):
        t = self.v.verify_sync(token())
        self.assertEqual(t.scopes, [f"api://{CLIENT}/Jobs.Run"])
        self.assertEqual(t.claims["caller"], "dev@example.com")
        self.assertIsNotNone(self.v.verify_sync(token(aud=f"api://{CLIENT}")))

    def test_rejects(self):
        cases = {
            "other signer": token(key=OTHER_KEY),
            "other audience": token(aud="api://someone-else"),
            "other issuer": token(iss="https://login.microsoftonline.com/other/v2.0"),
            "other tenant": token(tid="other"),
            "expired": token(exp=int(time.time()) - 3600),
            "no scope": token(scp="User.Read"),
            "no role": token(roles=[]),
            "app-only token without scp": token(scp=None),
            "garbage": "not-a-jwt",
        }
        for name, t in cases.items():
            with self.subTest(name):
                self.assertIsNone(self.v.verify_sync(t))

    def test_config_from_env(self):
        self.assertIsNone(EntraConfig.from_env({}))
        self.assertEqual(EntraConfig.from_env({"ENTRA_TENANT_ID": TENANT, "ENTRA_CLIENT_ID": CLIENT}), CFG)
        with self.assertRaises(ValueError):
            EntraConfig.from_env({"ENTRA_CLIENT_ID": CLIENT})


if __name__ == "__main__":
    unittest.main()
