# Security

coopedup is meant to keep a coding agent away from what you didn't allow. If
you find a way around that, please report it privately.

## Report a problem

Use GitHub's private form:
[report a vulnerability](https://github.com/LaRambla20/coopedup/security/advisories/new).
Please don't open a public issue for it.

Say what the agent (or a web page) could reach or do, the steps to reproduce
it, and your coopedup commit, Linux and Docker versions. Leave out real
secrets and private files.

## What counts

- The agent reads a hidden file, writes where it shouldn't, reaches a website
  that isn't allowed, or gets out of the box.
- The agent changes a protected file you didn't unlock, or leaves something
  the check after the run should have listed but didn't.
- Another website or program can use the setup page.
- A box starts although a check failed.

The [user guide](docs/guide.md#known-limits) lists the known limits. Reviewing the code the
agent wrote before you run it outside the box is one of them: no sandbox can do
that for you.

Only the latest version on `main` gets fixes.
