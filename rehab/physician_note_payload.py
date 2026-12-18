"""Round-trip clinical JSON through a Frappe Long Text field without HTML reinterpretation."""

import json
import re

from rehab.assessment_rules import digest

# Sanitization of the actual editor HTML remains in physician_chart._body.
# The enclosing JSON must never look like markup to the document field sanitizer.
_JSON_ESCAPES = str.maketrans({"<": r"\u003c", ">": r"\u003e", "&": r"\u0026"})
_LEGACY_SPAN = re.compile(r'((?:col|row)span)="\\&quot;([0-9]+)\\&quot;"')


def encode(body):
    return json.dumps(body, ensure_ascii=False, separators=(",", ":")).translate(_JSON_ESCAPES)


def _legacy_candidate(raw):
    # In early table drafts sanitizing serialized JSON quoted the span attributes
    # a second time and emptied the alignment on the title and signature. These
    # substitutions are only a candidate, never trusted without the original hash.
    candidate = _LEGACY_SPAN.sub(r'\1=\\"\2\\"', raw)
    for tag, align in (("h3", "center"), ("h2", "center"), ("p", "right")):
        candidate = candidate.replace(
            f'<{tag} style="">', f'<{tag} style=\\"text-align:{align}\\">'
        )
    return candidate


def decode(raw, expected_digest):
    """Return a verified payload only. Never rewrite, re-sign or weaken an old version."""
    if not isinstance(raw, str) or not expected_digest:
        raise ValueError("Invalid chart version")
    try:
        body = json.loads(raw)
    except json.JSONDecodeError:
        body = json.loads(_legacy_candidate(raw))
    if not isinstance(body, dict) or digest(body) != expected_digest:
        raise ValueError("Invalid chart version")
    return body
