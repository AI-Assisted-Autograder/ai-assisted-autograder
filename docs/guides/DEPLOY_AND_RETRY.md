# Deploying Changes and Retrying Failed AI Runs

## Part 1: Deploy a change to the server

The web app runs on the Oracle (OCI) server at `129.159.191.169` in Docker.
The server has no GitHub credentials, so commits are copied to it as a git
bundle from your machine.

### Before you start

- You need the SSH key `~/.ssh/oci_autograder` that can log in as
  `ubuntu@129.159.191.169`. Ask a teammate who has it.
- Use Git Bash (Windows), or a terminal on macOS/Linux.

### Steps

1. Merge your change into `main` and push it to GitHub.
2. On your machine, update `main` and make sure nothing is uncommitted:

   ```bash
   git checkout main
   git pull
   git status        # should say "working tree clean"
   ```

3. From the repository root, run:

   ```bash
   bash scripts/deploy.sh
   ```

   The script bundles your local `main` and copies it to the server.
   It then runs `scripts/deploy-main.sh` there, which:
   - fast-forwards the server's checkout to your `main` (it refuses if
     tracked files on the server have local edits);
   - rebuilds and restarts the containers with `docker compose up --build -d`;
   - waits for `/health` and prints the container status.

   Database migrations run automatically when the web container starts
   (`alembic upgrade head`), so there is no separate migration step.

4. Check the deploy (read-only):

   ```bash
   ssh -i ~/.ssh/oci_autograder ubuntu@129.159.191.169 'bash -s' < scripts/check-deploy.sh
   ```

   It shows the deployed commit, container state, `/health`, and the last
   40 lines of the web logs. The commit should match `git log -1` on your
   machine.

### Never do these on the server

- `docker compose down -v`: the `-v` deletes the database and feedback-state
  volumes.
- Rerun `python -m app.seed` or `app.seed_feedback` initialization on the
  shared database.
- Edit tracked files directly on the server. Make the change in GitHub and
  deploy it.

### The nightly Gradescope runner

The nightly runner (`/home/wuruo/gradescope-runner`) is deployed separately
from the web app, and `scripts/deploy.sh` does not update it. See
[ORACLE_RUNNER_README.md](../../integration/ORACLE_RUNNER_README.md) for its
schedule, credentials and logs.

## Part 2: When AI grading or feedback fails

### See what failed

- **Assignment page:** each submission shows its AI status. A failed run shows
  as failed.
- **Results tab:** a failed cell has a **Why it failed** expander with the
  error.
- **Submission page:** click a student's name for every target's result and
  error.

Fix the cause before retrying, or the retry will fail the same way. Common
causes:
- a **Student source files** pattern that matches nothing in the submission;
- a model or API error, including rate limits (HTTP 429);
- the Gradescope autograder not writing `/autograder/results/results.json`.

### Automatic retries

Cron runs the wrapper every minute. The wrapper uses the configured New York
time (`America/New_York`) to decide whether it should start a trigger cycle.
The configuration file is:

```text
/home/wuruo/.config/gradescope-runner/runner.env
```

The recommended configuration is:

```ini
NIGHTLY_LOCAL_TIME=02:00
NIGHTLY_RETRY_LOCAL_TIME=03:00
NIGHTLY_AI_FAILURE_SCAN_INTERVAL_MINUTES=30
NIGHTLY_AI_FAILURE_SCAN_START_TIME=03:00
```

With this configuration:

| Time | What runs |
| --- | --- |
| 02:00 | Initial nightly batch: authorizes and reruns waiting submissions from **Nightly** assignments |
| 03:00, 03:30, 04:00, ... | Scans retry-eligible AI failures and triggers submission-level reruns |

All times are local New York time, including daylight-saving changes.

#### Nightly variable reference

