"""Keep trailing citation groups attached to their preceding statement."""
import re


def normalize_citations(answer: str) -> str:
    return re.sub(
        r"([。！？；.!?;])[ \t]*(\[E\d+\](?:[ \t]*\[E\d+\])*)",
        r" \2\1", answer,
    )


def citation_statements(answer: str) -> list[str]:
    return [part.strip() for part in re.split(
        r"(?<=[。！？；!?;])|\n+|(?<=\.)[ \t]+(?=[^\[\s])",
        normalize_citations(answer),
    ) if part.strip()]
