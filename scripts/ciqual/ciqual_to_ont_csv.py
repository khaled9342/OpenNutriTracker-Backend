#!/usr/bin/env python3
"""Convert the official Anses-Ciqual 2025 XML export into OpenNutriTracker CSVs.

Use the XML bundle rather than Excel because it includes English food names
and source-confidence metadata. French food/category names are imported as
native translations. Missing, trace, censored ("<x"), and unknown values
remain absent; they are never coerced to zero. Nutrients are per 100 g.

Dataset: Anses. 2025. Table de composition nutritionnelle des aliments
Ciqual 2025. https://doi.org/10.57745/RDMHWY
Licence Ouverte 2.0; attribution is emitted in food_source.csv.

Food IDs: 40M+. food_nutrient IDs: 50M+.
"""

from __future__ import annotations

import argparse
import csv
import re
import sys
import unicodedata
import xml.etree.ElementTree as ET
from pathlib import Path

FOOD_ID_BASE = 40_000_000
NUTRIENT_ID_BASE = 50_000_000
CATEGORY_ID_BASE = 40_000

# INFOODS identifiers are preferred; only equivalent canonical definitions
# are included. In particular, vitamin A is RAE (not retinol alone).
INFOODS_MAPPING = {
    1: {"ENERC_KCAL"},
    2: {"CHOAVL"},
    3: {"FAT"},
    4: {"PROCNT"},
    5: {"SUGAR"},
    6: {"FASAT"},
    7: {"FIBTG"},
    8: {"FAMS"},
    9: {"FAPU"},
    10: {"FATRN"},
    11: {"CHOL"},
    12: {"NA"},
    13: {"K"},
    14: {"MG"},
    15: {"CA"},
    16: {"FE"},
    17: {"ZN"},
    18: {"P"},
    19: {"VITA_RAE"},
    20: {"VITC"},
    21: {"VITD"},
    22: {"VITB6"},
    23: {"VITB12"},
    24: {"NIA"},
}

# Exact normalized labels are a fallback only when no INFOODS tag matches.
LABEL_HINTS = {
    1: {"energie reglement ue n 1169 2011", "energy regulation eu 1169 2011"},
    2: {"glucides", "available carbohydrates"},
    3: {"lipides", "total fat"},
    4: {"proteines", "protein"},
    5: {"sucres", "sugars"},
    6: {"acides gras satures", "saturated fatty acids"},
    7: {"fibres alimentaires", "dietary fibre", "dietary fiber"},
    8: {"acides gras monoinsatures", "monounsaturated fatty acids"},
    9: {"acides gras polyinsatures", "polyunsaturated fatty acids"},
    10: {"acides gras trans", "trans fatty acids"},
    11: {"cholesterol"},
    12: {"sodium"},
    13: {"potassium"},
    14: {"magnesium"},
    15: {"calcium"},
    16: {"fer", "iron"},
    17: {"zinc"},
    18: {"phosphore", "phosphorus"},
    19: {"activite vitaminique a en equivalent retinol", "vitamin a activity in retinol equivalents"},
    20: {"vitamine c", "vitamin c"},
    21: {"vitamine d", "vitamin d"},
    22: {"vitamine b6"},
    23: {"vitamine b12"},
    24: {"vitamine b3", "niacine", "vitamin b3", "niacin"},
}


# Canonical units used by OpenNutriTracker.
CANONICAL_UNITS = {
    1: "KCAL",
    2: "G", 3: "G", 4: "G", 5: "G",
    6: "G", 7: "G", 8: "G", 9: "G", 10: "G",
    11: "MG", 12: "MG", 13: "MG", 14: "MG",
    15: "MG", 16: "MG", 17: "MG", 18: "MG",
    19: "UG", 20: "MG", 21: "UG",
    22: "MG", 23: "UG", 24: "MG",
}

# Conversion factors are indexed by source unit, then canonical unit.
UNIT_FACTORS = {
    "G": {"G": 1.0, "MG": 1000.0, "UG": 1000000.0},
    "MG": {"G": 0.001, "MG": 1.0, "UG": 1000.0},
    "UG": {"G": 0.000001, "MG": 0.001, "UG": 1.0},
    "KCAL": {"KCAL": 1.0},
    "KJ": {"KCAL": 1 / 4.184},
}


def constituent_unit(name: str) -> str:
    """Extract the unit from a Ciqual constituent label."""
    match = re.search(
        r"\(\s*(kcal|kJ|g|mg|µg|μg|ug)\s*/\s*100\s*g\s*\)",
        name,
        re.IGNORECASE,
    )
    if not match:
        raise ValueError(f"Missing or unsupported Ciqual unit in label: {name!r}")

    unit = match.group(1).lower()
    return {
        "kcal": "KCAL",
        "kj": "KJ",
        "g": "G",
        "mg": "MG",
        "µg": "UG",
        "μg": "UG",
        "ug": "UG",
    }[unit]


