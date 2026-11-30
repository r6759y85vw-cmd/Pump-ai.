import unittest
from market_intelligence import MarketIntelligenceAgent


class MarketIntelligenceTests(unittest.TestCase):
    def setUp(self):
        self.agent = MarketIntelligenceAgent()
        self.market = {"price_usd": 1.0, "liquidity_usd": 10000.0,
                       "volume_5m_usd": 2000.0, "buys_5m": 60,
                       "sells_5m": 40, "buy_ratio": 0.60, "change_5m": 2.0}

    def test_first_snapshot_waits(self):
        self.assertEqual(self.agent.observe("a", self.market, 100).decision, "WAIT")

    def test_stable_market_passes(self):
        self.agent.observe("a", self.market, 100)
        self.assertEqual(self.agent.observe("a", self.market, 110).decision, "PASS")

    def test_liquidity_drop_blocks(self):
        self.agent.observe("a", self.market, 100)
        result = self.agent.observe("a", dict(self.market, liquidity_usd=8900), 110)
        self.assertEqual(result.decision, "BLOCK")
        self.assertTrue(any("liquidity dropped" in x for x in result.reasons))

    def test_seller_pressure_and_falling_price_blocks(self):
        self.agent.observe("a", self.market, 100)
        current = dict(self.market, price_usd=0.94, buys_5m=30, sells_5m=70, buy_ratio=0.30)
        self.assertEqual(self.agent.observe("a", current, 110).decision, "BLOCK")

    def test_seller_pressure_without_price_fall_is_watch(self):
        self.agent.observe("a", self.market, 100)
        current = dict(self.market, buys_5m=30, sells_5m=70, buy_ratio=0.30)
        self.assertEqual(self.agent.observe("a", current, 110).decision, "WATCH")

    def test_stale_observation_resets(self):
        self.agent.observe("a", self.market, 100)
        self.assertEqual(self.agent.observe("a", self.market, 300).decision, "WAIT")

    def test_invalid_market_data_rejected(self):
        with self.assertRaises(ValueError):
            self.agent.observe("a", dict(self.market, buy_ratio=1.5), 100)

    def test_mints_have_independent_history(self):
        self.agent.observe("a", self.market, 100)
        self.assertEqual(self.agent.observe("b", self.market, 110).decision, "WAIT")

    def test_third_snapshot_reports_acceleration(self):
        self.agent.observe("a", self.market, 100)
        self.agent.observe("a", dict(self.market, buys_5m=65, sells_5m=42), 112)
        result = self.agent.observe("a", dict(self.market, buys_5m=66, sells_5m=55), 124)
        self.assertIn("buy_acceleration_per_min2", result.evidence)
        self.assertIn("sell_acceleration_per_min2", result.evidence)
        self.assertGreater(result.evidence["sell_acceleration_per_min2"], 0)

    def test_accelerating_sells_and_slowing_buys_raise_watch(self):
        self.agent.observe("a", self.market, 100)
        self.agent.observe("a", dict(self.market, buys_5m=70, sells_5m=42), 112)
        result = self.agent.observe("a", dict(self.market, buys_5m=71, sells_5m=60), 124)
        self.assertEqual(result.decision, "WATCH")
        self.assertTrue(any("accelerating" in x for x in result.reasons))

    def test_forget_clears_history(self):
        self.agent.observe("a", self.market, 100)
        self.agent.observe("a", self.market, 112)
        self.agent.observe("a", self.market, 124)
        self.agent.forget("a")
        self.assertEqual(self.agent.observe("a", self.market, 130).decision, "WAIT")


if __name__ == "__main__":
    unittest.main()
