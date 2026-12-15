"""Business quality requirements; defaults are configurable engineering choices."""
DEFAULT = {
    "acceptable_error_percent": 25.0,
    "minimum_baseline_improvement_percent": 0.0,
    "maximum_bias_percent": 10.0,
    "maximum_stability_variation": 0.5,
    "minimum_coverage_80": 65.0,
    "minimum_coverage_95": 80.0,
    "minimum_evidence": 60.0,
    "risk_tolerance": "balanced",
}


def resolve(config):
    raw = config.get("policy") or {}
    risk = raw.get("risk_tolerance", "balanced")
    profiles = {"conservative": {"minimum_evidence": 80.0}, "balanced": {}, "flexible": {"minimum_evidence": 50.0}}
    policy = {**DEFAULT, **profiles.get(risk, {}), **raw}
    if "minimum_evidence" in config and "minimum_evidence" not in raw:
        policy["minimum_evidence"] = config["minimum_evidence"]
    for key in DEFAULT:
        if key == "risk_tolerance":
            if policy[key] not in ("conservative", "balanced", "flexible"):
                raise ValueError("Unsupported risk tolerance")
        elif not isinstance(policy[key], (int, float)) or not (
            (-100 <= policy[key] <= 100) if key == "minimum_baseline_improvement_percent" else
            (50 <= policy[key] <= 100) if key == "minimum_evidence" else
            (0 <= policy[key] <= 10) if key == "maximum_stability_variation" else
            (0 <= policy[key] <= 100)):
            raise ValueError(f"Invalid policy value: {key}")
    if policy["maximum_stability_variation"] <= 0:
        raise ValueError("Maximum stability variation must be positive")
    return policy
