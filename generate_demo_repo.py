"""
Rebuilds an existing Git repository's history from scratch as a small,
entirely fictional commit history for software-analytics demos: a
fictional "founder" identity adds LICENSE.md and README.md, followed by
~180 synthetic commits across a small fictional project tree (not just a
single history.txt), with:

- messy committer data (multiple names/emails per person, typos,
  unconfigured-git hostname/IP fallbacks, a long tail of one-off
  contributors) spread across 2014-2016
- a couple of genuine code clones (near-identical content copy-pasted
  into unrelated files), and three deliberate change-coupling patterns
  layered on top of that file tree:
    1. duplicate-logic coupling: two files in unrelated directories that
       always change together, in the SAME commit
    2. ticket coupling: several commits share a ticket id in their
       message, each touching a DIFFERENT, otherwise unrelated section
       of the project - only visible when grouping by ticket id
    3. delayed self-coupling: a file that's regularly forgotten and only
       updated 1-2 commits later, by the SAME author, once they notice

The target repository directory (passed as a mandatory command line
argument) must already exist as its own separate Git repository (e.g. a
small GitHub repo cloned next to this one). Its *content* is entirely
replaced (via an orphan branch) so that none of the original, real commit
authors remain in the history - only the Git remote configuration (if any)
is preserved.

Used by the notebooks in the software-analytics project (e.g. "Committer
Distribution with GitPython.ipynb", and change-coupling analyses) as a
portable stand-in for a real (but messy) project history, without needing
to clone a large external repository.

Run with:
    python generate_demo_repo.py /path/to/existing/demo-repo

Note: since this rewrites history, pushing the result to an already
published remote requires a force-push - do that manually and deliberately,
this script never pushes on its own.
"""
import argparse
import os
import random
import shutil
from datetime import datetime, timedelta, timezone

import git
from git import Actor

TARGET_BRANCH = "main"

FOUNDER_DATES = [
    datetime(2014, 1, 1, tzinfo=timezone.utc),
    datetime(2014, 1, 2, tzinfo=timezone.utc),
]
START_DATE = datetime(2014, 1, 3, tzinfo=timezone.utc)
END_DATE = datetime(2016, 12, 31, tzinfo=timezone.utc)

RNG_SEED = 42

# All names/emails below are entirely made up for this demo (no resemblance
# to any real project's contributors intended). We only use RFC 2606
# reserved, non-resolving domains (example.com/.org/.net) for the emails.
#
# Each identity can have several (name, email) variants it commits under,
# with a weight controlling how many commits go to that variant.
IDENTITIES = [
    # the "messiest" contributor: name/email combinations (incl. a typo
    # domain and a commit from a machine with no git email configured,
    # where Git fell back to "user@hostname")
    {
        "variants": [
            ("rfalk", "rfalk@example.com", 25),
            ("Robin Falk", "rfalk@example.org", 10),
            ("Robin Falk", "rfalk@example,org", 5),   # deliberate typo
            ("R. Falk", "rfalk@example.com", 5),
            ("rfalk", "rfalk@DESKTOP-7GK3QAF", 3),          # unconfigured git on Windows
        ],
    },
    {
        "variants": [
            ("Priya Chandran", "priya.chandran@example.com", 15),
            ("Priya Chandran", "priya.chandran@example.net", 10),
            ("priya", "priya+192.168.1.162@example.com", 2),  # unconfigured git, LAN IP fallback
        ],
    },
    {
        "variants": [
            ("Tomasz Kowalski", "tomasz.kowalski@example.org", 12),
            ("Tomasz Kowalski", "tkowalski@example.com", 5),
            ("tkowalski", "tkowalski@example.com", 3),
            ("tkowalski", "tkowalski@localhost", 2),        # unconfigured git, bare "localhost"
        ],
    },
    {
        "variants": [
            ("Sam Whitfield", "sam.whitfield@example.com", 7),
            ("Sam Whitfield", "swhitfield@example.org", 3),
            ("swhitfield", "swhitfield+Sams-MacBook-Pro.local@example.com", 2),  # macOS mDNS hostname
        ],
    },
    {"variants": [("Erin Novak", "erin.novak@example.com", 15)]},
    {"variants": [("Devon Okafor", "devon.okafor@example.org", 12)]},
]

