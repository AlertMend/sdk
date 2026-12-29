# Releasing

Both packages are published from GitHub Actions (`.github/workflows/release.yml`) through trusted publishing, so no npm or PyPI tokens are stored anywhere.

## One-time setup

Before the first publish, remove the "not on npm yet" and "not on PyPI yet" notes from the three READMEs.

1. **PyPI:** in your account, add a *pending publisher* for project `alertmend`: owner `AlertMend`, repository `sdk`, workflow `release.yml`, environment `release`.
2. **GitHub:** create the environment `release` in the repository settings (add yourself as a required reviewer if you want to approve each release).
3. **npm:** create the organisation `alertmend` and turn on 2FA. npm only accepts a trusted publisher for a package that already exists, so publish the first version by hand:

   ```
   cd node
   npm publish --tag beta --access public
   ```

   Then connect the package to the workflow (npm 11.10 or later):

   ```
   npm trust github @alertmend/node --file release.yml --repo AlertMend/sdk --env release --allow-publish
   ```

   The first CI publish must happen within 2 days of adding the trusted publisher, or it expires and must be added again.

npm adds the provenance statement by itself when the workflow publishes, so `package.json` does not ask for it. Asking for it
there makes a publish by hand fail.

## Each release

1. Set the version in `node/package.json` (for example `0.1.0-beta.2`) and `python/pyproject.toml` (`0.1.0b2`), and add a CHANGELOG entry.
2. Commit and push, and check that the CI and macOS runs are green. A release waits for the CI tests, not for macOS. Then push a tag that matches the npm version: `git tag v0.1.0-beta.2 && git push origin v0.1.0-beta.2`.
3. The workflow runs the tests, then publishes to npm (versions with `-` go under the `beta` tag) and PyPI.
