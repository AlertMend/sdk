# Releasing

Both packages are published from GitHub Actions (`.github/workflows/release.yml`) through trusted publishing, so no npm or PyPI tokens are stored anywhere.

## One-time setup

1. **PyPI:** in your account, add a *pending publisher* for project `alertmend`: owner `AlertMend`, repository `sdk`, workflow `release.yml`, environment `release`.
2. **GitHub:** create the environment `release` in the repository settings (add yourself as a required reviewer if you want to approve each release).
3. **npm:** create the organisation `alertmend` and turn on 2FA. npm only accepts a trusted publisher for a package that already exists, so publish the first version by hand:

   ```
   cd node
   npm publish --tag beta --access public
   ```

   Push the tag `v0.1.0-beta.1` after that: the workflow sees that this version is on npm, and publishes the Python package only.

   When the second version is ready, connect the package to the workflow (npm 11.10 or later), just before you push its tag:

   ```
   npm trust github @alertmend/node --file release.yml --repo AlertMend/sdk --env release --allow-publish
   ```

   Not earlier: a new trusted publisher expires if the workflow does not publish with it within 2 days.

npm adds the provenance statement by itself when the workflow publishes, so `package.json` does not ask for it. Asking for it
there makes a publish by hand fail.

## Each release

1. Set the version in `node/package.json` (for example `0.1.0-beta.2`) and `python/pyproject.toml` (`0.1.0b2`), and add a CHANGELOG entry.
2. Commit and push, and check that the CI and macOS runs are green. A release waits for the CI tests, not for macOS. Then push a tag that matches the npm version: `git tag v0.1.0-beta.2 && git push origin v0.1.0-beta.2`.
3. The workflow runs the tests, then publishes to npm (versions with `-` go under the `beta` tag) and PyPI.