# one-off / long-tail contributors, a single commit each - fictional
# names/emails, again only using reserved example.com/.org/.net domains.
LONG_TAIL = [
    ("Noah Fenwick", "noah.fenwick@example.com"),
    ("Ines Berger", "ines.berger@example.org"),
    ("Yara Solis", "yara.solis@example.net"),
    ("Milo Andersen", "milo.andersen@example.com"),
    ("Talia Brooks", "talia.brooks@example.org"),
    ("Devraj Singh", "devraj.singh@example.net"),
    ("Petra Lindqvist", "petra.lindqvist@example.com"),
    ("Casper Voss", "casper.voss@example.org"),
    ("Renata Alves", "renata.alves@example.net"),
    ("Owen Michaud", "owen.michaud@example.com"),
    ("Sana Farouk", "sana.farouk@example.org"),
    ("quietdev", "84213+quietdev@users.noreply.example.com"),
    ("octobuild", "55210+octobuild@users.noreply.example.com"),
    ("Wendell Cho", "wendell.cho@example.net"),
    ("Ines Duarte", "ines.duarte@example.com"),
    ("Bram Jansen", "bram.jansen@example.org"),
    ("Marta Kowal", "marta.kowal@example.net"),
    ("coderabbit99", "11009+coderabbit99@users.noreply.example.com"),
    # one-off commits from machines with no git email configured at all -
    # Git's classic fallback to "user@hostname", incl. typical CI/VM hostnames
    ("root", "root@ip-10-0-1-23"),                # CI runner on a cloud VM
    ("jenkins", "jenkins@build-server-03"),        # CI bot
    ("vagrant", "vagrant@vagrant-ubuntu-trusty-64"),  # local Vagrant VM
    ("dev", "dev+localhost.localdomain@example.com"),  # classic Linux default FQDN fallback
]

# Flat pool of every (name, email) variant used above, for scenario commits
# below that don't need the weighted distribution of build_commit_plan().
ALL_AUTHORS = [
    (name, email)
    for identity in IDENTITIES
    for name, email, _weight in identity["variants"]
] + LONG_TAIL


def pick_identity_author(rng):
    return rng.choice(ALL_AUTHORS)


# --- a small fictional project tree -------------------------------------
#
# Used as the target of ordinary "noise" commits AND as the stage for a
# couple of genuine code clones plus three deliberate change-coupling
# patterns (see build_final_commit_order() below). All content is made up.
NOISE_FILE_POOL = [
    "src/catalog/product.py",
    "src/catalog/pricing.py",
    "src/catalog/inventory.py",
    "src/billing/invoice.py",
    "src/billing/invoice_export.py",
    "src/notifications/email_templates.py",
    "src/notifications/sms_templates.py",
    "src/orders/order_service.py",
    "src/orders/order_validation.py",
    "src/legacy_import/import_validation.py",
    "src/reports/report_builder.py",
    "docs/catalog/product-fields.md",
    "config/billing-schema.yaml",
    "misc/scripts.py",
    "misc/notes.md",
]

