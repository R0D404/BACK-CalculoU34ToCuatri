import unittest

from app.engines.rational_model import calculate_rational_peak_flow
from app.engines.risk_classifier import classify_risk
from app.engines.scs_cn_model import calculate_scs_cn


class TestDev2Engines(unittest.TestCase):
    def test_scs_cn_runoff(self):
        res = calculate_scs_cn(curve_number=80, precipitation_mm=100.0)
        self.assertGreater(res["q_mm"], 0.0)
        self.assertAlmostEqual(res["s_mm"], 63.5, places=2)
        self.assertAlmostEqual(res["ia_mm"], 12.7, places=2)

    def test_scs_cn_no_runoff_below_ia(self):
        res = calculate_scs_cn(curve_number=70, precipitation_mm=10.0)
        self.assertEqual(res["q_mm"], 0.0)

    def test_rational_peak_flow(self):
        qp = calculate_rational_peak_flow(runoff_coeff_c=0.6, intensity_mm_h=50.0, area_ha=12.0)
        self.assertAlmostEqual(qp, 1.0, places=5)

    def test_risk_classifier_levels(self):
        low = classify_risk(runoff_depth_mm=5.0, slope_deg=2.0)
        self.assertEqual(low["overall_risk"], "low")

        high = classify_risk(runoff_depth_mm=70.0, slope_deg=18.0)
        self.assertEqual(high["flood_risk"], "high")
        self.assertEqual(high["erosion_risk"], "high")
        self.assertEqual(high["overall_risk"], "high")


if __name__ == "__main__":
    unittest.main()
