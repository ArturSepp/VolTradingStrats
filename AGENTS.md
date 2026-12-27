## Python environment (mandatory)

- Use CPython 3.12 from a uv-managed installation for the locked checks.
  Keep virtual environments outside the checkout and synced folders.
  Set `UV_PROJECT_ENVIRONMENT` to the intended external directory before
  each uv project command. Use the environment's explicit interpreter.
- Use a fresh installation for each source, minimal wheel and docs profile.
  Check the interpreter prefix and the origin of `vol_trading_strats`.
  Preserve shared environments. Record versions and artifact hashes before
  removing only the temporary installation created for that check.
- Set `OSS_GOVERNANCE_ROOT` to the portfolio governance scripts if the
  ArturSepp checkout is outside the default sibling location.

## Local portfolio verification

Run the sibling ArturSepp launcher at `scripts/repo_governance/Invoke-Repo.ps1` with
`-Repo VolTradingStrats -Task verify`. Use the registered Windows interpreter at
`C:\Python\VolTradingStrats312\Scripts\python.exe`. Verify the imported package location
before testing. Keep the installation independent of the private research checkout.
Use the external environment for routine checks and reserve an empty temporary
installation for clean wheel verification.

<!-- BEGIN LOCAL RUNNERS -->
## Local Python runners (mandatory)

- Every local runner, including research scripts, backtests, diagnostics, examples and
  paper replication scripts, must define `class Locals(Enum)` and `run_local(local: Locals)`.
  This applies in every directory, even for a single case. Keep any additional parameters.
- The `if __name__ == '__main__':` guard must contain only a direct call to
  `run_local(local=Locals.<CASE>)` with an explicit enum member. Preserve the user's selected
  case and settings when editing. Put any run-all logic inside the dispatcher.
- Never replace `Locals` or `run_local` with `main()`, wrap the local entry point in `main()`,
  or route it through a command-line parser. If a CLI is needed, keep it separate and
  have it call `run_local(local=...)`.
<!-- END LOCAL RUNNERS -->

<!-- BEGIN PRIVATE CI -->
## Local verification and private CI

- Run focused checks locally while editing. Before an authorised push, run the repository's
  local verification (use `Invoke-Repo.ps1 -Task verify` where registered). Batch related,
  verified commits into one push per milestone. Keep unrelated changes separate.
- The $12 monthly GitHub Free compute allowance is shared across each billing owner's
  private repositories. Keep paid usage at $0 with the spending limit enabled.
  Keep standard public CI intact. It does not consume this allowance.
- Before triggering private CI, check the owner's remaining allowance against the estimated
  cost of all jobs, using recent runtimes and accounting for runs in flight.
  Reserve room for required checks. Defer optional runs if usage is unknown. When the
  remaining allowance cannot cover a run, continue locally and report CI as pending
  until the allowance resets.
- Check the exact commit for queued, running or successful checks before dispatching.
  Avoid duplicate runs and empty trigger commits. Diagnose failures locally and retry
  only affected jobs when possible. Retry a billing failure only after the block clears.
- Preserve required PR, packaging and release checks. Report local results separately
  from hosted CI. Never bypass checks, enable paid usage or change repository visibility
  to work around a limit.
<!-- END PRIVATE CI -->

<!-- BEGIN ENVIRONMENT REUSE -->
## Environment reuse and cleanup on Windows

- Reuse `C:\Python\VolTradingStrats312` across branches, worktrees, tests, examples,
  documentation and retries. Check `sys.prefix` and the imported source path. Never
  repoint a shared editable install to another checkout. Use a fresh process or output
  directory for repeat runs. Do not create persistent environments per stage or task.
- Preserve explicitly required paper, production, candidate and rollback environments.
  Historical run instructions do not authorise recreating them. Never replace a missing
  production environment with a different version. Follow its qualification procedure.
- For a required clean install, use approved inputs locally or in an existing CI job.
  Locally use at most one temporary `C:\Python\VolTradingStratsCheck312`. Run independent profiles
  sequentially from empty installs. Keep all existing test and isolation requirements.
  Never nest environments or accumulate package copies inside an existing environment.
- If the temporary path is occupied, report it and stop that check. Never choose another
  name or clear a pre-existing path. Set `UV_PROJECT_ENVIRONMENT` to the exact target
  and use its explicit interpreter. Save versions, artifact hashes and results before cleanup.