# Initial content for each file below - written once, the first time a
# commit touches that path. Includes a few deliberate CODE CLONES (nearly
# identical logic copy-pasted into unrelated files), independent of
# whether they also happen to be change-coupled in git history:
#   - order_validation.py <-> import_validation.py (renamed but identical
#     structure - also change-coupling variant 1, see DUPLICATE_PAIR)
#   - pricing.py <-> invoice.py (identical calculate_tax()/TAX_RATE)
#   - email_templates.py <-> sms_templates.py (identical format_greeting())
INITIAL_FILE_CONTENTS = {
    "src/catalog/product.py": '''class Product:
    def __init__(self, sku, name, price):
        self.sku = sku
        self.name = name
        self.price = price

    def __repr__(self):
        return f"Product({self.sku!r}, {self.name!r}, {self.price})"
''',
    "src/catalog/pricing.py": '''TAX_RATE = 0.19


def calculate_tax(net_amount):
    return round(net_amount * TAX_RATE, 2)


def calculate_gross_price(net_amount):
    return round(net_amount + calculate_tax(net_amount), 2)


def apply_discount(net_amount, percentage):
    return round(net_amount * (1 - percentage / 100), 2)
''',
    "src/catalog/inventory.py": '''_stock = {}


def set_stock(sku, quantity):
    _stock[sku] = quantity


def get_stock(sku):
    return _stock.get(sku, 0)


def reserve(sku, quantity):
    available = get_stock(sku)
    if available < quantity:
        raise ValueError("not enough stock")
    _stock[sku] = available - quantity
''',
    "src/billing/invoice.py": '''TAX_RATE = 0.19


def calculate_tax(net_amount):
    return round(net_amount * TAX_RATE, 2)


def calculate_total(net_amount):
    return round(net_amount + calculate_tax(net_amount), 2)


def build_invoice_line(description, net_amount):
    return {
        "description": description,
        "net_amount": net_amount,
        "tax": calculate_tax(net_amount),
        "total": calculate_total(net_amount),
    }
''',
    "src/billing/invoice_export.py": '''import json


def export_invoice_as_json(invoice):
    return json.dumps(invoice, indent=2)


def export_invoice_as_csv_row(invoice):
    return f"{invoice['description']},{invoice['net_amount']},{invoice['total']}"
''',
    "src/notifications/email_templates.py": '''def format_greeting(name):
    if not name:
        name = "there"
    return f"Hi {name}, thanks for your order!"


def render_order_confirmation(order):
    greeting = format_greeting(order.get("customer_name"))
    return f"{greeting}\\n\\nYour order #{order.get('id')} is confirmed."
''',
    "src/notifications/sms_templates.py": '''def format_greeting(name):
    if not name:
        name = "there"
    return f"Hi {name}, thanks for your order!"


def render_order_confirmation_sms(order):
    greeting = format_greeting(order.get("customer_name"))
    return f"{greeting} Order #{order.get('id')} confirmed."
''',
    "src/orders/order_service.py": '''from src.orders.order_validation import validate_order_input


def place_order(data):
    errors = validate_order_input(data)
    if errors:
        raise ValueError(", ".join(errors))
    return {"status": "placed", "email": data["email"]}
''',
    "src/orders/order_validation.py": '''import re

EMAIL_RE = re.compile(r"^[^@\\s]+@[^@\\s]+\\.[^@\\s]+$")
PHONE_RE = re.compile(r"^\\+?[0-9\\-\\s]{7,15}$")


def validate_email(value):
    if not value:
        return False
    return bool(EMAIL_RE.match(value))


def validate_phone(value):
    if not value:
        return False
    return bool(PHONE_RE.match(value))


def validate_order_input(data):
    errors = []
    if not validate_email(data.get("email")):
        errors.append("invalid email")
    if not validate_phone(data.get("phone")):
        errors.append("invalid phone")
    return errors
''',
    "src/legacy_import/import_validation.py": '''import re

EMAIL_PATTERN = re.compile(r"^[^@\\s]+@[^@\\s]+\\.[^@\\s]+$")
PHONE_PATTERN = re.compile(r"^\\+?[0-9\\-\\s]{7,15}$")


def is_valid_email(value):
    if not value:
        return False
    return bool(EMAIL_PATTERN.match(value))


def is_valid_phone(value):
    if not value:
        return False
    return bool(PHONE_PATTERN.match(value))


def validate_import_row(row):
    problems = []
    if not is_valid_email(row.get("email")):
        problems.append("invalid email")
    if not is_valid_phone(row.get("phone")):
        problems.append("invalid phone")
    return problems
''',
    "src/reports/report_builder.py": '''def build_daily_report(orders):
    total = sum(o.get("amount", 0) for o in orders)
    return {"order_count": len(orders), "total_amount": total}
''',
    "docs/catalog/product-fields.md": '''# Product fields

| field | type   | notes              |
|-------|--------|---------------------|
| sku   | string | unique identifier   |
| name  | string |                     |
| price | float  | net price, no tax  |
''',
    "config/billing-schema.yaml": '''invoice:
  fields:
    - description
    - net_amount
    - tax
    - total
  tax_rate: 0.19
''',
    "misc/scripts.py": '''"""One-off scripts, not part of the main application."""


def cleanup_tmp_files(path):
    print(f"would clean up {path}")
''',
    "misc/notes.md": '''# Notes

Random scratchpad for the team. Nothing here is load-bearing.
''',
}

