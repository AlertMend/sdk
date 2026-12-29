# Contributing

Thank you for helping. For anything larger than a small fix, please open an issue first, so we can agree on the approach.

## Principles

1. **Never break the app.** An error in the SDK must not reach the application, change its output or keep it from ending.
2. **No surprises.** Nothing new is sent without a line in the README and the changelog.
3. **Same settings everywhere.** An `ALERTMEND_*` setting has the same name and meaning in every language.

## Node.js

```sh
cd node
npm ci
npm test
```

The OpenTelemetry packages are pinned to exact versions, because newer ones need Node 22.15 or later.

## Python

You need [uv](https://docs.astral.sh/uv/).

```sh
cd python
uv run --group test pytest -n 4
```

`-p 3.10` runs the tests on another Python version.

## Formatting

CI checks these:

```sh
npx prettier@3.9.9 --check .
uvx ruff@0.17.8 check python
uvx ruff@0.17.8 format --check python
```

## Pull requests

- Add a test that fails without your change.
- Add a line to [CHANGELOG.md](CHANGELOG.md) when users will notice the change.
- By contributing, you agree that your work is licensed under [Apache 2.0](LICENSE).

Everyone taking part is expected to follow the [code of conduct](CODE_OF_CONDUCT.md).
