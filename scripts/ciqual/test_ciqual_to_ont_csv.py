from __future__ import annotations

import csv
import tempfile
import unittest
from pathlib import Path

from ciqual_to_ont_csv import convert


class CiqualConverterTest(unittest.TestCase):
    def test_converts_english_and_native_french_names_and_nullable_values(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "source"
            out = Path(tmp) / "out"
            root.mkdir()
            (root / "alim_2025_11_03.xml").write_text("""<root>
              <alim><alim_code>100</alim_code><alim_nom_fr>Pommes</alim_nom_fr>
                <alim_nom_eng>Apples</alim_nom_eng><alim_nom_sci>Malus domestica</alim_nom_sci>
                <alim_grp_code>01</alim_grp_code></alim>
            </root>""", encoding="utf-8")
            (root / "alim_grp_2025_11_03.xml").write_text("""<root>
              <grp><alim_grp_code>01</alim_grp_code><alim_grp_nom_fr>Fruits</alim_grp_nom_fr>
                <alim_grp_nom_eng>Fruit</alim_grp_nom_eng></grp>
            </root>""", encoding="utf-8")
            (root / "const_2025_11_03.xml").write_text("""<root>
              <const><const_code>1</const_code><const_nom_fr>Énergie (kcal/100 g)</const_nom_fr>
                <const_nom_eng>Energy</const_nom_eng><code_INFOODS>ENERC_KCAL</code_INFOODS></const>
              <const><const_code>2</const_code><const_nom_fr>Protéines (g/100 g)</const_nom_fr>
                <const_nom_eng>Protein</const_nom_eng><code_INFOODS>PROCNT</code_INFOODS></const>
                <const>
                  <const_code>3</const_code>
                  <const_nom_fr>Sodium (g/100 g)</const_nom_fr>
                  <const_nom_eng>Sodium</const_nom_eng>
                  <code_INFOODS>NA</code_INFOODS>
                </const>
            </root>""", encoding="utf-8")
            (root / "sources_2025_11_03.xml").write_text("""<root>
              <source><source_code>9</source_code><ref_citation>Test reference</ref_citation></source>
            </root>""", encoding="utf-8")
            (root / "compo_2025_11_03.xml").write_text("""<root>
              <compo><alim_code>100</alim_code><const_code>1</const_code>
                <teneur>52</teneur><min>48</min><max>56</max>
                <code_confiance>A</code_confiance><source_code>9</source_code></compo>
              <compo><alim_code>100</alim_code><const_code>2</const_code>
                <teneur>-</teneur><min>-</min><max>-</max><code_confiance></code_confiance></compo>
                <compo>
                  <alim_code>100</alim_code>
                  <const_code>3</const_code>
                  <teneur>0.5</teneur>
                  <min>0.4</min>
                  <max>0.6</max>
                  <code_confiance>A</code_confiance>
                  <source_code>9</source_code>
                </compo>
            </root>""", encoding="utf-8")

            stats = convert(root, out)
            self.assertEqual(stats["foods"], 1)
            self.assertEqual(stats["nutrients"], 2)

            with (out / "food.csv").open(encoding="utf-8", newline="") as fh:
                food = next(csv.DictReader(fh))
            self.assertEqual(food["id"], "40000000")
            self.assertEqual(food["description"], "Apples")

            with (out / "food_translation.csv").open(encoding="utf-8", newline="") as fh:
                translation = next(csv.DictReader(fh))
            self.assertEqual(translation["description"], "Pommes")
            self.assertEqual(translation["source"], "native")

            with (out / "food_nutrient.csv").open(encoding="utf-8", newline="") as fh:
                nutrient = next(csv.DictReader(fh))
            self.assertEqual(nutrient["nutrient_id"], "1")
            self.assertAlmostEqual(float(nutrient["amount"]), 52.0)
            self.assertAlmostEqual(float(nutrient["min"]), 48.0)
            self.assertAlmostEqual(float(nutrient["max"]), 56.0)
            self.assertIn("Test reference", nutrient["reference"])

            with (out / "food_nutrient.csv").open(
                encoding="utf-8", newline=""
            ) as fh:
                nutrient_rows = list(csv.DictReader(fh))

            sodium = next(
                row for row in nutrient_rows
                if row["nutrient_id"] == "12"
            )

            self.assertAlmostEqual(float(sodium["amount"]), 500.0)
            self.assertAlmostEqual(float(sodium["min"]), 400.0)
            self.assertAlmostEqual(float(sodium["max"]), 600.0)

            with (out / "nutrient_mapping.csv").open(
                encoding="utf-8", newline=""
            ) as fh:
                mapping_rows = list(csv.DictReader(fh))

            sodium_mapping = next(
                row for row in mapping_rows
                if row["source_component_code"] == "3"
            )

            self.assertAlmostEqual(
                float(sodium_mapping["unit_factor"]), 1000.0
            )

if __name__ == "__main__":
    unittest.main()
