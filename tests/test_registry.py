import unittest

from helpers import *  # noqa: F401,F403  (sys.path)
from lost_code_cex_alerts import registry as reg

EXPECTED = {
    "BTC": "bitcoin/bitcoin", "ETH": "ethereum/go-ethereum", "SOL": "anza-xyz/agave",
    "LINK": "smartcontractkit/chainlink", "UNI": "Uniswap/v3-core", "AAVE": "aave/aave-v3-core",
    "ARB": "OffchainLabs/nitro", "OP": "ethereum-optimism/optimism", "SUI": "MystenLabs/sui",
    "AVAX": "ava-labs/avalanchego", "DOT": "paritytech/polkadot-sdk", "ATOM": "cosmos/cosmos-sdk",
    "NEAR": "near/nearcore", "LTC": "litecoin-project/litecoin", "DOGE": "dogecoin/dogecoin",
}


class RegistryTests(unittest.TestCase):
    def setUp(self):
        self.r = reg.load_registry()

    def test_has_15_tokens(self):
        self.assertEqual(len(self.r["tokens"]), 15)

    def test_expected_mappings(self):
        got = {t["symbol"]: t["repo"] for t in self.r["tokens"]}
        self.assertEqual(got, EXPECTED)

    def test_every_token_has_cexs(self):
        for t in self.r["tokens"]:
            self.assertTrue(t["cexs"], t["symbol"])
            for c in t["cexs"]:
                self.assertIn(c, {"Coinbase", "Kraken", "Binance", "OKX", "Bybit", "Gemini"})

    def test_select_filters_case_insensitively(self):
        self.assertEqual([t["symbol"] for t in reg.select(self.r, ["btc", "Eth"])], ["BTC", "ETH"])

    def test_select_unknown_raises(self):
        with self.assertRaises(reg.RegistryError):
            reg.select(self.r, ["NOPE"])

    def test_validate_rejects_bad_slug(self):
        with self.assertRaises(reg.RegistryError):
            reg.validate_registry({"tokens": [{"symbol": "X", "name": "X", "repo": "noslash", "cexs": ["OKX"]}]})

    def test_validate_rejects_duplicates(self):
        t = {"symbol": "X", "name": "X", "repo": "a/b", "cexs": ["OKX"]}
        with self.assertRaises(reg.RegistryError):
            reg.validate_registry({"tokens": [t, dict(t)]})

    def test_validate_rejects_empty(self):
        with self.assertRaises(reg.RegistryError):
            reg.validate_registry({"tokens": []})

    def test_by_repo_lowercased(self):
        self.assertIn("uniswap/v3-core", reg.by_repo(self.r))


if __name__ == "__main__":
    unittest.main()
