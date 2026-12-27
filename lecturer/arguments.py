"""CLI argument tuples shared across more than one verb's ``Meta.arguments``."""

from redaction import PROVIDERS

_OUTPUT_ARGUMENT = (
    ["-o", "--output"],
    {
        "help": "the working directory (default: derived from the document name)",
        "dest": "output",
        "metavar": "DIR",
    },
)

_VARIANT_ARGUMENT = (
    ["--variant"],
    {
        "help": "which reading: book, glossed or verbatim for a monograph; "
        "book, solo or cast for fiction",
        "dest": "variant",
        "metavar": "NAME",
        "default": "book",
    },
)

_SECTIONS_ARGUMENT = (
    ["--sections"],
    {
        "help": "only sections whose title matches this regex (default: everything "
        "except apparatus — front matter, bibliography, index, ...)",
        "dest": "sections",
        "metavar": "REGEX",
    },
)

_PROVIDER_ARGUMENTS = [
    (
        ["--provider"],
        {
            "help": "LLM provider",
            "dest": "provider",
            "choices": sorted(PROVIDERS),
            "default": "anthropic",
        },
    ),
    (
        ["--model"],
        {
            "help": "model override (defaults per provider and task)",
            "dest": "model",
            "metavar": "MODEL",
        },
    ),
    (
        ["--base-url"],
        {
            "help": "OpenAI-compatible endpoint, for local models "
            "(e.g. http://localhost:11434/v1 for Ollama)",
            "dest": "base_url",
            "metavar": "URL",
        },
    ),
    (
        ["--effort"],
        {
            "help": "reasoning effort (low/medium/high; local reasoning models "
            "like gpt-oss need high)",
            "dest": "effort",
            "metavar": "LEVEL",
        },
    ),
]

_SPENDING_ARGUMENTS = [
    (
        ["--budget"],
        {
            "help": "refuse to run --llm if the estimated cost exceeds this many "
            "dollars (checked against whatever part of the estimate is actually "
            "priced; a hard ceiling, not overridden by --yes)",
            "dest": "budget",
            "metavar": "DOLLARS",
            "type": float,
        },
    ),
    (
        ["--yes"],
        {
            "help": "skip the interactive confirmation before --llm spends "
            "anything (for scripted/non-interactive runs); --budget still applies",
            "action": "store_true",
            "dest": "yes",
        },
    ),
]
