"""Functional requirements that the Ashby mechanics alone cannot express.

The catalogue stores no electrical resistivity, so electrical duty is handled at class level (metals and carbon conduct;
ceramics, glasses and polymers insulate). Thermal-expansion matching uses the catalogue's expansion coefficient. The
helpers here also vet the language model's commentary against the verified data.
"""
import re
from typing import Dict, List, Optional, Tuple

from src.compatibility import is_metal

_CONDUCTOR = re.compile(r"electric\w*[ -]?conduct|current collector|interconnect|bus ?bar|electrode|electrical contact|grounding|earthing")
_INSULATOR = re.compile(r"electric\w*(?:ly)?[ -]?insulat|dielectric|non-?conductive")


def electrical_requirement(prompt: str) -> Optional[str]:
    """'conductor' or 'insulator' when the brief demands one, else None."""
    text = (prompt or "").lower()
    if _INSULATOR.search(text):
        return "insulator"
    if _CONDUCTOR.search(text):
        return "conductor"
    return None


def electrical_class(record: Dict) -> str:
    """Class-level electrical behaviour: conductor, semiconductor, insulator or unknown."""
    family = str(record.get("family", "")).lower()
    name = str(record.get("name", "")).lower()
    if "graphite" in name:
        return "conductor"
    if "ceramic" in family:
        return "semiconductor" if "silicon carbide" in name else "insulator"
    if "composite" in family:
        return "conductor" if "carbon" in name and "continuous" in family else "insulator"
    if any(w in family for w in ("polymer", "thermoplastic", "elastomer", "polyamide")):
        return "insulator"
    return "conductor" if is_metal(record) else "unknown"


_PARTNERS = (
    (r"yttria[- ]stabili[sz]ed zirconia|zirconia|\bysz\b", 10.5, "zirconia-based electrolytes"),
    (r"silicon carbide", 4.0, "silicon carbide"),
    (r"alumina", 8.0, "alumina"),
    (r"silicon", 2.6, "silicon"),
    (r"borosilicate|pyrex", 3.3, "borosilicate glass"),
    (r"glass", 9.0, "glass"),
    (r"aluminium|aluminum", 23.0, "aluminium"),
    (r"copper", 17.0, "copper"),
    (r"steel", 12.0, "steel"),
)


def expansion_target(prompt: str) -> Optional[Tuple[float, str]]:
    """Target thermal-expansion coefficient (µm/m·K) and the partner it must match, when the brief asks for matching."""
    text = (prompt or "").lower()
    if "expansion" not in text or not re.search(r"mismatch|match|compatib|thermal stress|similar", text):
        return None
    explicit = re.search(r"(?:cte|expansion coefficient)[^0-9]{0,25}(\d+(?:\.\d+)?)", text)
    if explicit:
        return float(explicit.group(1)), f"the stated coefficient of {explicit.group(1)} µm/m·K"
    window = text[text.index("expansion"): text.index("expansion") + 140]
    for pattern, value, label in _PARTNERS:
        if re.search(pattern, window):
            return value, label
    return None


def expansion_match_score(record: Dict, target: float) -> float:
    """1 for an exact match with the target, falling to 0 when the coefficient differs from it by 100 % or more."""
    alpha = record.get("thermal_expansion_coefficient")
    if alpha is None or target <= 0:
        return 0.0
    return max(0.0, 1.0 - abs(float(alpha) - target) / target)


def atmosphere_advisories(prompt: str, temperature: Optional[float]) -> List[str]:
    text = (prompt or "").lower()
    notes = []
    if re.search(r"oxidi[sz]ing|reducing|hydrogen|steam|carburi[sz]ing|sulfid", text):
        notes.append("Oxidising or reducing gas atmospheres are not rated in the catalogue; confirm oxidation, scaling and hydrogen or "
                     "carbon attack with supplier data at the service temperature.")
    if "creep" in text:
        at = f" at {temperature:g} °C" if temperature is not None else ""
        notes.append(f"Creep and rupture data are not stored in the catalogue; confirm creep strength{at} against supplier or standard data.")
    return notes


def environment_cell(boundary: Dict, temperature: Optional[float], service_limit_c: float, uv: str, hydrolysis: str) -> str:
    """Environmental-resistance entry that mentions only the exposures the brief actually states."""
    if temperature is not None and temperature >= 300.0:
        return f"Service limit {service_limit_c:g} °C; oxidation and gas attack not rated"
    parts = []
    if boundary.get("outdoor_uv_exposure"):
        parts.append(f"{uv} UV")
    if boundary.get("submerged_aquatic_exposure"):
        parts.append(f"{hydrolysis} Hydrolysis")
    return "; ".join(parts) if parts else "No UV or water exposure specified"


def property_signature(record: Dict) -> tuple:
    """Records with the same family and the same principal properties are the same grade listed under two names."""
    def r(key, digits=0):
        value = record.get(key)
        return None if value is None else round(float(value), digits)
    return (record.get("family"), r("density"), r("youngs_modulus_iso", 1), r("yield_strength"), r("ultimate_tensile_strength"),
            r("fatigue_strength_limit"), r("cost_per_kg_usd", 2))


def clean_commentary(text: str, electrical: str, is_metal_material: bool = False) -> Tuple[Optional[str], Optional[str]]:
    """Trim an unfinished last sentence and reject commentary that contradicts the verified data. Returns (text, reason)."""
    body = (text or "").strip()
    if body and body[-1] not in ".!?)\"'":
        cut = max(body.rfind(". "), body.rfind(".\n"), body.rfind("? "), body.rfind("! "))
        body = body[: cut + 1].rstrip() if cut > 0 else body
    lower = body.lower()
    if re.search(r"expansion[^.]{0,70}\d[\d.,]*\s*(?:gpa|mpa|kg/m|g/cm)", lower):
        return None, "commentary confused thermal expansion with a mechanical property and was withheld"
    if electrical in ("insulator", "semiconductor") and re.search(r"(?:high|good|excellent|exceptional|superior)\s+[^.]{0,30}electrical conductiv", lower):
        return None, "commentary claimed electrical conductivity for a non-conductor and was withheld"
    if is_metal_material and re.search(r"\b(?:water absorption|syntactic foam creep)\b", lower):
        return None, "commentary attributed polymer/foam failure modes (water absorption or syntactic foam creep) to a solid metal and was withheld"
    return body, None
