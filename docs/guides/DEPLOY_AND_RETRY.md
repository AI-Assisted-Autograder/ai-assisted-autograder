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

Cron on the server starts the runner at these New York times (set in
`/home/wuruo/.config/gradescope-runner/runner.env`):

| Time | What runs |
| --- | --- |
| 02:00 | Nightly batch: authorizes and reruns waiting submissions of **Nightly** assignments |
| 03:00 | Retries submissions whose AI run failed |
| 04:00, 05:00, 12:00, 13:00 | Fallback retries |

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