# Variant 1: copy-pasted logic duplicated across two totally unrelated
# directories - both files always change together, in the SAME commit,
# whenever that duplicated logic needs a fix.
DUPLICATE_PAIR = ("src/orders/order_validation.py", "src/legacy_import/import_validation.py")
DUPLICATE_PAIR_COUNT = 8
DUPLICATE_MESSAGES = [
    "Fix email validation regex",
    "Tighten phone number validation",
    "Handle empty input in validation",
    "Add validation for new field format",
]

# Variant 2: a ticket touches completely different sections of the project
# over several, otherwise unrelated commits - the only thing tying them
# together is the ticket id showing up in every commit message.
TICKET_IDS = ["PROJ-1042", "PROJ-1177", "PROJ-1233", "PROJ-1290"]
TICKET_SECTION_POOL = [
    "src/catalog/pricing.py",
    "src/billing/invoice.py",
    "src/notifications/email_templates.py",
    "src/reports/report_builder.py",
    "src/orders/order_service.py",
]
TICKET_SECTIONS_PER_TICKET = 3
TICKET_MESSAGES = [
    "adjust rounding for new pricing rules",
    "wire up new pricing rules",
    "send notification for new pricing rules",
    "update report for new pricing rules",
    "apply new discount handling",
]

# Variant 3: a file that's regularly forgotten and only gets updated 1-2
# commits later, by the SAME author, once they notice - e.g. docs/config
# that has to mirror a source file but usually lags behind it a little.
LAGGING_PAIRS = [
    ("src/catalog/product.py", "docs/catalog/product-fields.md"),
    ("src/billing/invoice.py", "config/billing-schema.yaml"),
]
LAGGING_PAIR_COUNT = 6
LAGGING_FOLLOWUP_MESSAGES = [
    "Update docs, forgot this in the last commit",
    "Sync schema with the previous change",
    "Catch up docs after last change",
]

# The very first commits (LICENSE.md, README.md) are made by a fictional
# "project founder" identity instead of whoever actually created the real
# GitHub repository - so that literally every author/email in the resulting
# history is made up.
FOUNDER = ("Ada Sorensen", "ada.sorensen@example.com")

LICENSE_TEXT = """MIT License

Copyright (c) 2014 Fictional Example Project Contributors

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to
deal in the Software without restriction, including without limitation the
rights to use, copy, modify, merge, publish, distribute, sublicense, and/or
sell copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in
all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING
FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER
DEALINGS IN THE SOFTWARE.
"""

README_TEXT = """# Demo Project

This is a small, entirely fictional demo project. It only exists to carry a
synthetic commit history (2014-2016) with intentionally messy committer
names/emails and a few deliberate change-coupling patterns, generated by
[demo-repo-gen](https://github.com/feststelltaste/demo-repo-gen).

None of the names, email addresses or commit messages in this history refer
to real people or organizations.
"""

