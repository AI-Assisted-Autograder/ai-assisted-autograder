# Using the GitHub Actions Gradescope Trigger

This guide explains how to run the database-driven Gradescope trigger from
GitHub Actions. The workflow is defined in:

```text
.github/workflows/nightly-trigger.yml
```

It is a manual workflow. It does not start automatically on every push and it
does not replace the Oracle cron runner unless the team explicitly chooses to
use GitHub Actions as the scheduler.

## What the workflow does

When started, the workflow:

1. checks out the repository;
2. installs Node.js dependencies and Chromium;
3. queries the Web API for eligible submissions;
4. authenticates to Gradescope with the configured non-SSO account;
5. triggers submission-level `Rerun Autograder` actions with Playwright; and
6. uploads the runner output as a GitHub Actions artifact.

The workflow does not call an LLM directly. The backend and Gradescope
autograder perform the grading and AI feedback work after the rerun is
submitted.

## Required GitHub Secrets

A repository administrator should open:

```text
Repository Settings
  -> Secrets and variables
  -> Actions
  -> New repository secret
```

Add these secrets:

| Secret | Function |
| --- | --- |
| `GRADING_API_URL` | Base URL of the deployed Web API, for example the Oracle API URL. |
| `INTEGRATION_API_TOKEN` | Internal token sent as the `X-Internal-Token` header. |
| `GRADESCOPE_COURSE_ID` | Course ID used to construct submission URLs. |
| `GRADESCOPE_USERNAME` | Gradescope non-SSO instructor account email. |
| `GRADESCOPE_PASSWORD` | Password for that Gradescope account. |

Never put these values in the workflow YAML, source code, README files, or
commit messages. GitHub masks configured secrets in normal workflow output,
but the runner must still avoid printing them.

The Gradescope account must have instructor access to the target course and
assignment. The API URL must be reachable from GitHub-hosted runners.

## Run the workflow manually

1. Open the repository on GitHub.
2. Select **Actions**.
3. Select **Gradescope Nightly Trigger**.
4. Click **Run workflow**.
5. Choose a source:
   - `AI_FAILURES` to retry submissions reported by the backend as eligible AI failures;
   - `PENDING_NIGHTLY` to run the initial nightly submission batch.
6. Click **Run workflow** again to confirm.

This is a real Gradescope operation when the workflow reaches the trigger step.
Use a controlled test assignment before selecting a large production batch.

## Read the result

Open the completed workflow run and inspect the **Run Gradescope trigger** step.
The step prints a JSON summary containing `found`, `authorized`, `rerun`, and
`failed` counts plus per-submission outcomes.

The **nightly-trigger-logs** artifact contains available logs and Playwright
failure evidence. The most important statuses are:

| Status | Meaning |
| --- | --- |
| `RERUN_SUBMITTED` | Playwright observed that Gradescope accepted the rerun trigger. This is not yet final AI success. |
| `RERUN_TRIGGER_FAILED` | Browser automation could not complete the Gradescope trigger. |
| `AUTHORIZATION_FAILED` | The backend did not authorize the submission. |
| `RERUN_COMPLETION_FAILED` | The autograder or completion/AI verification failed after the trigger. |

The backend remains the source of truth for AI feedback status. A successful
browser click alone does not prove that every AI target completed successfully.

## Safety and scheduling

The workflow sets `GRADESCOPE_ALLOW_RERUN=1` because it is explicitly intended
to perform live reruns. Do not add a push or pull-request trigger to this file:
that could cause unexpected Gradescope state changes.

The current workflow uses `workflow_dispatch`, so it runs only when a user
clicks **Run workflow**. The Oracle server may still run its own cron-based
schedule. Do not enable both schedulers for the same assignment unless the
backend prevents duplicate active runs and the team has agreed on the scope.

GitHub cron uses UTC and does not automatically follow New York daylight-saving
changes. If an automatic GitHub schedule is added later, document the UTC
conversion or use a single scheduler with an explicit timezone strategy.

## Common problems

- **The workflow is not listed:** confirm the YAML file is present on the
  default branch and that the Actions tab is enabled.
- **API connection failure:** check `GRADING_API_URL`, the server firewall, and
  the `/health` endpoint.
- **401/403 from the Web API:** check `INTEGRATION_API_TOKEN` and its
  `X-Internal-Token` configuration.
- **Login failure:** verify the Gradescope account is non-SSO and has access to
  the course; do not use an SSO-only account with the username/password flow.
- **No submissions found:** verify the selected source, assignment mode, and
  backend data. `PENDING_NIGHTLY` and `AI_FAILURES` are different queries.
- **Playwright timeout:** inspect the uploaded artifact and confirm the
  Gradescope page is reachable and the account sees the expected submission.

For Oracle cron deployment and interval configuration, see
[`DEPLOY_AND_RETRY.md`](./DEPLOY_AND_RETRY.md).
