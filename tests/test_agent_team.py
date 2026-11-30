import unittest

from agent_team import (
    MarketScannerAgent,
    PortfolioManagerAgent,
    RiskManagerAgent,
)


class AgentTeamTests(unittest.TestCase):
    def setUp(self):
        self.token = {"mint": "mint-123", "symbol": "TEST"}
        self.market = {
            "score": 62,
            "liquidity_usd": 2500.0,
            "volume_5m_usd": 1200.0,
            "buys_5m": 32,
            "sells_5m": 18,
            "buy_ratio": 0.64,
            "change_5m": 4.2,
            "price_usd": 0.0000123,
            "warnings": ["holder distribution not checked"],
        }
        self.ai = {
            "status": "ok",
            "approved": True,
            "confidence": 72,
            "risk_level": "medium",
        }
        self.holder = {"available": True, "approved": True}

    def test_scanner_accepts_valid_snapshot(self):
        snapshot, decision = MarketScannerAgent().inspect(self.token, self.market)
        self.assertIsNotNone(snapshot)
        self.assertTrue(decision.approved)
        self.assertEqual(snapshot.mint, "mint-123")

    def test_scanner_blocks_missing_mint(self):
        snapshot, decision = MarketScannerAgent().inspect({}, self.market)
        self.assertIsNone(snapshot)
        self.assertEqual(decision.decision, "BLOCK")

    def test_scanner_blocks_invalid_price(self):
        market = dict(self.market, price_usd=0)
        snapshot, decision = MarketScannerAgent().inspect(self.token, market)
        self.assertIsNone(snapshot)
        self.assertEqual(decision.decision, "BLOCK")

    def test_risk_manager_passes_valid_candidate(self):
        snapshot, _ = MarketScannerAgent().inspect(self.token, self.market)
        decision = RiskManagerAgent().evaluate(snapshot, self.ai, self.holder)
        self.assertTrue(decision.approved)

    def test_risk_manager_blocks_ai_failure(self):
        snapshot, _ = MarketScannerAgent().inspect(self.token, self.market)
        decision = RiskManagerAgent().evaluate(snapshot, dict(self.ai, status="api_error"), self.holder)
        self.assertFalse(decision.approved)
        self.assertTrue(any("unavailable" in reason for reason in decision.reasons))

    def test_risk_manager_blocks_unavailable_holder_report(self):
        snapshot, _ = MarketScannerAgent().inspect(self.token, self.market)
        decision = RiskManagerAgent().evaluate(
            snapshot, self.ai, {"available": False, "approved": False}
        )
        self.assertFalse(decision.approved)
        self.assertTrue(any("holder report is unavailable" in reason for reason in decision.reasons))

    def test_risk_manager_blocks_holder_rejection(self):
        snapshot, _ = MarketScannerAgent().inspect(self.token, self.market)
        decision = RiskManagerAgent().evaluate(
            snapshot, self.ai, {"available": True, "approved": False}
        )
        self.assertFalse(decision.approved)
        self.assertTrue(any("holder analysis did not approve" in reason for reason in decision.reasons))

    def test_risk_manager_blocks_low_liquidity(self):
        market = dict(self.market, liquidity_usd=499)
        snapshot, _ = MarketScannerAgent().inspect(self.token, market)
        decision = RiskManagerAgent().evaluate(snapshot, self.ai, self.holder)
        self.assertFalse(decision.approved)

    def test_portfolio_manager_validates_snapshot(self):
        portfolio = {
            "balance": 20.0, "invested": 5.0, "value": 5.2,
            "realized": 1.0, "unrealized": 0.2, "open_count": 1,
        }
        self.assertTrue(PortfolioManagerAgent().summarize(portfolio).approved)

    def test_portfolio_manager_blocks_missing_data(self):
        decision = PortfolioManagerAgent().summarize({"balance": 20.0})
        self.assertFalse(decision.approved)


if __name__ == "__main__":
    unittest.main()
