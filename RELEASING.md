# Releasing

Both packages are published from GitHub Actions (`.github/workflows/release.yml`) through trusted publishing, so no npm or PyPI tokens are stored anywhere.

## One-time setup

1. **PyPI:** in your account, add a *pending publisher* for project `alertmend`: owner `AlertMend`, repository `sdk`, workflow `release.yml`, environment `release`.
2. **GitHub:** create the environment `release` in the repository settings (add yourself as a required reviewer if you want to approve each release).
3. **npm:** in the settings of the package `@alertmend/node`, add a trusted publisher: GitHub Actions, organisation `AlertMend`, repository `sdk`, workflow `release.yml`, environment `release`, allowed to publish. Do this just before you push a tag: it expires if the workflow does not publish with it within 2 days.

npm adds the provenance statement by itself when the workflow publishes, so `package.json` does not ask for it. Asking for it
there makes a publish by hand fail.

## Each release

1. Set the version in `node/package.json` (for example `0.2.0`) and `python/pyproject.toml` (the same; a beta is `0.2.0-beta.1` there and `0.2.0b1` here), and add a CHANGELOG entry.
2. Commit and push, and check that the CI and macOS runs are green. A release waits for the CI tests, not for macOS. Then push a tag that matches the npm version: `git tag v0.2.0 && git push origin v0.2.0`.
3. The workflow runs the tests, then publishes to npm (versions with `-` go under the `beta` tag) and PyPI.