- In `finally` restore prior settings and remove only the temporary installation created by
  this run, including on failure. First verify ownership, the resolved absolute path, absence
  of links or junctions that could redirect deletion, and that no process is using it.
  Preserve shared caches. Removing any pre-existing environment needs explicit approval.
- Compare `C:\Python` before and after installation or release work. Report any residue.
  A completed check leaves no new temporary environment, package tree or build directory.
<!-- END ENVIRONMENT REUSE -->

## VolTradingStrats engineering notes

See the [portfolio documentation standard](https://github.com/ArturSepp/ArturSepp/blob/main/docs/documentation_standard.md).
Maintain point-in-time selection. Replay signed allocations independently. Enforce
the boundary between src, examples and papers. Keep all released fixtures synthetic.
Run the local source check, offline tests, strict docs and isolated wheel checks.
Publishing this development build is outside the scope of local verification.

<!-- ===== SHARED AGENT CORE (consumer variant) — begin =====
     Generated from SHARED_AGENT_CORE.md in the maintainer's project knowledge. Do not hand-edit
     between these markers — propose the change to the maintainer instead. Variants: builder
     (qis) / consumer / standalone. Last synced 2026-12-26, agent core v1.6; scoped VolTradingStrats amendment -->

## Domain invariants

- **No look-ahead in any reconstruction or scheduled research path.** An observation is usable
  only at or after its feed timestamp. Point-in-time selection, maturity rolling, and alignment to
  spot data preserve this boundary.
- Conventions are stated, never implied: timezone, volatility quotation, price units, discount,
  rate/dividend treatment, multiplier, and annualisation. One convention per concept across the
  stack — if two packages disagree, report the bug rather than silently adapting both.
- Normalization is deterministic: identical source rows, package versions, and configuration
  produce identical schema-aligned observations.

## Use the stack before you write it

VolTradingStrats consumes option-chain-analytics for simulated chains, `qis` for general time-series/visualisation utilities and
`vanilla-option-pricers` for vanilla pricing and IV inversion. Reimplementing an exported
capability is a defect, not a convenience.

- Check the installed export surface before calling or recreating a symbol. For example:
  `python -c "import vanilla_option_pricers as v; print([n for n in dir(v) if 'implied' in n])"`.
- If a required symbol is absent, say so. Never invent a sibling-package function or keyword.
- StochVolModels belongs to optional research. Keep valuation models and private research out of core.
- If reimplementation is genuinely unavoidable, name the rejected stack symbol and reason in a
  comment immediately above the definition.

## Verification loop

- Plan → patch → verify. Name the verification command and result when proposing a patch.
- Prove a defect test fails before trusting that it passes: reintroduce the defect, observe the
  failure, then restore the correction.
- A second pass is mandatory where code can be numerically or temporally wrong while running
  clean. Point-in-time changes need boundary tests proving no future selection. Test generic and preset parity, independent model logs, execution costs and hourly reconciliation.

## Escalation and scope

- Stop and propose before proceeding when a change would exceed roughly five files, alter a public
  signature, change the cache schema, or touch a numerical normalization path.
- Never change numerical results, timestamp policy, cache format, random seeds, or simulated values
  unless the change is the request.
- A public-signature change carries a `CHANGELOG.md` entry and a version bump in the same change.
  Removing a keyword accepted through `**kwargs` is a silent break; treat it as breaking.
- Do not refactor beyond the requested scope. Propose the wider change before implementing it.

## Concurrent sessions

More than one agent or session may work on this checkout at the same time, and local cache builds
may also be running.

- Re-read a file from disk immediately before editing it. Never replace a file using stale content.
- Prefer minimal anchored edits. If the current content differs from the expected version, stop and
  reconcile rather than overwriting another session's work.
- Do not delete or overwrite a cache unless the exact target is resolved and an explicit rebuild
  was requested. Cache builders use unique temporary files for concurrency safety.

## Agent-generated artifacts

All agent-generated roadmaps, execution plans, audits, reports, handoffs, and other working
outputs live under the repository-root `agents/` directory, which is local and ignored by Git.
Never create `ROADMAP_*.md`, `Claude outputs/`, `Codex outputs/`, or similar agent-output
artifacts at the repository root. Name feature roadmaps `agents/ROADMAP_<feature>.md`. An
execution request names the file and stage. A stage is complete when its stated verification
command passes; its out-of-scope list is binding.

<!-- ===== SHARED AGENT CORE — end ===== -->