| Variable | Function |
| --- | --- |
| `NIGHTLY_LOCAL_TIME` | Time of the initial `PENDING_NIGHTLY` batch. |
| `NIGHTLY_RETRY_LOCAL_TIME` | One explicit retry scan time, normally using `AI_FAILURES`. |
| `NIGHTLY_AI_FAILURE_SCAN_INTERVAL_MINUTES` | Interval between automatic AI-failure scans. For example, `30` means every 30 minutes; `0` disables interval scanning. |
| `NIGHTLY_AI_FAILURE_SCAN_START_TIME` | Starting time for interval-based AI-failure scans. |
| `NIGHTLY_TRIGGER_SOURCE` | Default source for a manually launched runner: `PENDING_NIGHTLY` or `AI_FAILURES`. |
| `NIGHTLY_RETRY_TRIGGER_SOURCE` | Source used by retry and interval scans; normally `AI_FAILURES`. |
| `NIGHTLY_WAIT_FOR_COMPLETION` | Whether the runner waits for Gradescope and AI completion. `0` enables submit-only mode. |
| `NIGHTLY_FALLBACK_LOCAL_TIMES` | Legacy comma-separated retry times. Leave unset or empty when interval scanning is enabled. |
| `NIGHTLY_CHECK_TIMES` | Optional times for the separate status-check script. It only queries status and never triggers a rerun. |

`NIGHTLY_FALLBACK_LOCAL_TIMES` and `NIGHTLY_CHECK_TIMES` are not required for
the recommended configuration. The interval setting replaces the manual
fallback list. If `NIGHTLY_CHECK_TIMES` is absent, the status-check script uses
its built-in default values.

#### Change the nightly time or retry interval

Open the configuration file:

```bash
nano /home/wuruo/.config/gradescope-runner/runner.env
```

To change the initial nightly batch to 01:30:

```ini
NIGHTLY_LOCAL_TIME=01:30
```

To scan AI failures every 15 minutes starting at 02:30:

```ini
NIGHTLY_AI_FAILURE_SCAN_INTERVAL_MINUTES=15
NIGHTLY_AI_FAILURE_SCAN_START_TIME=02:30
```

To disable automatic interval scanning:

```ini
NIGHTLY_AI_FAILURE_SCAN_INTERVAL_MINUTES=0
```

Save in `nano` with `Ctrl+O`, press `Enter`, then exit with `Ctrl+X`. No cron
restart is required. Verify the active settings without printing secrets:

```bash
grep -E '^NIGHTLY_(LOCAL_TIME|RETRY_LOCAL_TIME|AI_FAILURE_SCAN_)' \
  /home/wuruo/.config/gradescope-runner/runner.env
```

The backend endpoint
`GET /internal/ai-failures/submissions?retry_eligible=true` must exclude
submissions already in progress or inside a retry cooldown. Otherwise a still
failing submission could be triggered again at every interval.

A failed submission is retried automatically when all of these are true:
- its AI status is failed;
- the assignment is active;
- it is the student's selected (active) submission in Gradescope;
- the assignment is **Immediate**, or the nightly run has already authorized it.

The runner clicks **Rerun Autograder** in Gradescope. The connector then calls
the backend again, and a fully successful rerun changes the status to
succeeded.

### Retry by hand

In Gradescope, open the submission and click **Rerun Autograder**. To rerun
every submission, use **Regrade All Submissions** on the assignment. Either way
the autograder and the AI connector run again.

For a **Nightly** assignment, a submission the 02:00 run has not authorized yet
does not call the AI. Gradescope shows AI grading as pending, and the next
nightly run picks it up.

### Check the runner

The runner's log is on the server, under the `wuruo` account:

```bash
tail -n 50 /home/wuruo/gradescope-runner/logs/nightly-trigger.log
```

| Log status | Meaning |
| --- | --- |
| `RERUN_SUBMITTED` | Gradescope accepted the rerun. It does **not** mean the AI succeeded; check the web app afterwards. |
| `RERUN_TRIGGER_FAILED` | The browser automation could not click through the Gradescope rerun. |
| `AUTHORIZATION_FAILED` | The backend did not authorize the submission (for example, it is no longer eligible). |

More filters and the status-check log are in
[ORACLE_RUNNER_README.md](../../integration/ORACLE_RUNNER_README.md#5-view-runner-logs).
