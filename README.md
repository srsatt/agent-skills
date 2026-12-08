# Agent Skills

Reusable agent skills for product, engineering, and interface work.

## Sources and build

Normal skills live in `src/skills/`; meta-skills live in
`src/meta-skills/*.pkl`. Edit those sources and run `python3 build.py` to
compile the tracked `skills/` directory and `skills-lock.json`. The build keeps
the pinned metadata in `src/skill-pins.json`, merges standalone pins with the
locked dependencies declared by meta-skills, and rejects undeclared `$skill`
references. Package, dotfiles, and work-only dependencies remain local sources.

Set up the pre-commit build after cloning:

```sh
git config --local core.hooksPath .githooks
```

The hook requires staged source changes, builds the outputs, checks references,
runs the build tests, and stages the generated files. Use `python3 build.py
--check` to check for stale outputs without rewriting them.

## Included skills

- `avoid-ui-neuroslop` removes visible text that only narrates the interface or
  leaks implementation requirements.
- `create-checklist` generates smoke, functional, exploratory, acceptance, and
  security QA checklists from product evidence.
- `cross-review` starts the other agent harness as its own read-only reviewer
  role, for a review in a different model family and a fresh context.
- `folio-report` creates durable standalone reports with repository evidence,
  media, charts, and review feedback.
- `ui-design-foundations` applies interaction heuristics, readable layout,
  predictable focus behavior, and clear visual hierarchy.
- `meta-ui` combines both skills with modern web implementation guidance and a
  final interface audit.

## Install

Install every skill:

```sh
npx skills add srsatt/agent-skills
```

Or install one skill:

```sh
npx skills add srsatt/agent-skills --skill avoid-ui-neuroslop
```

For headless or pipeline reviews, see the [cross-review setup and CI instructions](skills/cross-review/SKILL.md).

## Upstream skills

This checkout pins upstream skills rather than republishing them:

```sh
npx skills add juliusbrussee/caveman --skill caveman
npx skills add lirantal/gh-cp --skill nodejs-cli-best-practices
npx skills add GoogleChrome/modern-web-guidance --skill modern-web-guidance
npx skills add vercel-labs/agent-skills --skill web-design-guidelines
```

`meta-ui` requires `modern-web-guidance` and `web-design-guidelines`.

### Benjamin-Plus

[JetBrains/benjamin-plus-skill](https://github.com/JetBrains/benjamin-plus-skill)
is intentionally prompt-injected rather than installed as a discoverable skill;
its benchmarks found that discovery erased the savings. Follow its upstream
Codex instructions and inject `injected-instruction.md` through `AGENTS.md`.

## Reproducible dependency list

`skills-lock.json` is the skills CLI equivalent of a package lock for installable
upstream skills used by this repository. From a checkout, restore them with:

```sh
npx skills experimental_install --agent codex --yes
```

The repository's own public skills remain discoverable under `skills/`.
