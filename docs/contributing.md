# Contributing

## First run

```sh
just setup   # uv sync, install commit hooks, provision lecturer.conf
just check   # lint, format, type-check — same as the commit hooks
```

`just setup` copies `lecturer.conf.example` to `lecturer.conf` the first
time only — it never overwrites an existing one, so it's safe to edit
`lecturer.conf` afterward without `just setup` clobbering your changes on a
later run.

## `lecturer.conf`

`lecturer.conf` (repo-root, gitignored — personal to this checkout, never
committed) is a dev override of Cement's own
`~/.config/lecturer/lecturer.conf`. Its one setting so far,
`elocution_dir`, is where `redaction/elocution/canon.py`'s shared sigla
canon (`classical_sigla.toml`) lives — defaulted here to `./elocution/`
(itself self-ignoring, like a work dir) so a dev checkout accumulates its
own canon separately from any copy of `lecturer` installed for real on the
same machine. Delete `lecturer.conf` to fall back to the installed default,
or point `elocution_dir` wherever you like — `LECTURER_ELOCUTION_DIR` in
the environment works too, for a one-off run.

## Fish

`recite --engine fish` needs a runner and a model, which nothing else does:

```sh
just audio-cpp   # build the runner, for NVIDIA cards on Linux
just fish        # download the model, 17 GB
```

Then set `audiocpp_server` in `lecturer.conf`. See
[Casting voices](usage/casting.md).

## LLM features need credentials

Everything free (`extract`, `redact`, `recite`, `publish`) needs nothing
beyond `uv sync`. The opt-in, billed layers — `redact --llm` (the
glossator), `--interpret`, `draft-lexicon`, `draft-classical` — need either
`ANTHROPIC_API_KEY`/`OPENAI_API_KEY` set, or (Anthropic only)
`ant auth login`. `--provider openai --base-url http://localhost:.../v1`
points any of them at a local OpenAI-compatible server instead (Ollama,
llama.cpp, ...) — see `redaction/providers.py`.

Anthropic defaults name a model family, not a version: `claude-opus` for
glossing and `draft-classical`, `claude-haiku` for the cheap tier. Each run
resolves the family to the newest release your account lists, and caches
are keyed by family, so a new release reuses what an older one already
glossed. Pass `--model` with an exact ID to pin one.

## Where the design reasoning lives

`CLAUDE.md` is the single source of truth for _why_ — every non-obvious
extraction, redaction, and recitation decision is documented there,
alongside the corpus it was verified against. Read it before touching a
module; update it in the same commit as the change it explains, the way
every prior commit in this repo's history does.