def conversion_factor(nutrient_id: int, source_unit: str) -> float:
    canonical = CANONICAL_UNITS[nutrient_id]
    try:
        return UNIT_FACTORS[source_unit][canonical]
    except KeyError:
        raise ValueError(
            f"Incompatible unit {source_unit} for nutrient {nutrient_id} "
            f"(expected {canonical})"
        ) from None


def local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].strip()


def fields(element: ET.Element) -> dict[str, str]:
    result = {}
    for child in element:
        key = local(child.tag)
        if len(child) == 0 and child.text is not None:
            result[key] = child.text.strip()
    result.update({local(k): str(v).strip() for k, v in element.attrib.items()})
    return result


def records(path: Path, required: set[str]):
    if not path.exists():
        raise FileNotFoundError(path)
    for _, element in ET.iterparse(path, events=("end",)):
        row = fields(element)
        if required.issubset(row):
            yield row
            element.clear()


def norm(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.lower())
    text = "".join(c for c in text if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text).split())


def number(value: str | None) -> float | None:
    if value is None:
        return None
    value = value.strip().replace(",", ".")
    if not value or value == "-" or value.lower() == "traces" or value.startswith("<"):
        return None
    try:
        result = float(value)
    except ValueError:
        return None
    return result if result >= 0 else None


def find_file(root: Path, prefix: str) -> Path:
    hits = sorted(root.rglob(prefix + "*.xml"))
    if not hits:
        raise FileNotFoundError(f"missing {prefix}*.xml under {root}")
    return hits[0]


def short_title(name: str) -> str:
    return name.split(",")[0].strip()[:80] or name[:80]


