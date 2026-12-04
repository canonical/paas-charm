# Finish: changelog and report (the finish task)

## Changelog

Example charms, sample apps and tests don't need a changelog entry. Add entries under
`## [Unreleased]` in `docs/changelog.md` only for changes to what paas-charm ships, such as a
registration in `src/paas_charm` or a fix of the library; `CHANGELOG.md` links to it.

- Use `feat:` for what charm authors gain, and `fix:` for fixes.
- Match the file's line width.
- The docs spelling check uses `docs/.custom_wordlist.txt`. Put product names in backticks, or add them to that file.

## Definition of done

- [ ] The progress check shows every task before `finish` as `done`.
- [ ] `tox -e fmt` leaves no diff, and `tox -e lint`, `tox -e unit` and `tox -e static` pass.
- [ ] The relation's Juju-level module passes in the VM for every target framework.
- [ ] The approved affected modules pass, or each failure has evidence that the change didn't cause it.
- [ ] `spread.yaml` has the `PRE_SCRIPT` if the provider needs host setup.
- [ ] `docs/changelog.md` has the entries, if paas-charm itself changed.

Then run `check_progress.py --relation <relation> --mark report`.

## Report

Fill this template from the workers' reports:

```markdown
## Result: succeeded | stopped at <task>: <reason>

### Changes per framework
| Framework | Registration | Variables or properties | Client library | Endpoint | paas-config.yaml | Juju test |
| --- | --- | --- | --- | --- | --- | --- |

### New tests
- name: <test ID>
  type: Charm-level | Juju-level
  frameworks: [<framework>, ...]
  arrange: <from the docstring>
  act: <from the docstring>
  assert: <from the docstring>

### New dependencies
- framework: <framework>
  name: <library>
  version: <version>

### Juju-level runs
Juju <version> in the VM. CI runs most modules on Juju 3.6.
| Module or case | Result | Duration | Log |
| --- | --- | --- | --- |

### Failures not caused by this change
- test: <test ID>
  cause: race | pre-existing | environment
  evidence: <rerun alone, base and branch results, log lines>

### Not done and follow-ups
```

When you stop early, say why, what's done, the state of the tree, and the task to resume from.
