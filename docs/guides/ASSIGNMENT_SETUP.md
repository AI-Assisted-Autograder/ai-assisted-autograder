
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

5. When finished, click **Save and Continue** at the bottom of the page.

## 2. Configure Grading Targets

1. Add grading targets manually using the provided form.

   **Important notes:**
   - **Student Source Files:** Specify the path within the student's submission to the source file containing the code that should be graded.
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
3. The application will infer grading targets from the imports, identifying methods and classes.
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
- To view an individual student's grades or feedback, click the dropdown on the right-hand side of their submission.
