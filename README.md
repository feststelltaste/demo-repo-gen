# demo-repo-gen

Rebuilds an existing Git repository's history from scratch as a small,
entirely fictional commit history for demo/teaching purposes: a fictional
"founder" identity adds `LICENSE.md` and `README.md`, followed by ~150
synthetic commits with messy committer data (multiple names/emails per
person, typos, unconfigured-git hostname/IP fallbacks, a long tail of
one-off contributors) spread across 2014-2016.

All names and email addresses in the generated history are made up. Emails
only use the reserved, non-resolving `example.com` / `example.org` /
`example.net` domains (RFC 2606).

Used by [`Committer Distribution with GitPython.ipynb`](https://github.com/feststelltaste/software-analytics)
as a portable stand-in for a real (but messy) project history, without
needing to clone a large external repository.

## Usage

The target repository must already exist as its own Git repository (e.g.
cloned next to this one). This script does not create it - it only
rebuilds its history:

```bash
pip install gitpython
python generate_demo_repo.py ../demo-repo
```

It discards all existing commits and files in the target repo (via an
orphan branch) and replaces them with the fictional history described
above. The target's Git remote configuration (if any) is preserved.

## Note on pushing

Since this rewrites history, pushing the result to an already published
remote is not a normal fast-forward push. Do it manually and deliberately:

```bash
git push --force origin main
```
