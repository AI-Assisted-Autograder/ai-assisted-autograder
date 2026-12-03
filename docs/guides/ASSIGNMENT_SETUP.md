
# Steps to Create and Run an Assignment

**Note:** Login credentials can be found in GitHub Secrets.

## 1. Create an Assignment in Gradescope

1. Log in to Gradescope and create a new assignment.
2. Navigate to [the AI Grading Application](http://129.159.191.169:8000) and log in using the credentials stored in GitHub Secrets.
3. Click **New Assignment** in the top-left corner.
4. Fill out the assignment information.

   **Important notes:**
   - **Gradescope Assignment ID:** Enter the numeric ID found in the Gradescope assignment URL, immediately after `/assignments/`.
   - **AI Grading:** Uses AI to grade the grading targets configured later in the setup process.
   - **AI Feedback:** Retrieves unit test results from your autograder and uses AI to provide students with guidance on how to fix failing tests.
   - **Run Timing:** **Immediate** runs the AI when the student submits. **Nightly** waits for the nightly run at 2:00 AM (New York time).
   - The AI mode can only be changed while the assignment has no grading targets.

5. When finished, click **Save and Continue** at the bottom of the page.

## 2. Configure Grading Targets

1. Add grading targets manually using the provided form. (For an **AI Feedback** assignment, this page is a single **Configure Feedback** form with the student source files and optional feedback guidance instead.)

   **Important notes:**
   - **Student Source Files:** Specify the path within the student's submission to the source file containing the code that should be graded. You can enter several paths or patterns (such as `src/**/*.java`), one per line. The box is prefilled from the assignment's other targets, or a default for its language; check that it matches your submissions.
   - **Test Evidence:** Choose whether the AI also sees the visible Gradescope test results: none, all, or specific tests by name.
   - You can configure shared grading rules as well as grading rules under **Scoring Requirement** for each individual target.
   - Grading targets can be added, edited, or deleted later.

2. Click **Save Grading Target** at the bottom of the page.
3. Repeat the process for as many grading targets as needed.

## 3. Configure Assignment Details

1. Click **Back to Assignment** at the bottom of the page to return to the assignment's main page.
2. Add any additional assignment context, including notes, files, or other relevant information.
3. Make any additional edits as needed.

### Optional: Import Grading Targets from a Python Autograder

Currently, Python assignments support automatically importing grading targets from a Python autograder script.

1. On the assignment page, click **Preview Imported Targets**.
2. Upload your Python autograder file.
3. The application finds the target names the script passes to `ai_not_needed(...)` and `add_test_result(...)`. The script is read, never run.
4. Review the imported targets and make any necessary adjustments.

*Note: This feature currently supports Python assignments only, but can be expanded to support additional languages.*

## 4. Connect the Gradescope Autograder

1. On the assignment page, click **Download Connector ZIP** to download the connector files.
2. Expand the **Install the AI Connector** dropdown and follow the instructions below.

### Install the AI Connector

1. Download and extract the connector ZIP. Place the extracted files alongside `run_autograder` and ensure Python 3 is available in the autograder environment.

2. Add the following snippet near the top of `run_autograder`, before grading begins:

   ```bash
   append_ai_feedback() {
       local grading_status=$?
       python3 /autograder/source/gradescope_feedback.py ||
           echo "AI feedback unavailable." >&2
       exit "$grading_status"
   }

   trap append_ai_feedback EXIT
   ```

   Your grader should finish writing `/autograder/results/results.json` before the script exits. The hook runs on both normal completion and early exits while preserving the original exit status.

   **Important:** If `run_autograder` already has an `EXIT` trap, add the connector call to the existing handler after any final updates to the report.

3. Package the autograder and connector files together into a ZIP file.
4. Upload the combined ZIP to the corresponding Gradescope assignment.

Once the autograder is configured and uploaded, the AI grading/feedback process should begin when submissions are processed.

## 5. View Submission Results

- At the top of the assignment page, you can view submissions and check the status of their AI grading/feedback processes.
- Navigate to the **Results** tab to view the generated results.
- To view an individual student's grades or feedback, open the **Result** (or **Why it failed**) dropdown in their row, or click the student's name for the full submission page.

If AI grading or feedback fails, see [Deploying Changes and Retrying Failed AI Runs](DEPLOY_AND_RETRY.md#part-2-when-ai-grading-or-feedback-fails).