COMMIT_MESSAGES = [
    "Fix bug in checkout flow",
    "Add unit tests",
    "Refactor service layer",
    "Update dependencies",
    "Improve error handling",
    "Add new feature",
    "Clean up unused code",
    "Fix typo",
    "Improve performance",
    "Update documentation",
    "Fix null pointer exception",
    "Add logging",
    "Rename variables for clarity",
    "Extract helper method",
    "Fix flaky test",
]


def random_dates(n, start, end, rng):
    span = (end - start).total_seconds()
    dates = [start + timedelta(seconds=rng.uniform(0, span)) for _ in range(n)]
    return sorted(dates)


def build_commit_plan(rng):
    """Weighted (name, email) sequence for ordinary noise commits - reuses
    the per-identity weights defined in IDENTITIES/LONG_TAIL above."""
    plan = []
    for identity in IDENTITIES:
        for name, email, count in identity["variants"]:
            plan.extend([(name, email)] * count)
    for name, email in LONG_TAIL:
        plan.append((name, email))
    rng.shuffle(plan)
    return plan


def build_final_commit_order(rng):
    """Builds the full, ordered list of commit specs (dicts with author/
    message/files), noise + all three coupling scenarios interleaved.
    List order == final chronological commit order; dates are assigned
    afterwards by walking this list, so positional gaps here (used for
    the variant-3 "N commits later" pattern) translate 1:1 into gaps in
    the resulting commit history."""
    noise_authors = build_commit_plan(rng)
    final = []
    for name, email in noise_authors:
        final.append({
            "author": (name, email),
            "message": rng.choice(COMMIT_MESSAGES),
            "files": [rng.choice(NOISE_FILE_POOL)],
        })
    rng.shuffle(final)

    # variant 1: duplicate-logic coupling, both files in the same commit
    for _ in range(DUPLICATE_PAIR_COUNT):
        spec = {
            "author": pick_identity_author(rng),
            "message": rng.choice(DUPLICATE_MESSAGES),
            "files": list(DUPLICATE_PAIR),
        }
        final.insert(rng.randrange(len(final) + 1), spec)

    # variant 2: ticket coupling, spread across unrelated commits/sections
    for ticket_id in TICKET_IDS:
        sections = rng.sample(TICKET_SECTION_POOL, TICKET_SECTIONS_PER_TICKET)
        for section_file in sections:
            spec = {
                "author": pick_identity_author(rng),
                "message": f"{ticket_id}: {rng.choice(TICKET_MESSAGES)}",
                "files": [section_file],
            }
            final.insert(rng.randrange(len(final) + 1), spec)

    # variant 3: delayed self-coupling, same author, 1-2 commits apart.
    # Insert all "first" halves first, then all "second" (follow-up)
    # halves in a second pass - processed by descending first-index, so
    # each insertion happens strictly after every not-yet-processed
    # pair's first half and can never widen an already-fixed gap.
    pairs = []
    for _ in range(LAGGING_PAIR_COUNT):
        main_file, lagging_file = rng.choice(LAGGING_PAIRS)
        author = pick_identity_author(rng)
        first = {
            "author": author,
            "message": rng.choice(COMMIT_MESSAGES),
            "files": [main_file],
        }
        second = {
            "author": author,
            "message": rng.choice(LAGGING_FOLLOWUP_MESSAGES),
            "files": [lagging_file],
        }
        final.insert(rng.randrange(len(final) + 1), first)
        pairs.append((first, second, rng.choice([1, 2])))

    pairs_by_current_index = sorted(
        pairs, key=lambda p: next(i for i, x in enumerate(final) if x is p[0]), reverse=True
    )
    for first, second, lag in pairs_by_current_index:
        first_index = next(i for i, x in enumerate(final) if x is first)
        final.insert(min(first_index + lag, len(final)), second)

    return final


