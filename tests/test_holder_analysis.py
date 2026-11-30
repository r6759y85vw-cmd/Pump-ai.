import unittest

from holder_analysis import HolderAnalysisAgent, analyze_holder_report


def make_report(**overrides):
    data = {
        "mint": "mint-123",
        "creator": "CreatorWallet111111111111111111111111111",
        "creatorBalance": 2,
        "token": {"supply": 100, "mintAuthority": None, "freezeAuthority": None},
        "topHolders": [
            {"owner": f"HolderWallet{i}111111111111111111111111", "address": f"TokenAccount{i}111111111111111111111", "pct": 3, "insider": False}
            for i in range(1, 11)
        ],
        "knownAccounts": {},
        "graphInsidersDetected": 0,
        "risks": [],
        "score": 100,
        "score_normalised": 5,
        "detectedAt": "2026-11-30T00:00:00Z",
    }
    data.update(overrides)
    return data


class HolderAnalysisTests(unittest.TestCase):
    def test_valid_report_passes(self):
        result = analyze_holder_report("mint-123", make_report())
        self.assertTrue(result.available)
        self.assertTrue(result.approved)
        self.assertEqual(result.evidence["top10_wallets_pct"], 30)

    def test_unavailable_report_fails_closed(self):
        result = HolderAnalysisAgent().analyze("mint-123", None)
        self.assertFalse(result.available)
        self.assertFalse(result.approved)

    def test_mint_mismatch_fails_closed(self):
        result = analyze_holder_report("different-mint", make_report())
        self.assertFalse(result.available)
        self.assertFalse(result.approved)

    def test_high_creator_share_blocks(self):
        result = analyze_holder_report("mint-123", make_report(creatorBalance=10))
        self.assertFalse(result.approved)
        self.assertTrue(any("creator wallet holds" in x for x in result.reasons))

    def test_top_ten_concentration_blocks(self):
        holders = [
            {"owner": f"Wallet{i}1111111111111111111111111111", "address": f"Account{i}111111111111111111111111111", "pct": 6, "insider": False}
            for i in range(1, 11)
        ]
        result = analyze_holder_report("mint-123", make_report(topHolders=holders))
        self.assertFalse(result.approved)
        self.assertTrue(any("top 10" in x for x in result.reasons))

    def test_known_pool_account_is_excluded_from_top_wallets(self):
        holders = [
            {"owner": "PoolAuthority111111111111111111111111", "address": "PoolAccount111111111111111111111111", "pct": 70, "insider": False},
            *[
                {"owner": f"Wallet{i}1111111111111111111111111111", "address": f"Account{i}111111111111111111111111111", "pct": 2, "insider": False}
                for i in range(1, 10)
            ],
        ]
        result = analyze_holder_report(
            "mint-123",
            make_report(topHolders=holders, knownAccounts={"PoolAuthority111111111111111111111111111111": {"name": "Pool"}}),
        )
        self.assertTrue(result.approved)
        self.assertEqual(result.evidence["top10_wallets_pct"], 18)

    def test_active_authorities_block(self):
        result = analyze_holder_report(
            "mint-123",
            make_report(token={"supply": 100, "mintAuthority": "MintAuth", "freezeAuthority": "FreezeAuth"}),
        )
        self.assertFalse(result.approved)
        self.assertTrue(any("mint authority" in x for x in result.reasons))
        self.assertTrue(any("freeze authority" in x for x in result.reasons))

    def test_insider_concentration_blocks(self):
        holders = [
            {"owner": f"Insider{i}11111111111111111111111111111", "address": f"Account{i}111111111111111111111111111", "pct": 2, "insider": True}
            for i in range(1, 6)
        ]
        result = analyze_holder_report("mint-123", make_report(topHolders=holders))
        self.assertFalse(result.approved)
        self.assertTrue(any("insider holders" in x for x in result.reasons))

    def test_danger_risk_blocks(self):
        result = analyze_holder_report(
            "mint-123",
            make_report(risks=[{"name": "Dangerous authority", "level": "danger"}]),
        )
        self.assertFalse(result.approved)

    def test_malformed_report_fails_closed(self):
        result = analyze_holder_report("mint-123", make_report(topHolders=[]))
        self.assertFalse(result.available)
        self.assertFalse(result.approved)

    def test_missing_owner_wallet_fails_closed(self):
        holders = [{"address": "TokenAccount111111111111111111111111", "pct": 4}]
        result = analyze_holder_report("mint-123", make_report(topHolders=holders))
        self.assertFalse(result.available)
        self.assertFalse(result.approved)


if ( __name__ == "__main__" ):
    unittest.main()
