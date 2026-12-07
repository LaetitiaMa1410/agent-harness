import sys
import time
import unittest
from pathlib import Path

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa

sys.path.insert(0, str(Path(__file__).resolve().parent))
from entra_auth import EntraConfig, EntraTokenVerifier, extra_apps  # noqa: E402

TENANT, CLIENT = "11111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222"
CFG = EntraConfig(tenant_id=TENANT, client_id=CLIENT)
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


DEMO_TENANT, DEMO_CLIENT = "33333333-3333-3333-3333-333333333333", "44444444-4444-4444-4444-444444444444"
DEMO = EntraConfig(tenant_id=DEMO_TENANT, client_id=DEMO_CLIENT)
DEMO_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


class FakeJwks:
    def __init__(self, key):
        self.key = key

    def get_signing_key_from_jwt(self, token):
        return type("K", (), {"key": self.key.public_key()})()


JWKS = {TENANT: FakeJwks(KEY), DEMO_TENANT: FakeJwks(DEMO_KEY)}


def token(key=KEY, **over):
    now = int(time.time())
    claims = {"iss": CFG.issuer, "aud": CLIENT, "tid": TENANT, "iat": now, "exp": now + 600, "scp": "Jobs.Run",
              "roles": ["Jobs.Operator"], "oid": "o1", "preferred_username": "dev@example.com", "azp": "cli"}
    claims.update(over)
    return jwt.encode({k: v for k, v in claims.items() if v is not None}, key, algorithm="RS256")


class VerifierTest(unittest.TestCase):
    def setUp(self):
        self.v = EntraTokenVerifier(CFG, jwks_clients=JWKS)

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


def demo_token(key=DEMO_KEY, **over):
    return token(key=key, **{"iss": DEMO.issuer, "aud": DEMO_CLIENT, "tid": DEMO_TENANT,
                             "preferred_username": "admin@demo.example", **over})


class ExtraTenantTest(unittest.TestCase):
    def setUp(self):
        self.v = EntraTokenVerifier(CFG, extra=[DEMO], jwks_clients=JWKS)

    def test_extra_app_token_maps_to_service_scope(self):
        t = self.v.verify_sync(demo_token())
        self.assertEqual(t.scopes, [CFG.full_scope])
        self.assertEqual((t.claims["caller"], t.claims["tid"]), ("admin@demo.example", DEMO_TENANT))
        self.assertIsNotNone(self.v.verify_sync(token()))

    def test_rejects_mixed_or_untrusted(self):
        cases = {
            "demo claims, primary tenant key": demo_token(key=KEY),
            "demo tenant, primary audience": demo_token(aud=CLIENT),
            "primary tenant, demo audience": token(aud=DEMO_CLIENT),
            "demo tenant, primary issuer": demo_token(iss=CFG.issuer),
            "demo token without role": demo_token(roles=[]),
            "demo token without scope": demo_token(scp="User.Read"),
        }
        for name, t in cases.items():
            with self.subTest(name):
                self.assertIsNone(self.v.verify_sync(t))

    def test_without_extra_the_demo_token_is_rejected(self):
        self.assertIsNone(EntraTokenVerifier(CFG, jwks_clients=JWKS).verify_sync(demo_token()))

    def test_extra_apps_parsing(self):
        self.assertEqual(extra_apps(None), [])
        self.assertEqual(extra_apps(f" {DEMO_TENANT}:{DEMO_CLIENT.upper()} , "), [DEMO])
        for bad in ("nocolon", f"{DEMO_TENANT}:", "a:b", f"{DEMO_TENANT}:{DEMO_CLIENT}:x"):
            with self.subTest(bad), self.assertRaises(ValueError):
                extra_apps(bad)


if __name__ == "__main__":
    unittest.main()
