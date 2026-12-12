# Contributing to Daedalus Dynamo

I welcome documentation fixes, bug reports and focused patches.
A useful first change is a test that resolves a recipe from its layers and
checks one hardware assumption. Use a local render to show which resource
would change.

Search [open and closed issues](https://github.com/tuttlebr/daedalus-dynamo/issues?q=is%3Aissue) before
starting. For a new dependency, large feature or incompatible change, describe
the use case in an issue first. Small fixes can go straight to a pull request.

## Check a recipe

Use Bash, GNU Make, Python 3.12 with PyYAML and Helm 3 from the repository
root. The following checks run without a model download, cluster or GPU.

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install PyYAML==6.0.2
make models
python -m unittest discover -s tests -p test_recipe_portability.py
python -m unittest discover -s tests -p test_nvidia_spark_recipes.py
python -m unittest discover -s tests -p test_model_cache_runtime.py
```

Check the listed recipe path before using `make lint` or `make render`.
Follow the [recipe guide](docs/model-recipes.md) for the catalog inputs.
Preserve source revisions, model terms and the reason for hardware-specific
overrides. Include the exact recipe and what you checked in the rendered
worker and frontend. Report measured performance only for hardware you ran.

See [local validation](README.md#local-validation-and-git-hygiene) for the
full suite and credential guard. The [source checks](.github/workflows/ci.yml)
run the three focused suites on pushes to main and pull requests. Starting
the workflow manually also runs the full suite. Keep model caches and
rendered Secrets out of Git. Deployment and endpoint probes require a separate operator decision.

## Working together

Follow the [code of conduct](CODE_OF_CONDUCT.md). [Get help](SUPPORT.md) or
[report a vulnerability privately](SECURITY.md#report-a-vulnerability).
I'm [Brandon Tuttle](https://github.com/tuttlebr), the maintainer. I make the
final call on scope, merges and releases. I review changes as time allows.
Explain tradeoffs on the issue or pull request so others can follow the
decision. If I decline a change, you're welcome to bring new evidence or a
smaller proposal.

Fork the repository or use a branch you can push to. Start from `main`,
follow the surrounding style and add a regression test for changed behavior.
Keep the diff focused. Update examples with the code and check
[accessibility](SUPPORT.md#accessibility) where relevant. Submit only work you
have the right to contribute under [Apache 2.0](LICENSE). Identify third-party
sources, versions and licenses, preserve notices and mark your modifications.

## Pull requests

Open a pull request against `main`. Link the issue, explain what a user will
notice and list the checks you ran, their results and any gaps. Call out
new dependencies, configuration and recovery steps. Check `git diff --check`
and review staged files for private data. Use synthetic examples. A source
change never requires access to the maintainer's deployment.