def _write_and_commit(repo, actor, message, date, filename, content):
    full_path = os.path.join(repo.working_tree_dir, filename)
    os.makedirs(os.path.dirname(full_path), exist_ok=True)
    with open(full_path, "w") as f:
        f.write(content)
    repo.index.add([full_path])
    date_str = date.strftime("%Y-%m-%d %H:%M:%S %z")
    return repo.index.commit(
        message, author=actor, committer=actor, author_date=date_str, commit_date=date_str
    )


def _touch_file(repo_root, rel_path, note, date_str):
    """Creates the file with its (possibly clone-y) initial content on
    first touch; on later touches, just appends a small, plausible edit
    marker so the file keeps changing without losing its original content."""
    full_path = os.path.join(repo_root, rel_path)
    os.makedirs(os.path.dirname(full_path), exist_ok=True)
    if not os.path.exists(full_path):
        initial = INITIAL_FILE_CONTENTS.get(rel_path, f"# {os.path.basename(rel_path)}\n")
        with open(full_path, "w") as f:
            f.write(initial)
    else:
        marker = "-" if rel_path.endswith(".md") else "#"
        with open(full_path, "a") as f:
            f.write(f"\n{marker} {note} ({date_str})\n")


def rebuild_as_orphan(repo):
    """Discards all existing commits/files and starts a brand-new,
    parentless history, so no original (real) author survives."""
    orphan_branch = "__demo_repo_gen_rebuild__"
    repo.git.checkout("--orphan", orphan_branch)
    if repo.index.entries:
        repo.git.rm("-rf", "--cached", ".")
    for entry in os.listdir(repo.working_tree_dir):
        if entry == ".git":
            continue
        full_path = os.path.join(repo.working_tree_dir, entry)
        if os.path.isdir(full_path):
            shutil.rmtree(full_path)
        else:
            os.remove(full_path)
    return orphan_branch


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "demo_repo_path",
        help="Path to the existing (already git-init'ed/cloned) demo repository "
             "whose history should be rebuilt. Required - this script never "
             "creates the repository itself.",
    )
    return parser.parse_args()


def main():
    args = parse_args()
    rng = random.Random(RNG_SEED)

    demo_repo_path = os.path.abspath(args.demo_repo_path)
    if not os.path.isdir(os.path.join(demo_repo_path, ".git")):
        raise SystemExit(
            f"{demo_repo_path} is not an existing Git repository. "
            "Create/clone it first (e.g. as a GitHub repo checked out next to "
            "this project), then re-run this script with its path to rebuild "
            "its history."
        )

    repo = git.Repo(demo_repo_path)
    orphan_branch = rebuild_as_orphan(repo)

    founder_actor = Actor(*FOUNDER)
    _write_and_commit(repo, founder_actor, "Add license", FOUNDER_DATES[0], "LICENSE.md", LICENSE_TEXT)
    _write_and_commit(repo, founder_actor, "Add README", FOUNDER_DATES[1], "README.md", README_TEXT)

    commit_specs = build_final_commit_order(rng)
    dates = random_dates(len(commit_specs), START_DATE, END_DATE, rng)

    for spec, commit_date in zip(commit_specs, dates):
        name, email = spec["author"]
        date_str = commit_date.strftime("%Y-%m-%d %H:%M:%S %z")
        for rel_path in spec["files"]:
            _touch_file(demo_repo_path, rel_path, spec["message"], date_str)
            repo.index.add([os.path.join(demo_repo_path, rel_path)])
        actor = Actor(name, email)
        repo.index.commit(
            spec["message"],
            author=actor,
            committer=actor,
            author_date=date_str,
            commit_date=date_str,
        )

    repo.git.branch("-M", orphan_branch, TARGET_BRANCH)

    print(f"Rebuilt history with {len(commit_specs) + 2} commits in {demo_repo_path}")
    print(f"Branch: {repo.active_branch.name}")
    print(
        "Note: local history was rewritten from scratch. If this repo was "
        f"already pushed, you need to force-push deliberately: "
        f"git push --force origin {TARGET_BRANCH}"
    )


if __name__ == "__main__":
    main()
