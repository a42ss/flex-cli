# Jenkins pipelines

The Jenkinsfiles are retained as optional, self-hosted CI entry points. They do not publish
packages, push Git refs, or create GitHub releases; GitHub Actions remains the release publisher.
No Jenkins controller is provisioned or activated by this repository.

## Agent prerequisites

Build and release agents need:

- Git, Make, and `uv`, with network access to resolve Python dependencies.
- Docker Engine with Buildx and permission for the Jenkins agent to use the Docker daemon.
- Network access to pull the project's pinned Docker build images.

The build pipeline runs `make setup`, `make check`, `make build`, `make docker-build`, and
`make docker-test`. The release pipeline runs the same gates, validates its tag first, and then
creates Python distributions and the amd64/arm64 Docker archives with `make docker-package`.
Both pipelines archive `dist/**` only after all stages succeed.

## Required Jenkins plugins

Use the standard Jenkins plugins that provide the SCM and Declarative Pipeline steps:

- Git (`git`) for Pipeline from SCM and the default checkout.
- Pipeline: Groovy (`workflow-cps`).
- Pipeline: Declarative (`pipeline-model-definition`).
- Pipeline: Basic Steps (`workflow-basic-steps`), including `archiveArtifacts`.
- Pipeline: Nodes and Processes (`workflow-durable-task-step`), including `sh`.

No organization-specific shared library, credential, or agent-image plugin is used. Configure
agents with the tools and Docker access listed above.

## Configure jobs

For a build job, configure Pipeline from SCM and set **Script Path** to
`.jenkins/build/Jenkinsfile`.

For a release job, configure Pipeline from SCM with **Script Path**
`.jenkins/release/Jenkinsfile`. Select the release tag as the SCM revision and set the
`TAG_NAME` string parameter to that same `v`-prefixed tag. The Jenkinsfile validates the value
with `make release-check` before setup, builds, or archiving. It never creates or pushes the tag.

## Run contract tests

Run the mocked pipeline tests with:

```bash
make jenkins-check
```

The target runs JenkinsPipelineUnit in the digest-pinned Gradle 8.14.3/JDK 21 container. The
tests mock shell and artifact-archive steps; they do not start a Jenkins controller, build
application containers, or publish artifacts. Docker may need to pull the pinned test image and
Gradle may need to download JenkinsPipelineUnit and its dependencies from the configured Maven
repositories on the first run.
