"""A small robots.txt reader that understands "*" and "$" wildcards.

Python's built-in robotparser ignores wildcards, and the shops we read use
them (e.g. "Disallow: /*?*product_id="), so this follows Google's rules:
the longest matching rule wins, and "Allow" wins a tie.
"""

from __future__ import annotations

import re


def _to_regex(pattern: str) -> re.Pattern:
    anchored = pattern.endswith("$")
    if anchored:
        pattern = pattern[:-1]
    body = ".*".join(re.escape(part) for part in pattern.split("*"))
    return re.compile(body + ("$" if anchored else ""))


class Robots:
    def __init__(self, text: str, agent: str = "pc-graph-tracker"):
        groups: list[tuple[list[str], list[tuple[bool, str]]]] = []
        agents: list[str] = []
        rules: list[tuple[bool, str]] = []
        last_was_agent = False
        for raw in (text or "").splitlines():
            line = raw.split("#", 1)[0].strip()
            if ":" not in line:
                continue
            key, value = (part.strip() for part in line.split(":", 1))
            key = key.lower()
            if key == "user-agent":
                if not last_was_agent and (agents or rules):
                    groups.append((agents, rules))
                    agents, rules = [], []
                agents.append(value.lower())
                last_was_agent = True
            elif key in ("allow", "disallow"):
                last_was_agent = False
                if value:
                    rules.append((key == "allow", value))
            else:
                last_was_agent = False
        if agents or rules:
            groups.append((agents, rules))

        mine = [r for a, r in groups if any(x and x in agent.lower() for x in a if x != "*")]
        chosen = mine[0] if mine else [r for a, r in groups if "*" in a]
        flat = chosen if mine else [rule for group in chosen for rule in group]
        self.rules = [(allow, len(p), _to_regex(p)) for allow, p in flat]

    def allowed(self, path: str) -> bool:
        """`path` is the URL path plus query, e.g. "/search?q=x"."""
        best: tuple[int, bool] | None = None
        for allow, length, regex in self.rules:
            if regex.match(path):
                if best is None or length > best[0] or (length == best[0] and allow):
                    best = (length, allow)
        return True if best is None else best[1]
