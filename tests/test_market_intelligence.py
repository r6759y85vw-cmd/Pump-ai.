import unittest

from market_intelligence import MarketIntelligenceAgent


class MarketIntelligenceTests(unittest.TestCase):
    def setUp(self):
        self.agent = MarketIntelligenceAgent()
        self.market = {
            "price_usd": 1.0,
            "liquidity_usd": 10_000.0,
            "volume_5m_usd": 2_000.0,
            "buys_5m": 60,
            "sells_5m": 40,
            "buy_ratio": 0.60,
            "change_5m": 2.0,
        }

    def test_first_snapshot_waits_for_comparison(self):
        result = self.agent.observe("mint-a", self.market, 100.0)
        self.assertEqual(result.decision, "WAIT")

    def test_stable_market_passes(self):
        self.agent.observe("mint-a", self.market, 100.0)
        result = self.agent.observe("mint-a", self.market, 110.0)
        self.assertEqual(result.decision, "PASS")

    def test_liquidity_drop_blocks(self):
        self.agent.observe("mint-a", self.market, 100.0)
        current = dict(self.market, liquidity_usd=8_900.0)
        result = self.agent.observe("mint-a", current, 110.0)
        self.assertEqual(result.decision, "BLOCK")
        self.assertTrue(any("liquidity dropped" in x for x in result.reasons))

    def test_seller_pressure_and_falling_price_blocks(self):
        self.agent.observe("mint-a", self.market, 100.0)
        current = dict(
            self.market, price_usd=0.94, buys_5m=30, sells_5m=70,
            buy_ratio=0.30,
        )
        result = self.agent.observe("mint-a", current, 110.0)
        self.assertEqual(result.decision, "BLOCK")

    def test_seller_pressure_without_price_fall_is_watch(self):
        self.agent.observe("mint-a", self.market, 100.0)
        current = dict(self.market, buys_5m=30, sells_5m=70, buy_ratio=0.30)
        result = self.agent.observe("mint-a", current, 110.0)
        self.assertEqual(result.decision, "WATCH")

    def test_stale_observation_resets_baseline(self):
        self.agent.observe("mint-a", self.market, 100.0)
        result = self.agent.observe("mint-a", self.market, 300.0)
        self.assertEqual(result.decision, "WAIT")

    def test_invalid_market_data_is_rejected(self):
        with self.assertRaises(ValueError):
            self.agent.observe("mint-a", dict(self.market, buy_ratio=1.5), 100.0)

    def test_mints_have_independent_history(self):
        self.agent.observe("mint-a", self.market, 100.0)
        result = self.agent.observe("mint-b", self.market, 110.0)
        self.assertEqual(result.decision, "WAIT")


if __name__ == "__main__":
    unittest.main()