def convert(source_dir: Path, out_dir: Path) -> dict[str, int]:
    out_dir.mkdir(parents=True, exist_ok=True)
    food_xml = find_file(source_dir, "alim_")
    group_xml = find_file(source_dir, "alim_grp_")
    composition_xml = find_file(source_dir, "compo_")
    const_xml = find_file(source_dir, "const_")
    sources_xml = find_file(source_dir, "sources_")

    const_map: dict[str, int] = {}
    const_units: dict[str, str] = {}
    mapping_rows = []
    for row in records(const_xml, {"const_code"}):
        code = row["const_code"]
        infoods = row.get("code_INFOODS", "").strip().upper()
        names = (row.get("const_nom_fr", ""), row.get("const_nom_eng", ""))
        match = next(
            (nid for nid, tags in INFOODS_MAPPING.items() if infoods in tags),
            None,
        )
        if match is None:
            labels = {norm(name) for name in names if name}
            matches = [
                nid for nid, hints in LABEL_HINTS.items()
                if labels.intersection(hints)
            ]
            if len(matches) == 1:
                match = matches[0]

        if match is not None:
            source_unit = None
            for name in names:
                if not name:
                    continue
                try:
                    source_unit = constituent_unit(name)
                    break
                except ValueError:
                    pass
            if source_unit is None:
                raise ValueError(
                    f"Missing unit for mapped Ciqual constituent {code}: {names!r}"
                )

            factor = conversion_factor(match, source_unit)
            if code in const_map:
                raise ValueError(f"duplicate Ciqual constituent code: {code}")

            const_map[code] = match
            const_units[code] = source_unit
            mapping_rows.append({
                "source": "ciqual",
                "source_component_code": code,
                "nutrient_id": match,
                "unit_factor": factor,
            })

    if not const_map:
        raise ValueError("No Ciqual constituents matched the canonical nutrients; refusing empty import")

    source_refs = {
        row["source_code"]: row.get("ref_citation", "").strip()
        for row in records(sources_xml, {"source_code"})
    }

    groups = {}
    for row in records(group_xml, {"alim_grp_code"}):
        code = row["alim_grp_code"]
        fr = row.get("alim_grp_nom_fr", "").strip()
        en = row.get("alim_grp_nom_eng", "").strip()
        if code and (fr or en):
            groups[code] = {"fr": fr, "en": en}

    foods, translations, aliases, categories, category_translations = [], [], [], [], []
    seen_foods: set[str] = set()
    category_ids: dict[str, int] = {}
    for row in records(food_xml, {"alim_code", "alim_nom_fr"}):
        code = row["alim_code"].strip()
        fr = row["alim_nom_fr"].strip()
        en = row.get("alim_nom_eng", "").strip()
        if not code or not fr or code in seen_foods:
            continue
        seen_foods.add(code)
        food_id = FOOD_ID_BASE + len(foods)
        group_code = row.get("alim_grp_code", "").strip()
        category_id = ""
        if group_code in groups:
            if group_code not in category_ids:
                category_id = CATEGORY_ID_BASE + len(category_ids) + 1
                category_ids[group_code] = category_id
                group = groups[group_code]
                categories.append({
                    "id": category_id, "source": "ciqual",
                    "description": group["en"] or group["fr"],
                })
                if group["fr"]:
                    category_translations.append({
                        "food_category_id": category_id, "locale": "fr",
                        "description": group["fr"],
                    })
            else:
                category_id = category_ids[group_code]

        base_name = en or fr
        foods.append({
            "id": food_id, "source": "ciqual", "source_code": code,
            "description": base_name, "short_title": short_title(base_name),
            "food_category_id": category_id, "publication_date": "2025-11-19",
        })
        translations.append({
            "food_id": food_id, "locale": "fr", "description": fr,
            "source": "native", "ai_generated": "false",
        })
        scientific = row.get("alim_nom_sci", "").strip()
        if scientific and scientific != "-":
            aliases.append({
                "food_id": food_id, "locale": "la",
                "alias": scientific, "source": "derived",
            })

    food_id_by_code = {row["source_code"]: row["id"] for row in foods}
    nutrients = []
    seen_pairs: set[tuple[int, int]] = set()
    next_id = NUTRIENT_ID_BASE
    for row in records(composition_xml, {"alim_code", "const_code", "teneur"}):
        food_id = food_id_by_code.get(row["alim_code"].strip())
        nutrient_id = const_map.get(row["const_code"].strip())
        if food_id is None or nutrient_id is None:
            continue
        amount = number(row.get("teneur"))
        if amount is None:
            continue

        factor = conversion_factor(nutrient_id, const_units[row["const_code"].strip()])
        amount *= factor
        minimum = number(row.get("min"))
        maximum = number(row.get("max"))
        if minimum is not None:
            minimum *= factor
        if maximum is not None:
            maximum *= factor

        pair = (food_id, nutrient_id)
        if pair in seen_pairs:
            raise ValueError(f"duplicate Ciqual food/nutrient pair: {pair}")
        seen_pairs.add(pair)
        confidence = row.get("code_confiance", "").strip()
        source_ref = source_refs.get(row.get("source_code", "").strip(), "")
        provenance = "; ".join(part for part in (
            "Anses Ciqual 2025",
            f"confidence {confidence}" if confidence else "",
            source_ref,
        ) if part)
        nutrients.append({
            "id": next_id, "food_id": food_id, "nutrient_id": nutrient_id,
            "amount": round(amount, 6), "origin": "",
            "reference": provenance,
            "data_points": "",
            "min": round(minimum, 6) if minimum is not None else None,
            "max": round(maximum, 6) if maximum is not None else None,
        })
        next_id += 1

    def write(name: str, rows: list[dict], columns: list[str]) -> None:
        with (out_dir / f"{name}.csv").open("w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=columns, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(rows)
        print(f"  {name:28s} {len(rows):>7,} rows")

    write("food_source", [{
        "code": "ciqual",
        "name": "Table de composition nutritionnelle Ciqual 2025 (Anses)",
        "license_note": "Licence Ouverte 2.0; attribution: Anses. 2025. Table de composition nutritionnelle des aliments Ciqual 2025. https://doi.org/10.57745/RDMHWY",
    }], ["code", "name", "license_note"])
    write("nutrient_mapping", mapping_rows,
          ["source", "source_component_code", "nutrient_id", "unit_factor"])
    write("food_category", categories, ["id", "source", "description"])
    write("food_category_translation", category_translations,
          ["food_category_id", "locale", "description"])
    write("food", foods, ["id", "source", "source_code", "description",
                         "short_title", "food_category_id", "publication_date"])
    write("food_translation", translations,
          ["food_id", "locale", "description", "source", "ai_generated"])
    write("food_alias", aliases, ["food_id", "locale", "alias", "source"])
    write("food_nutrient", nutrients,
          ["id", "food_id", "nutrient_id", "amount", "origin", "reference",
           "data_points", "min", "max"])

    stats = {"foods": len(foods), "nutrients": len(nutrients),
             "mapped_constituents": len(const_map), "categories": len(categories)}
    print("\nCiqual conversion:", stats)
    return stats


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--source-dir", type=Path, required=True,
                        help="directory containing the extracted official Ciqual XML files")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        stats = convert(args.source_dir, args.output)
    except (OSError, ValueError, ET.ParseError) as exc:
        sys.exit(f"error: {exc}")
    if not stats["foods"] or not stats["nutrients"]:
        sys.exit("error: conversion produced no foods or nutrient values")


if __name__ == "__main__":
    main()
