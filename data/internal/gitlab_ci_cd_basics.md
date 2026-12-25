# GitLab CI/CD Basics

## What Is a GitLab Pipeline?
A GitLab pipeline is the set of automatic steps that GitLab runs for your code, such as build, test and deploy. It is described in a file named `.gitlab-ci.yml` in the root of the repository. It can start on a push, on a merge request, on a schedule or by hand.

Source: https://docs.gitlab.com/ci/pipelines/

## What Is .gitlab-ci.yml? A Simple Example
`.gitlab-ci.yml` is the file that tells GitLab CI/CD which jobs to run, and in which order:
```yaml
stages: [build, test, deploy]

build-job:
  stage: build
  script:
    - echo "Build the app"

test-job:
  stage: test
  script:
    - echo "Run the tests"

deploy-job:
  stage: deploy
  script:
    - echo "Deploy the app"
  rules:
    - if: $CI_COMMIT_BRANCH == $CI_DEFAULT_BRANCH
```

Source: https://docs.gitlab.com/ci/quick_start/

## GitLab Stages vs Jobs
- **Job:** one task with commands to run, such as "run the unit tests".
- **Stage:** a group of jobs. Jobs in the same stage run in parallel, and stages run one after another.

If a job fails, the next stage usually does not start and the pipeline ends early.

Source: https://docs.gitlab.com/ci/pipelines/

## What Is a GitLab Runner?
A GitLab Runner is the program that runs the jobs of a pipeline. GitLab-hosted runners are managed by GitLab and need no setup. Self-managed runners are installed on your own servers, for example to reach a private network.

Source: https://docs.gitlab.com/ci/runners/

## GitLab Job Is Stuck or Pending: No Runner Picks It Up
A pending job is waiting for a runner that is allowed to run it. Check these in order:
1. **Is a runner online?** Look in the project under **Settings > CI/CD > Runners**.
2. **Do the tags match?** A runner must have every tag that is listed under `tags:` in the job.
3. **Does the job have no tags?** Then the runner must be allowed to run untagged jobs.
4. **Is the runner protected?** A protected runner only runs jobs for protected branches and tags.
5. **Is every runner busy?** Then the job starts when one is free.

GitLab drops a pending job after 1 hour if no runner matches it, and after 24 hours if one does.

Source: https://docs.gitlab.com/ci/jobs/job_troubleshooting/

## GitLab Cache vs Artifacts: Pass Files Between Jobs
- **Artifacts** are the results of a job, such as a built app or a test report. They are stored in GitLab. Use them to pass files to a later stage.
- **Cache** keeps downloaded packages, such as `node_modules`, so that the next run is faster. It may be missing, so a job must also work without it.

```yaml
build-job:
  stage: build
  script:
    - npm ci
    - npm run build
  cache:
    key:
      files: [package-lock.json]
    paths: [.npm/]
  artifacts:
    paths: [dist/]
```

Source: https://docs.gitlab.com/ci/caching/

## Keep Passwords and Secrets in GitLab CI/CD Variables
Never write a password in `.gitlab-ci.yml`. Add it under **Settings > CI/CD > Variables**, then:
- **Mask it,** so its value shows as `[MASKED]` in job logs.
- **Protect it,** so only pipelines on protected branches and tags can read it.

Masking is not a guarantee: someone who can change the pipeline may still read the value. For very sensitive secrets, use an external secrets manager.

Source: https://docs.gitlab.com/ci/variables/

## Run a GitLab Job Only on the Main Branch
Use `rules` in `.gitlab-ci.yml`. This runs the deploy job only on the default branch, which is usually `main`:
```yaml
deploy-job:
  script:
    - ./deploy.sh
  rules:
    - if: $CI_COMMIT_BRANCH == $CI_DEFAULT_BRANCH
```

Source: https://docs.gitlab.com/ci/jobs/job_rules/

## What Is a Merge Request (MR) in GitLab?
A merge request asks to merge the changes of one branch into another. It is the place where the team reviews the code, discusses it and sees the pipeline result before the merge. GitHub calls the same thing a pull request.
- **Assignee:** owns the merge request, usually its author.
- **Reviewer:** checks the changes, and can approve them or ask for more work.

To create one, open **Code > Merge requests > New merge request**, then select the source and target branch.

Source: https://docs.gitlab.com/user/project/merge_requests/

## Ask for a Manual Approval Before a GitLab Deploy
Add `when: manual`, so the job waits until someone presses the play button in the pipeline:
```yaml
deploy-production:
  stage: deploy
  script:
    - ./deploy.sh
  environment: production
  rules:
    - if: $CI_COMMIT_BRANCH == $CI_DEFAULT_BRANCH
      when: manual
```

Source: https://docs.gitlab.com/ci/jobs/job_control/

## GitLab Error: yaml invalid
A pipeline with a `yaml invalid` label did not start, because `.gitlab-ci.yml` has a mistake. Open **Build > Pipeline editor** in the project, which checks the file as you type. The CI Lint tool can check a pasted file too. Wrong indentation is a common cause.

Source: https://docs.gitlab.com/ci/debugging/

## GitLab CI/CD vs Jenkins
Both run pipelines made of stages, and both support container-based builds. The main differences:

| | GitLab CI/CD | Jenkins |
| --- | --- | --- |
| Pipeline file | `.gitlab-ci.yml`, in YAML | `Jenkinsfile`, in Groovy |
| Hosting | GitLab.com, or your own server | Your own server only |
| Source code | Built in | Needs a separate tool |
| Container registry | Built in | Needs a separate tool |

Source: https://docs.gitlab.com/ci/migration/jenkins/

## GitLab CI/CD vs GitHub Actions
Both run automatic jobs when code changes. The main ideas match:

| | GitLab CI/CD | GitHub Actions |
| --- | --- | --- |
| File | `.gitlab-ci.yml` in the root | YAML files in `.github/workflows/` |
| Order of jobs | `stages` | `needs` between jobs |
| Commands | `script` | `run` inside `steps` |
| Where it runs | Runner, chosen with `tags` | Runner, chosen with `runs-on` |

Source: https://docs.gitlab.com/ci/migration/github_actions/
