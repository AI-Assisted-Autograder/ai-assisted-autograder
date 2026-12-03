# Automated Code Feedback

## Overview

Automated Code Feedback is a system that uses large language models (LLMs) to generate targeted feedback on student code submitted through Gradescope. It combines student source code, functional test results, and instructor-defined rubrics to provide actionable feedback.

The project consists of a web application, an AI feedback backend, and a Gradescope integration that coordinates submission processing. PostgreSQL stores assignment configuration and grading records, while the AI backend manages its own runtime state.

## Key Features

- **Instructor Interface:** Configure assignments, grading targets and rubrics; view submissions, test results and stored AI feedback.
- **Automated Testing:** Use functional test results to inform AI-generated feedback.
- **AI Feedback:** Generate feedback using configurable AI providers and models.
- **Gradescope Integration:** Authenticate with Gradescope and trigger autograder reruns.
- **Nightly Processing:** Identify eligible submissions and coordinate scheduled grading.
- **Database-Backed Configuration:** Manage assignments, targets, rubrics, and provider settings.
- **Containerized Development:** Run the web application and PostgreSQL using Docker Compose.

## Architecture

The system has three main application components and a shared database.

| Component | Responsibility | Documentation |
|---|---|---|
| Web Application | Provides the instructor interface, API endpoints, database access, and grading workflow state. | [Web README](web/README.md) |
| AI Grading | Builds prompts, communicates with AI providers, and generates feedback. | [AI Grading README](ai_grading/README.md) |
| Gradescope Integration | Coordinates submission reruns through Playwright and communicates with the Web API. | [Integration README](integration/README.md) |
| PostgreSQL Database | Stores assignment configuration, rubrics, submissions, test results, and feedback records. | [Database Schema](web/README.md#database-schema) |

### How the Components Work Together

1. Instructors configure assignments, grading targets and rubrics through the Web forms.
2. In Grading mode the shared connector sends the functional results, submitted files and run metadata in one POST. Web selects each target's inputs and returns the complete Gradescope results. In Feedback mode the connector fetches the assignment configuration and requests explanations for eligible failed tests.
3. The backend authenticates the assignment token, checks NIGHTLY authorization and calls the configured provider using DB-owned grading instructions.
4. The container displays feedback and configured AI scores in Gradescope, preserving functional-test scores when AI is unavailable.

The feedback path stores submission metadata, provider feedback and AI outcomes in
PostgreSQL. Token policy, request replay and cost accounting use private runtime state.
NIGHTLY execution and failure-retry eligibility are enforced by the backend using
the current Gradescope selection and submission authorization. Automation must
follow the [selection and authorization API contract](web/README.md#nightly-authorization-and-failure-retries);
its scheduling and browser implementation are separate.

![Component Architecture](docs/architecture/rendered/01-component.png)

[View the full-size component diagram](docs/architecture/rendered/01-component.png)

For detailed design information, see the [Architecture Documentation](docs/architecture)

## Getting Started

### Hosted Application

The application is currently hosted at:

[http://129.159.191.169:8000](http://129.159.191.169:8000)

**Note:** The hosted application currently uses HTTP rather than HTTPS. Do not enter sensitive information or reuse important passwords.

### Run Locally

To run the application locally:

1. Install Docker and Docker Compose.
2. Clone the repository.
3. Follow the [Web Application Quick Start](web/README.md).

The web application README covers environment configuration, starting the application, initializing sample data, and creating a local instructor account.

### Setup Documentation

Detailed setup documentation, usage instructions, and other guides can be found in the [guides directory](docs/guides/).

- [Assignment Setup Guide](docs/guides/ASSIGNMENT_SETUP.md) – Instructions for creating assignments, configuring grading targets, connecting Gradescope, and viewing AI grading/feedback results.

### Additional Documentation

- [Web Application README](web/README.md)
- [Integration README](integration/README.md)
- [AI Grading README](ai_grading/README.md)
- [Tests README](tests/README.md)
