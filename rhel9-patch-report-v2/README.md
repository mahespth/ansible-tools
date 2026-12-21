# RHEL 9 DNF patch report — maintenance window (v2) Steve Maher

Agentless read-only collection of all DNF 4 transactions **starting within a
rolling 24-hour UTC window** (by default), consolidated into a self-contained
HTML report. Open `examples/sample_report.html` for a synthetic preview.

## Quick start

Extract and enter the directory. Use your existing inventory or adapt
`inventory.example.ini`. Ansible Core, SSH and sudo access are required.

```bash
ansible-playbook -i /path/to/inventory patch_report.yml -e target_group=rhel9 -f 30
```

The report is saved as `reports/patch_report.html` on the controller.
Open it in a browser or attach it to an Outlook email. No JavaScript,
external assets or network requests are required by the report.

Use `--limit` for testing a single host; the denominator is the actual host
selection. Do not use serial batching or the free strategy; the report needs
to be produced once after collection completes.

## Maintenance window

Default: the previous 24 hours, ending at the controller clock at play start.
The same window is used for all hosts. The start is inclusive; the end is
exclusive. Transactions are selected by their recorded **begin time**, not
their end time. Ensure managed host clocks are accurate.

Change the rolling window:

```bash
ansible-playbook -i inventory.ini patch_report.yml \
  -e target_group=rhel9 -e report_window_hours=48 -f 30
```

Or provide a fixed window, including time zone offsets:

```bash
ansible-playbook -i inventory.ini patch_report.yml -e target_group=rhel9 \
  -e report_window_start=2026-12-20T20:00:00Z \
  -e report_window_end=2026-12-21T06:00:00Z -f 30
```

If only an end is provided, the start is calculated using report_window_hours.
If only a start is provided, the end is the controller time at play start.
Version 2 replaces the old single-transaction selector and report_since
option with these variables.

## Efficient collection

At most two DNF invocations per reachable host for a normal window:

```bash
sudo dnf --cacheonly --noplugins --quiet --color=never history list
sudo dnf --cacheonly --noplugins --quiet --color=never history info 142 143 144
```

Sadly I've had to use the dnf command for simplicity, a python integration 
proved to be troublesome with varying results on different releases.

The first retrieves history metadata (all known transactions under DNF 4).
The controller-side Python filter chooses candidate IDs using minute precision
from the listing. Only those IDs are passed to the second invocation, as
separate arguments (not a merged range). The details provide second-precision
timestamps to exclude boundary candidates precisely. The second command is
skipped entirely if there are no candidates.

Both commands use LC_ALL=C and TZ=UTC. There is no fact gathering,
repository metadata refresh, custom remote code, or package modification.
Python aggregation runs on the controller. Very large explicit windows may
produce sizeable transaction lists and argument vectors; prefer bounded windows.

## Reading the report

- **Hosts completely collected:** includes hosts with no recorded activity.
- **Successful transactions / total:** only transactions verified to start
  inside the window are counted. Missing details or undatable transactions
  are flagged as incomplete, not silently counted as successful.
- **Recorded package actions:** a repeated action in different transactions
  counts as multiple events. Within one transaction, identical records are
  deduplicated. Coverage counts each host once per package/version/arch/action.
- **Package distribution:** grouped by exact version/release (including
  epoch), architecture and action; shows ALL HOSTS, ALL COMPLETE HOSTS,
  ALL EXCEPT, or an explicit list. Where relevant unknown hosts are listed.
- **Matrix:** when the number of hosts is at most 15, a check mark means a
  matching action was observed; a dash means no matching recorded action in a
  completely collected window; a question mark means unknown.
- **Host summary and transaction details:** include IDs, timestamps, command
  lines, status and counts. Failed transactions are flagged; their changes
  are not counted as confirmed. Recognised actions from partially parsed
  successful transactions are included, but unobserved cells remain unknown.

A host with older history but no transactions in the window gets **No activity**.
A missing/unrecognised or unusable history listing is **History unavailable**,
not evidence of no updates. Hosts with no-op patch jobs may have no new
transaction. Activity does not establish patch compliance, currently installed
versions, security status, or reboot status. Direct RPM updates or DNF history
disabled/pruned outside this window cannot be reconstructed from DNF history.

## Options

| Variable | Default | Purpose |
|---|---|---|
| target_group | rhel9 | Ansible host pattern |
| report_window_hours | 24 | Rolling window duration |
| report_window_start | empty | Explicit start with timezone |
| report_window_end | empty | Explicit end with timezone |
| report_dir | playbook_dir/reports | Controller output directory |
| report_filename | patch_report.html | Controller output filename |
| matrix_max_hosts | 15 | Set 0 to hide matrix |
| fail_on_incomplete | false | Fail after report/email if any collection is incomplete |
| send_report_email | false | Enable SMTP delivery |

Use an absolute output directory under AAP with a persistent artifact volume
or send email during the job; files in execution environments may be
ephemeral. Concurrent jobs should use unique output paths. Use a normal run,
not --check, to create the report.

## Optional SMTP email

Install the collection on the controller (or add it to the AAP EE):

```bash
ansible-galaxy collection install -r requirements.yml
```

Copy `mail.example.yml` to `mail.yml`, configure your approved SMTP settings,
set send_report_email: true, and run with `-e @mail.yml`. Store credentials in
Ansible Vault or an approved secret store. The mail task uses no_log to avoid
exposing secrets; mail error details may be hidden. No email is sent by default.

The HTML contains hostnames, package versions, command lines and collection
errors: review data classification and recipients before sharing. Outlook
and corporate mail gateways may block HTML attachments.

## Testing

```bash
python3 -m unittest discover -s tests -v
python3 examples/generate_example.py   # requires Jinja2 (provided with Ansible)
ansible-playbook -i inventory.example.ini patch_report.yml --syntax-check
```

Validation at packaging: 12 Python tests passed, YAML parsed, Jinja2 sample
rendered with StrictUndefined. Ansible, a live RHEL 9 host and SMTP relay were
not available here. Test a real host and compare the list and details to the
report before deploying more widely. Unknown history formats are flagged.

References:
- DNF 4 command reference: https://dnf.readthedocs.io/en/latest/command_ref.html
- DNF 4 history output implementation: https://github.com/rpm-software-management/dnf/blob/master/dnf/cli/output.py
