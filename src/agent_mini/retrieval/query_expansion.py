# 功能：为显式启用的数据域生成确定性的查询别名，提升术语不一致时的候选召回。
_FINANCE_ALIAS_RULES = (
    (
        ("capital expenditure", "capital expenditures", "capex"),
        "capital expenditures capex purchases of property, plant and equipment PP&E "
        "cash flow investing activities",
    ),
    (
        ("net ppne", "net pp&e"),
        "net PP&E property, plant and equipment net accumulated depreciation balance sheet",
    ),
    (
        ("capital-intensive", "capital intensive", "capital intensity"),
        "capital intensity net sales total assets property, plant and equipment net "
        "capital expenditures depreciation cash flow",
    ),
    (
        ("operating margin",),
        "operating income net sales gross margin cost of sales SG&A "
        "selling, general and administrative",
    ),
    (
        ("m&a", "mergers and acquisitions"),
        "mergers and acquisitions organic sales acquisitions divestitures segment "
        "worldwide sales change",
    ),
)


def expand_query(query: str, *, profile: str) -> list[str]:
    """Return the original query plus one deterministic domain variant when useful."""
    normalized_profile = profile.strip().lower()
    if normalized_profile == "none":
        return [query]
    if normalized_profile != "finance":
        raise ValueError(f"Unsupported query expansion profile: {profile}")

    lowered = query.casefold()
    aliases = [
        expansion
        for triggers, expansion in _FINANCE_ALIAS_RULES
        if any(trigger in lowered for trigger in triggers)
    ]
    if not aliases:
        return [query]
    return [query, f"{query} {' '.join(aliases)}"]
